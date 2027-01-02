"""One track per guitar, from a stereo guitar stem.

1. Per 10 s window, find the positions single guitars sit at (time-frequency bins where left and right are coherent).
2. Two positions count as two guitars only if, after unmixing them linearly, they play different notes. One guitar in
   wide stereo gives two positions but the same notes. (Masks cannot be used for this check: they make any two layers look different.)
3. Split with a 2-channel Wiener filter whose model is: guitar at angle a + guitar at angle b + a wide/uncertain rest.
   The three outputs add up to the input.
4. Sections of wide, distorted guitar (noise-like, and at no single position) are found separately, with sharp edges.
"""
import itertools
import librosa, numpy as np
from scipy.ndimage import gaussian_filter1d, median_filter, uniform_filter, uniform_filter1d
from scipy.signal import find_peaks, istft, stft

SR, N, HOP = 44100, 4096, 1024
SAME = 0.70   # note similarity above this = one guitar. Synthetic wide single guitars: 0.76 to 1.00


def _cov(x, size=(3, 5)):
    _, _, Z = stft(x.T, SR, nperseg=N, noverlap=N - HOP); u = lambda a: uniform_filter(a, size); c = Z[0] * Z[1].conj()
    return Z, u(np.abs(Z[0]) ** 2), u(np.abs(Z[1]) ** 2), u(c.real), u(c.imag)


def positions(x):
    """[(angle, weight)], share of coherent energy. 0 = left, 45 = centre, 90 = right."""
    Z, ll, rr, re, im = _cov(x); f = np.arange(Z.shape[1]) * SR / N; k = (f > 100) & (f < 5000); ll, rr, re, im = (np.maximum(v[k], 0) if i < 2 else v[k] for i, v in enumerate((ll, rr, re, im)))
    w = ll + rr; coh = np.hypot(re, im) / np.sqrt(np.maximum(ll * rr, 1e-20)); ok = (coh > .95) & (re > 0) & (w > w.max() * 1e-5)
    h, _ = np.histogram(np.degrees(np.arctan2(np.sqrt(rr), np.sqrt(ll)))[ok], bins=45, range=(0, 90), weights=w[ok])
    g = gaussian_filter1d(h / (h.sum() + 1e-20), 1); p, _ = find_peaks(np.r_[0, g, 0], height=.02, prominence=.01)
    return [(int(q - 1) * 2 + 1, float(g[q - 1])) for q in p], float(w[ok].sum() / (w.sum() + 1e-20))


def unmix(x, a, b):
    a, b = np.radians([a, b]); return x @ np.linalg.inv(np.array([[np.cos(a), np.cos(b)], [np.sin(a), np.sin(b)]])).T


def similarity(u):
    C = [np.abs(librosa.cqt(u[:, i], sr=SR, hop_length=1024, fmin=82.4, n_bins=54)) for i in (0, 1)]
    return float(np.corrcoef(*(np.log1p(c / (np.percentile(c, 90) + 1e-9)).ravel() for c in C))[0, 1])


def judge(x, gap=14):
    """-> dict(peaks, coherent, pair, sim, two)"""
    p, c = positions(x); best = None
    for (a, ha), (b, hb) in itertools.combinations(p, 2):
        if b - a >= gap: best = max(best or (0,), (min(ha, hb), a, b))
    if not best: return dict(peaks=p, coherent=c, pair=None, sim=None, two=False)
    s = similarity(unmix(x, *best[1:])); return dict(peaks=p, coherent=c, pair=best[1:], sim=s, two=s < SAME)


def separate(x, a, b, strict=0.0, also=()):
    """-> guitar at a, guitar at b, rest (stereo, same length).

    strict > 0 keeps a time-frequency bin in a guitar's track only if that guitar makes up more than this share of the bin
    (soft step); everything doubtful goes to the rest. `also`: signals to pass through the same filters, to measure leakage.
    """
    Z, ll, rr, re, _ = _cov(x); a, b = np.radians([a, b]); d = [np.array([np.cos(t), np.sin(t)]) for t in (a, b)]
    A = np.stack([[v[0] ** 2, v[1] ** 2, v[0] * v[1]] for v in d] + [[1, 1, 0]], 1)   # powers -> (ll, rr, lr)
    P = np.maximum(np.einsum("ij,jft->ift", np.linalg.inv(A), np.stack([ll, rr, re])), 0); P[2] += 1e-3 * (ll + rr) + 1e-14
    R = [[P[0] * d[0][i] * d[0][j] + P[1] * d[1][i] * d[1][j] + P[2] * (i == j) for j in (0, 1)] for i in (0, 1)]; det = R[0][0] * R[1][1] - R[0][1] ** 2
    share = P / P.sum(0); g = 1 / (1 + np.exp((strict - share[:2]) / .05)) if strict else np.ones_like(share[:2])

    def run(Z):
        v0, v1 = (R[1][1] * Z[0] - R[0][1] * Z[1]) / det, (R[0][0] * Z[1] - R[0][1] * Z[0]) / det; S = []
        for k in (0, 1):
            s = g[k] * P[k] * (d[k][0] * v0 + d[k][1] * v1); S.append(np.stack([d[k][0] * s, d[k][1] * s]))
        S.append(Z - S[0] - S[1]); out = []
        for s in S:
            y = istft(s, SR, nperseg=N, noverlap=N - HOP)[1].T[: len(x)]; out.append(np.pad(y, ((0, len(x) - len(y)), (0, 0))).astype(np.float32))
        return out
    parts = run(Z); return (parts, [run(stft(y.T, SR, nperseg=N, noverlap=N - HOP)[2]) for y in also]) if also else parts


def _edge(x, t, sign):
    """Sharpest rise (sign 1) or fall (-1) of the quieter frequency bands within 1.5 s of t: a distorted guitar fills them, a single note does not."""
    H, a = 512, max(int((t - 1.8) * SR), 0); y = x[a:int((t + 1.8) * SR)]
    P = sum(np.abs(librosa.stft(y[:, i], n_fft=2048, hop_length=H)) ** 2 for i in (0, 1))
    P = np.percentile(10 * np.log10(librosa.feature.melspectrogram(S=P, sr=SR, n_mels=40, fmin=80, fmax=6000) + 1e-7), 30, axis=0); n = 17
    d = [sign * (P[i:i + n].mean() - P[i - n:i].mean()) if n <= i <= len(P) - n else -99 for i in range(len(P))]; i = int(np.argmax(d))
    return a / SR + i * H / SR, d[i]


def walls(x, flat=-12.5, wide=.35, minlen=2.5, gap=2.5):
    """[(start, end)] seconds of wide distorted guitar."""
    H = 512; P = sum(np.abs(librosa.stft(x[:, i], n_fft=N, hop_length=H)) ** 2 for i in (0, 1)); f = np.arange(P.shape[0]) * SR / N; P = P[(f > 300) & (f < 4000)] + 1e-12
    fl = 10 * np.log10(np.exp(np.log(P).mean(0)) / P.mean(0)); lev = 10 * np.log10(P.mean(0)); on = (median_filter(fl, 87) > flat) & (uniform_filter1d(lev, 43) > np.percentile(lev, 95) - 20)
    d = np.diff(np.r_[0, on.astype(int), 0]); m = []
    for a, b in zip(np.where(d == 1)[0] * H / SR, np.where(d == -1)[0] * H / SR):
        if m and a - m[-1][1] < gap: m[-1][1] = b
        else: m.append([a, b])
    out = []
    for a, b in m:
        if b - a < minlen: continue
        (a, da), (b, db) = _edge(x, a, 1), _edge(x, b, -1)
        if b - a < minlen: continue
        _, ll, rr, re, im = _cov(x[int(a * SR):int(b * SR)], (3, 9)); f = np.arange(N // 2 + 1) * SR / N; k = (f > 100) & (f < 4000); w = (ll + rr)[k]
        ok = (np.hypot(re, im) / np.sqrt(np.maximum(ll * rr, 1e-20)) > .9)[k] & (re[k] > 0)
        if w[ok].sum() / w.sum() < wide and max(da, db) > 8: out.append((a, b))
    return out
