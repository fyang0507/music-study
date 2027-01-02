"""SAM Audio, text prompts only, on bench excerpts (one generation per prompt, mono 48 kHz output -> 44.1 kHz).

usage: run_sam.py <model_dir> <song>:<start>-<end> "<prompt>" [...]   e.g. run_sam.py weights/sam-audio-small dashi:65-105 "trumpet"
Needs the gated facebook/sam-audio-* weights. Video encoder, span predictor and rankers are not built: text
prompts never touch them and they would not fit next to the transformer on 16 GB.
"""
import json, sys, time, types
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np, soundfile as sf, torch, torchaudio, transformers  # transformers first: it probes for torchcodec
from transformers import AutoTokenizer, ModernBertConfig, T5EncoderModel  # noqa: F401

for name in ("core", "core.audio_visual_encoder", "core.audio_visual_encoder.config", "core.audio_visual_encoder.transformer", "core.vision_encoder",
             "torchcodec", "torchcodec.decoders", "torchcodec.encoders"):  # video and file loading, unused here
    sys.modules[name] = MagicMock()
sys.modules["core.audio_visual_encoder.transformer"] = types.SimpleNamespace(BaseModelOutputWithPooling=object, Transformer=torch.nn.Module)
import sam_audio; M = sys.modules["sam_audio.model.model"]
from sam_audio.processor import SAMAudioProcessor


class NoVision(torch.nn.Module):
    def __init__(self, cfg):
        super().__init__(); self.dim = cfg.dim


M.PerceptionEncoder, M.create_ranker = NoVision, lambda cfg: None
ROOT = Path(__file__).resolve().parents[2] / "data/_bench"
argv = sys.argv[1:]
FP32 = "--fp32" in argv; argv = [a for a in argv if a != "--fp32"]
STEM = None   # "--input-stem bsrofo_sw/other": prompt on a stem instead of the mix
if "--input-stem" in argv: i = argv.index("--input-stem"); STEM = argv[i + 1]; del argv[i:i + 2]
mdir, spec, *prompts = argv
song, _, span = spec.partition(":"); s, e = map(float, span.split("-"))

t = time.time()
cfg = json.loads((Path(mdir) / "config.json").read_text()); cfg["span_predictor"] = None
model = M.SAMAudio(M.SAMAudioConfig(**cfg) if hasattr(M, "SAMAudioConfig") else None)
sd = torch.load(Path(mdir) / "checkpoint.pt", map_location="cpu", weights_only=True, mmap=True)
model.load_state_dict({k: v for k, v in sd.items() if not k.startswith(("vision_encoder", "span_predictor"))}); del sd
model = model.eval().to("mps"); dit = model.transformer.forward


def half_dit(*a, **k):   # fp16 for the transformer only; the codec has an LSTM that must stay fp32
    with torch.autocast("mps", dtype=torch.float16, enabled=not FP32):
        return dit(*a, **k).float()


model.transformer.forward = half_dit
proc = SAMAudioProcessor.from_pretrained(mdir)
print(f"load {time.time()-t:.0f}s", flush=True)

wav, sr = sf.read(ROOT / song / (f"{STEM}.flac" if STEM else "mix.flac"), start=int(s * 44100), frames=int((e - s) * 44100), dtype="float32")
if STEM: wav = wav * 2   # bench stems are stored 6 dB down
x = torchaudio.functional.resample(torch.from_numpy(wav.T.copy()), sr, 48000)
W, H = 10 * 48000, 9 * 48000   # 10 s windows, 1 s cross-fade
for prompt in prompts:
    out = ROOT / song / f"{STEM.replace('/', '-') + '_' if STEM else ''}{Path(mdir).name}{'-fp32' if FP32 else ''}_{span}"; out.mkdir(exist_ok=True); torch.manual_seed(0)
    acc, norm = torch.zeros(x.shape[1]), torch.zeros(x.shape[1]); t = time.time()
    for i in range(0, max(x.shape[1] - 48000, 1), H):
        c = x[:, i:i + W]; b = proc(audios=[c], descriptions=[prompt]).to("mps")
        y = model.separate(b).target[0].float().cpu().reshape(-1)[: c.shape[1]]
        w = torch.ones(len(y)); r = torch.linspace(0.01, 1, 48000)
        if i: w[: 48000] = r
        if i + W < x.shape[1]: w[-48000:] = r.flip(0)
        acc[i:i + len(y)] += y * w; norm[i:i + len(y)] += w
    y = torchaudio.functional.resample(acc / norm.clamp_min(1e-6), 48000, 44100).numpy(); el = time.time() - t
    sf.write(out / f"{prompt.replace(' ', '_')}.flac", 0.5 * np.stack([y, y], 1), 44100, subtype="PCM_24")
    log = out / "_run.json"; d = json.loads(log.read_text()) if log.exists() else {}
    d[prompt] = dict(seconds=el, rtf=el / (e - s)); log.write_text(json.dumps(d)); print("DONE", spec, prompt, f"{el:.0f}s rtf={el/(e-s):.2f}", flush=True)
