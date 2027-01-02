"""Minimum guitar counts per track and section -> "counts" in sw_guitars/guitars.json (other entries are kept).

"2+" needs evidence: two positions playing different notes in a 10 s window (the test in guitar_split.judge).
Everything else audible is "1+": one position never proves one guitar. Run after run_guitars.py --write.
usage: guitar_counts.py <song>...
"""
import json, sys
from pathlib import Path
import numpy as np, soundfile as sf
sys.path.insert(0, str(Path(__file__).parent))
from guitar_split import SR, judge

B = Path(__file__).resolve().parents[2] / "data/_bench"
loud = lambda y: 10 * np.log10((y ** 2).mean() + 1e-12) > -50


def rest_counts(x, a, b):
    """a..b holds blended guitar: [start, end, count] runs on a 2.5 s grid"""
    t = np.arange(a, b, 2.5); two = np.zeros(len(t), bool)
    for s in (np.r_[np.arange(a, b - 10 + .01, 2.5), b - 10] if b - a >= 10 else []):   # shorter sections stay 1+
        y = x[int(s * SR):int((s + 10) * SR)]
        if loud(y) and judge(y)["two"]: two[(t + 1.2 >= s) & (t < s + 10)] = True
    out = []
    for s, k in zip(t, two):
        e = min(s + 2.5, b); y = x[int(s * SR):int(e * SR)]
        if not loud(y): continue
        c = "2+" if k else "1+"
        if out and out[-1][2] == c and abs(out[-1][1] - s) < .01: out[-1][1] = round(float(e), 1)
        else: out.append([round(float(s), 1), round(float(e), 1), c])
    return out


for song in sys.argv[1:]:
    d = B / song / "sw_guitars"; x = sf.read(B / song / "bsrofo_sw/guitar.flac", dtype="float32")[0]; C = {}
    for a, b, kind in json.loads((d / "_sections.json").read_text()):
        if kind == "together": C.setdefault("guitar_rest", []).extend(rest_counts(x, a, b)); continue
        for g in {"split": ("guitar_1", "guitar_2"), "one guitar": ("guitar_1",), "distorted": ("guitar_3",)}[kind]:
            if loud(x[int(a * SR):int(b * SR)]): C.setdefault(g, []).append([a, b, "1+"])
    f = d / "guitars.json"; J = json.loads(f.read_text()) if f.exists() else {}; J["counts"] = C; f.write_text(json.dumps(J, indent=1, ensure_ascii=False)); print(song, json.dumps(C))
