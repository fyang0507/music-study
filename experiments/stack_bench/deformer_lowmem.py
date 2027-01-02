"""DeFormer inference that fits a 16 GB Apple Silicon machine.

Upstream decodes all 12 slots at once in fp32 on anything that is not CUDA, which swaps
heavily on 16 GB. This keeps the weights and the maths, and changes only the execution:
  * De-Mix attention/MLP run in chunks along their (independent) batch rows;
  * the shared decoder runs one slot at a time;
  * everything between STFT and iSTFT runs in fp16 autocast (upstream uses bf16, which M2 runs about half as fast).
"""
from __future__ import annotations

import types

import torch
import torch.nn.functional as F


def _step(fn, x):
    """Run one chunk and wait for it, so MPS reuses buffers instead of queueing them all."""
    y = fn(x)
    if x.device.type == "mps":
        torch.mps.synchronize()
    return y


def _chunk_rows(module, rows):
    inner = module.forward

    def forward(x):
        if x.shape[0] <= rows:
            return inner(x)
        return torch.cat([_step(inner, c) for c in x.split(rows)])
    module.forward = forward


def _chunk_mlp(module, pieces):
    """The MLP acts on each position alone, so it may be split along dim 2 (latent frequency)."""
    inner = module.forward

    def forward(x):
        if x.dim() != 5:
            return inner(x)
        return torch.cat([_step(inner, c) for c in x.chunk(pieces, dim=2)], dim=2)
    module.forward = forward


def lowmem(model, rows: int = 4, amp=torch.float16):
    for block in model.bottleneck.blocks:
        _chunk_rows(block.time_attn, rows)
        _chunk_rows(block.freq_attn, rows)
        _chunk_mlp(block.mlp, 8)

    def forward(self, mix):
        B, _, L = mix.shape
        assert B == 1 and L == self.cfg.segment_samples
        spec = self._stft(F.pad(mix, (0, self.cfg.stft_padding())))
        device = spec.device.type
        with torch.autocast(device, dtype=amp or torch.float32, enabled=amp is not None):
            latent, levels = self._encode(spec)
            slots = self.bottleneck(latent)
            if device == "mps":
                torch.mps.empty_cache()
            outs = []
            for k in range(self.n_slots):
                x = slots[:, k].permute(0, 3, 1, 2)
                for i, (fusion, up) in enumerate(zip(self.fusions, self.upsamplers)):
                    skip, sizes, sizes_in = levels[-1 - i]
                    x = fusion(x, skip)
                    up = up.slots[k] if hasattr(up, "slots") else up
                    x = up(x, sizes, sizes_in)
                outs.append(x.float())
                if device == "mps":
                    torch.mps.synchronize()
        stems = self._istft(torch.cat(outs), 1)
        return stems[..., :L]

    if amp is torch.float16:
        # these fp32 parameters would otherwise promote the whole slot tensor (1.2 GB for M) to fp32
        b = model.bottleneck
        for q in (b.embed, b.affine_scale, b.affine_shift):
            q.data = q.data.half()
    model.forward = types.MethodType(forward, model)
    return model
