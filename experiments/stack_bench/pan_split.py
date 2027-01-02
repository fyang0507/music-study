"""Split one stereo stem into left / centre / right layers by where each time-frequency bin is panned.

Rock guitars are usually double-tracked or hard-panned, so this separates *players* that an instrument
model keeps in one stem. It cannot split two guitars sitting at the same pan position.

usage: pan_split.py <stem.flac> <out_dir> [--edge 0.35]     writes L.flac C.flac R.flac (sum == input)
"""
import argparse
from pathlib import Path
import numpy as np, soundfile as sf
from scipy.signal import istft, stft


def pan_index(L, R):
    """-1 = hard left, 0 = centre, +1 = hard right, from smoothed channel energies."""
    from scipy.ndimage import uniform_filter
    l, r = (uniform_filter(np.abs(x) ** 2, (3, 5)) for x in (L, R))
    return (r - l) / (r + l + 1e-12)


def split(x, sr, edge=0.35, soft=0.1, n=4096, hop=1024):
    _, _, Z = stft(x.T, sr, nperseg=n, noverlap=n - hop)
    p = pan_index(Z[0], Z[1])
    left = 1 / (1 + np.exp((p + edge) / (soft / 2)))
    right = 1 / (1 + np.exp((edge - p) / (soft / 2)))
    masks = dict(L=left, C=np.clip(1 - left - right, 0, 1), R=right)
    out = {}
    for k, m in masks.items():
        _, y = istft(Z * m[None], sr, nperseg=n, noverlap=n - hop)
        y = y.T[: len(x)]
        out[k] = np.pad(y, ((0, len(x) - len(y)), (0, 0)))
    return out


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("stem"); a.add_argument("out", type=Path); a.add_argument("--edge", type=float, default=0.35)
    a = a.parse_args()
    x, sr = sf.read(a.stem, dtype="float32"); a.out.mkdir(parents=True, exist_ok=True)
    e = (x ** 2).sum()
    for k, y in split(x, sr, a.edge).items():
        sf.write(a.out / f"{k}.flac", y, sr, subtype="PCM_24"); print(k, f"{10*np.log10((y**2).sum()/e+1e-12):.1f} dB of stem")
