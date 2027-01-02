"""SW guitar stem -> sw_guitars/guitar_1.flac, guitar_2.flac, [guitar_3.flac], guitar_rest.flac, guitars.json.

Rule (Fred, 2027-01-02): a track may hold several guitars if it says so, but one guitar must not be spread over two tracks.
So guitars are split only in sections where two positions explain the sound; a section that is not clear goes whole to
guitar_rest ("several guitars"). Wide distorted guitar gets its own track. usage: run_guitars.py <song>... [--write]
"""
import json, sys, time
from pathlib import Path
import numpy as np, soundfile as sf
from scipy.ndimage import median_filter
sys.path.insert(0, str(Path(__file__).parent))
from guitar_split import HOP, N, SR, _cov, judge, separate, walls

B = Path(__file__).resolve().parents[2] / "data/_bench"; FADE = int(.05 * SR)
ts = lambda s: f"{int(s)//60}:{s%60:04.1f}"
NAMES = dict(pair="split", one="one guitar", blend="together", wall="distorted")


def shares(x, a, b):
    """per second: energy share near a, near b, and elsewhere or at no clear position; and level"""
    _, ll, rr, re, im = _cov(x, (3, 9)); f = np.arange(N // 2 + 1) * SR / N; k = (f > 100) & (f < 4000); ll, rr = np.maximum(ll[k], 0), np.maximum(rr[k], 0); w = ll + rr
    ok = (np.hypot(re, im)[k] / np.sqrt(np.maximum(ll * rr, 1e-20)) > .9) & (re[k] > 0); th = np.degrees(np.arctan2(np.sqrt(rr), np.sqrt(ll))); n = int(np.ceil(len(x) / SR)); t = (np.arange(w.shape[1]) * HOP // SR).clip(0, n - 1)
    s = lambda m: np.bincount(t, (w * m).sum(0), n); e = s(1) + 1e-20
    return s(ok & (abs(th - a) < 12)) / e, s(ok & (abs(th - b) < 12)) / e, 10 * np.log10(e / e.max())


for song in [v for v in sys.argv[1:] if v != "--write"]:
    t0 = time.time(); x, _ = sf.read(B / song / "bsrofo_sw/guitar.flac", dtype="float32"); n = int(np.ceil(len(x) / SR)); W = walls(x); inwall = np.zeros(n, bool)
    for a, b in W: inwall[int(a):int(np.ceil(b))] = True
    J = {}   # 10 s windows outside the distorted sections
    for s in range(0, n - 9, 5):
        y = x[s * SR:(s + 10) * SR]
        if inwall[s:s + 10].mean() < .2 and (y ** 2).mean() > 1e-7: J[s] = judge(y)
    two = {s: j for s, j in J.items() if j["two"]}
    print(f"== {song}: distorted {[f'{ts(a)}-{ts(b)}' for a, b in W]}; two guitars in {len(two)} of {len(J)} windows")
    if len(two) < .15 * max(len(J), 1): print("   no split"); continue
    best = [j["pair"] for j in two.values() if j["coherent"] > .7] or [j["pair"] for j in two.values()]; a, b = np.median(np.array(best, float), 0)   # the clearest windows set the positions
    l, r, lev = shares(x, a, b); m = lambda v: median_filter(v, 5); l, r = m(l), m(r); first = min(two)
    near = lambda s: any(abs(s - 5 - q) <= 7 for q in two)
    mode = np.array(["blend"] * n, object)
    for s in range(n):
        if s < first and r[s] < .03: mode[s] = "one"                                   # only one guitar has played so far
        elif l[s] + r[s] > .62 and near(s): mode[s] = "pair"
    runs = []   # merge, drop runs under 6 s
    for s in range(n + 1):
        if s == n or not runs or mode[s] != runs[-1][2]: runs.append([s, s + 1, mode[s] if s < n else "end"])
        else: runs[-1][1] = s + 1
    for u, v, k in runs[:-1]:
        if k == "pair" and v - u < 6: mode[u:v] = "blend"
        if k == "blend" and v - u < 4 and u > 0 and v < n and mode[u - 1] == mode[v] == "pair": mode[u:v] = "pair"
    gains = {k: np.repeat((mode == k).astype(np.float32), SR)[: len(x)] for k in ("pair", "one", "blend")}; gains["wall"] = np.zeros(len(x), np.float32)
    for u, v in W:
        i, j = int(u * SR), int(v * SR)
        for k in ("pair", "one", "blend"): gains[k][i:j] = 0
        gains["wall"][i:j] = 1
    for i in range(1, len(W) + 1):   # seconds cut by a distorted section keep the mode of the whole second next to it
        u, v = W[i - 1]
        for lo, hi, src in ((int(u) * SR, int(u * SR), int(u) - 1), (int(v * SR), (int(v) + 1) * SR, int(v) + 1)):
            if 0 <= src < n:
                for k in ("pair", "one", "blend"): gains[k][lo:hi] = float(mode[src] == k)
    ker = np.hanning(2 * FADE + 1); ker /= ker.sum(); from scipy.signal import fftconvolve
    gains = {k: np.clip(fftconvolve(g, ker, "same"), 0, 1)[:, None].astype(np.float32) for k, g in gains.items()}
    g1, g2, rest = separate(x, a, b); T = dict(guitar_1=gains["pair"] * (g1 + 0) + gains["one"] * x, guitar_2=gains["pair"] * g2, guitar_rest=gains["blend"] * x + gains["pair"] * rest)
    if W: T["guitar_3"] = gains["wall"] * x
    idx = np.argmax(np.concatenate([gains[k] for k in gains], 1)[:: SR // 10], 1); ks = list(gains); sec = []
    for i, q in enumerate(idx):
        if sec and sec[-1][2] == ks[q]: sec[-1][1] = (i + 1) / 10
        else: sec.append([i / 10, (i + 1) / 10, ks[q]])
    print(f"   positions {a:.0f}/{b:.0f}"); [print(f"   {ts(u)}-{ts(v)} {NAMES[k]}") for u, v, k in sec if v - u > .3]
    p = gains["pair"]; q = lambda y: 10 * np.log10((p * y ** 2).sum() + 1e-9); print(f"   in split sections: rest is {q(rest) - q(x):.0f} dB of the guitar; {time.time()-t0:.0f}s; sum error {10*np.log10(((sum(T.values()) - x) ** 2).sum() / (x ** 2).sum()):.0f} dB")
    if "--write" in sys.argv:
        out = B / song / "sw_guitars"; out.mkdir(exist_ok=True)
        for k, y in T.items(): sf.write(out / f"{k}.flac", y, SR, subtype="PCM_24")
        (out / "_sections.json").write_text(json.dumps([[u, v, NAMES[k]] for u, v, k in sec if v - u > .3]))
