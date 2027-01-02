"""Run one audio-separator model over bench songs: data/_bench/<song>/<stack>/<stem>.flac + timing.

All bench stems are stored 6 dB down (HEADROOM). audio-separator peak-normalises every stem on its own
when it exceeds full scale, which silently changes the balance between stems; feeding the mix 6 dB down
avoids that, and keeps FLAC from clipping.

usage: run_separator.py <stack-name> <model-file> <song> [<song> ...] [--input-stem STACK/STEM]
"""
import argparse, json, logging, re, time
from pathlib import Path

import soundfile as sf
from audio_separator.separator import Separator

ROOT = Path(__file__).resolve().parents[2]
p = argparse.ArgumentParser()
p.add_argument("stack"); p.add_argument("model"); p.add_argument("songs", nargs="+")
p.add_argument("--input-stem", help="separate another stack's stem instead of the mix")
a = p.parse_args()

HEADROOM = 0.5
for song in a.songs:
    d = ROOT / "data/_bench" / song
    out = d / a.stack
    if (out / "_run.json").exists():
        continue
    out.mkdir(parents=True, exist_ok=True)
    src = d / (f"{a.input_stem}.flac" if a.input_stem else "mix.flac")
    wav, sr = sf.read(src, dtype="float32")
    tmp = out / "_in.wav"; sf.write(tmp, wav * (1 if a.input_stem else HEADROOM), sr, subtype="FLOAT")
    sep = Separator(output_dir=str(out), output_format="WAV", model_file_dir=str(ROOT / "weights/audio-separator"),
                    normalization_threshold=1.0, log_level=logging.WARNING)
    sep.load_model(a.model)
    t = time.time(); files = sep.separate(str(tmp)); el = time.time() - t
    stems = []
    for f in files:
        f = out / Path(f).name
        stem = re.search(r"_\(([^)]+)\)_", f.name).group(1).lower()
        wav, sr = sf.read(f, dtype="float32")
        sf.write(out / f"{stem}.flac", wav, sr, subtype="PCM_24"); f.unlink(); stems.append(stem)
    tmp.unlink()
    dur = sf.info(src).duration
    (out / "_run.json").write_text(json.dumps(dict(model=a.model, seconds=el, audio=dur, rtf=el / dur, stems=stems)))
    print("DONE", a.stack, song, f"{el:.0f}s rtf={el/dur:.2f}", stems, flush=True)
