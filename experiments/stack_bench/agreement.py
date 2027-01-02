"""SI-SDR (dB) between the same part as produced by two stacks. Agreement is not
correctness: both can share a mistake. Usage: agreement.py song:s-e dirA/stem dirB/stem ..."""
import sys, numpy as np, soundfile as sf
song, span = sys.argv[1].split(":"); s, e = map(int, span.split("-"))
def load(p):
    i = sf.info(p); full = i.duration > (e - s) + 1
    x, sr = sf.read(p, start=s*i.samplerate if full else 0, frames=(e-s)*i.samplerate, always_2d=True, dtype="float32")
    return x
def db(x): return 10*np.log10((x**2).mean()+1e-12)
for a, b in zip(sys.argv[2::2], sys.argv[3::2]):
    A, B = (sum(load(f"data/_bench/{song}/{q}.flac") for q in p.split("+")) for p in (a, b))
    n = min(len(A), len(B)); A, B = A[:n].ravel(), B[:n].ravel()
    k = A@B/(B@B+1e-9); r = A-k*B
    print(f"{song}:{span} {a} ({db(A):.1f}dB) vs {b} ({db(B):.1f}dB): SI-SDR {10*np.log10(((k*B)@(k*B))/(r@r+1e-9)):.1f}", flush=True)
