"""Run DeFormer over bench songs. usage: run_deformer.py <s|m> <song>[:start-end] ... [--hop 3.5]"""
import argparse, json, sys, time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch

sys.path.insert(0, str(Path(__file__).parent))
from deformer import load_model
from deformer_lowmem import lowmem

ROOT = Path(__file__).resolve().parents[2]
p = argparse.ArgumentParser()
p.add_argument("size", choices=["s", "m"]); p.add_argument("songs", nargs="+"); p.add_argument("--hop", type=float, default=3.5)
p.add_argument("--input-stem", help="e.g. bsrofo_sw/other: separate another stack's stem instead of the mix")
a = p.parse_args()
model = lowmem(load_model(ROOT / f"weights/deformer_{a.size}.pt", "mps"))


def stream(wav, sr, out, hop_s, gate=0.0):
    """Same overlap-add as deformer.Separator, but finished audio goes straight to disk.

    Keeping 12 stereo stems of a 7-minute song in RAM next to the model pushes 16 GB into swap.
    """
    seg, n = model.cfg.segment_samples, len(wav)
    assert sr == model.cfg.sample_rate
    x = torch.from_numpy(np.ascontiguousarray(wav.T)); x = torch.nn.functional.pad(x, (0, max(0, seg - n)))
    hop = int(round(hop_s * sr)); starts = list(range(0, max(x.shape[1] - seg, 0) + 1, hop))
    if starts[-1] + seg < x.shape[1]:
        starts.append(x.shape[1] - seg)
    w = torch.hann_window(seg).clamp_min(1e-2); names = list(model.cfg.sources)
    acc, norm = torch.zeros(len(names), 2, seg), torch.zeros(seg); pos = 0
    # stored 6 dB down, see run_separator.py
    files = [sf.SoundFile(out / f"{k}.flac", "w", sr, 2, "PCM_24") for k in names]; t0 = time.time()

    def flush(k):
        nonlocal acc, norm, pos
        k = min(k, seg); y = (0.5 * acc[..., :k] / norm[:k].clamp_min(1e-8))[..., : max(0, n - pos)]
        for f, z in zip(files, y): f.write(z.numpy().T)
        acc = torch.cat([acc[..., k:], torch.zeros(len(names), 2, k)], -1); norm = torch.cat([norm[k:], torch.zeros(k)]); pos += k

    with torch.no_grad():
        for i, s in enumerate(starts):
            if s > pos: flush(s - pos)
            if float(x[:, s:s + seg].pow(2).mean().sqrt()) < gate:   # near-silent stem window: write silence, save ~21 s
                norm += w; continue
            for attempt in range(3):   # cached MPS blocks can hit the memory cap when other apps are busy
                try:
                    y = model(x[None, :, s:s + seg].to("mps")).float().cpu()[0]; break
                except RuntimeError as err:
                    if "out of memory" not in str(err) or attempt == 2: raise
                    torch.mps.empty_cache(); time.sleep(5)
            acc += y * w; norm += w; torch.mps.empty_cache()
            if i % 10 == 0: print(f"  {out.name} {i + 1}/{len(starts)} {time.time() - t0:.0f}s", flush=True)
    flush(seg)
    for f in files: f.close()
    return names


for spec in a.songs:
    song, _, span = spec.partition(":")
    d = ROOT / "data/_bench" / song
    name = f"deformer_{a.size}" if not a.input_stem else a.input_stem.replace("/", "-") + f"_deformer_{a.size}"
    out = d / (name + (f"_{span}" if span else ""))
    if (out / "_run.json").exists():
        continue
    out.mkdir(parents=True, exist_ok=True)
    gate = 0.0
    wav, sr = sf.read(d / f"{a.input_stem or 'mix'}.flac", dtype="float32", always_2d=True)
    if a.input_stem:
        wav = wav * 2  # undo the 6 dB headroom
        gate = float(np.sqrt((sf.read(d / "mix.flac", dtype="float32")[0] ** 2).mean())) * 10 ** (-30 / 20)   # 30 dB under the mix
    if span:
        s, e = (float(x) for x in span.split("-")); wav = wav[int(s * sr):int(e * sr)]
    t = time.time(); stems = stream(wav, sr, out, a.hop, gate); el = time.time() - t
    dur = len(wav) / sr
    (out / "_run.json").write_text(json.dumps(dict(model=f"deformer_{a.size}", seconds=el, audio=dur, rtf=el / dur, hop=a.hop, stems=list(stems))))
    print("DONE", out.name, song, f"{el:.0f}s rtf={el/dur:.2f}", flush=True)
