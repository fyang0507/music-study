"""Build data/_bench/listen: short clips named <part>__<stack>.flac, so neighbours in Finder are A/B pairs.

Levels are restored to the level inside the mix (bench stems are stored 6 dB down); near-silent stems are skipped.
usage: make_listen.py excerpts | full
"""
import shutil, sys
from pathlib import Path
import numpy as np, soundfile as sf

B = Path(__file__).resolve().parents[2] / "data/_bench"; L = B / "listen"
EX = [("dashi", 65, 105, "1_大石碎胸口_0105_低音弦乐+木吉他电吉他"), ("dashi", 185, 225, "2_大石碎胸口_0305_弦乐接小号"),
      ("dashi", 380, 420, "3_大石碎胸口_0620_小号+失真吉他"), ("nide", 150, 190, "4_你的城市_0230_双吉他+钢琴"),
      ("chuang", 110, 150, "5_床_0150"), ("dingxi", 20, 60, "6_定西_0020_管弦乐前奏"), ("dingxi", 270, 310, "7_定西_0430_全乐队")]
STACK = {"htdemucs6s": "HTDemucs6s", "fission_small": "stemfission", "bsrofo_sw": "SW", "sw_drumsep": "SW+drumsep", "sw_guitars": "SW+guitars",
         "deformer_s": "DeFormerS", "deformer_m": "DeFormerM", "sam-audio-small": "SAM", "bsrofo_sw-other_deformer_s": "SWother+DeFormerS",
         "bsrofo_sw-guitar_deformer_s": "SWguitar+DeFormerS", "bsrofo_sw-other_sam-audio-small": "SWother+SAM", "bsrofo_sw-guitar_sam-audio-small": "SWguitar+SAM"}
PART = {"wind": "brass-wind", "trumpet": "brass-wind_trumpet", "brass_section": "brass-wind_section", "string_section": "strings_section", "cello": "strings_cello",
        "ac_guitar": "guitar_acoustic", "acoustic_guitar": "guitar_acoustic", "e_guitar": "guitar_electric", "electric_guitar": "guitar_electric",
        "lead_electric_guitar": "guitar_lead", "rhythm_electric_guitar": "guitar_rhythm",
        **{k: f"drums_{k}" for k in ("kick", "snare", "toms", "hh", "ride", "crash")}}


def clip(src, dst, *a, **k):
    try: return _clip(src, dst, *a, **k)
    except sf.LibsndfileError: print("skipped, unreadable or still being written:", src); return 0


def _clip(src, dst, s=None, e=None, gain=2.0):
    i = sf.info(src); cut = s is not None and i.duration > (e - s) + 1
    x, sr = sf.read(src, start=int(s * i.samplerate) if cut else 0, frames=int((e - s) * i.samplerate) if cut else -1, dtype="float32", always_2d=True)
    if gain != 1 and 20 * np.log10(np.sqrt((x ** 2).mean()) * gain + 1e-9) < -48: return 0
    sf.write(dst, np.clip(x * gain, -1, 1), sr, subtype="PCM_16"); return 1


if sys.argv[1] == "excerpts":
    for song, s, e, name in EX:
        out = L / name; shutil.rmtree(out, ignore_errors=True); out.mkdir(parents=True); n = clip(B / song / "mix.flac", out / "0_mix.flac", s, e, 1.0)
        for d in sorted((B / song).iterdir()):
            key = d.name.removesuffix(f"_{s}-{e}")
            if key not in STACK or not any(d.glob("*.flac")): continue
            if d.name == key and not (sf.info(next(d.glob("*.flac"))).duration > e): continue   # full-song folders
            for f in d.glob("*.flac"): n += clip(f, out / f"{PART.get(f.stem, f.stem)}__{STACK[key]}.flac", s, e)
        for m in (B / song / f"midi_{s}-{e}").glob("*.mid"):
            if "_pan_" in m.name: continue   # from the old left/centre/right split
            shutil.copy(m, out / f"midi__{m.name}"); n += 1
        print(name, n)
else:
    for song, title in (("dashi", "大石碎胸口"), ("nide", "你的城市"), ("chuang", "床"), ("dingxi", "定西")):
        out = L / f"整首_推荐stack_{title}"; shutil.rmtree(out, ignore_errors=True); out.mkdir(parents=True); n = 0
        for key in ("bsrofo_sw", "sw_drumsep", "sw_guitars", "bsrofo_sw-other_deformer_s"):
            for f in sorted((B / song / key).glob("*.flac")): n += clip(f, out / f"{PART.get(f.stem, f.stem)}__{STACK[key]}.flac")
        print(title, n)
