"""Stem activity over time and mix reconstruction. usage: activity.py <song> <stack> [...]
Prints, per stem, overall level and a text timeline (one char per 5 s; level relative to the mix)."""
import json, sys
from pathlib import Path
import numpy as np, soundfile as sf
ROOT = Path(__file__).resolve().parents[2] / "data/_bench"
song = sys.argv[1]
mix, sr = sf.read(ROOT / song / "mix.flac", dtype="float32")
# stems are stored 6 dB down (see run_separator.py), so they are doubled on load
def env(x, w=5):
    n = int(w * sr); x = x[: len(x) // n * n].reshape(-1, n, 2)
    return 10 * np.log10((x ** 2).mean((1, 2)) + 1e-12)
me = env(mix)
print(song, "dur", round(len(mix) / sr), "| ruler: each char = 5 s, digit = minute start")
print(" " * 24 + "".join(str(i // 12 % 10) if i % 12 == 0 else "." for i in range(len(me))))
for stack in sys.argv[2:]:
    tot = np.zeros_like(mix)
    for f in sorted((ROOT / song / stack).glob("*.flac")):
        x, _ = sf.read(f, dtype="float32"); x = x * 2; n = min(len(x), len(mix)); tot[:n] += x[:n]
        r = env(x) - me[: len(env(x))]
        # '#' within 10 dB of the mix, '+' 20, '-' 30, ' ' below
        line = "".join("#" if v > -10 else "+" if v > -20 else "-" if v > -30 else " " for v in r)
        print(f"{stack[:11]:>11} {f.stem[:11]:>11} {line} {10*np.log10((x**2).mean()/(mix**2).mean()+1e-12):6.1f}")
    print(f"{stack} sum-of-stems residual: {10*np.log10(((mix-tot)**2).mean()/(mix**2).mean()):.1f} dB rel. mix")
