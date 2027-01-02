"""Follow each guitar through the song: learn it where it is clear, then continue it in sections with reverb, drift or overlap.

A guitar = where it sits (spatial covariance per frequency) x what it sounds like (spectral templates from its clear sections).
Known-answer mixes: two guitars 11-17 dB above the leak even with strong reverb; one guitar against a wide distorted one 9 dB.
Sections nobody can take apart stay whole in guitar_rest. usage, after run_guitars.py --write: follow_guitars.py <song>... [--write]
"""
import json, sys
from pathlib import Path
import numpy as np, soundfile as sf
from scipy.signal import stft,istft
SR=44100; N,H=4096,1024
T=lambda y:stft(y.T,SR,nperseg=N,noverlap=N-H)[2].astype(np.complex64)
def cov(Z): return np.stack([abs(Z[0])**2,abs(Z[1])**2,(Z[0]*Z[1].conj())],0)   # ll, rr, lr
def spatial(y):
    C=cov(T(y)).mean(2); C=np.stack([np.convolve(c,np.ones(9)/9,"same") for c in C]); tr=(C[0]+C[1]).real+1e-15; C=C/tr
    C[0]+=.005; C[1]+=.005; return C/1.01                                          # 3 x F
def spectral(y,k,it=60,seed=0):
    V=(abs(T(y))**2).sum(0)+1e-12; r=np.random.default_rng(seed); W=r.random((V.shape[0],k))+.1; A=r.random((k,V.shape[1]))+.1; W*=V.mean()/ (W@A).mean()
    for _ in range(it):
        E=W@A; A*=np.sqrt((W.T@(V/E**2))/(W.T@(1/E))); E=W@A; W*=np.sqrt(((V/E**2)@A.T)/((1/E)@A.T)); s=W.sum(0); W/=s; A*=s[:,None]
    return W
def inv(M): d=(M[0].real*M[1].real-abs(M[2])**2); d=np.maximum(d,1e-30); return np.stack([M[1]/d,M[0]/d,-M[2]/d])
def tr2(A,B): return (A[0]*B[0]+A[1]*B[1]).real+2*(A[2]*B[2].conj()).real          # trace of a product of Hermitian matrices
def quad(I,X):                                                                   # I X I
    a,b,c=I; x,y,z=X; p=a*x+c*z.conj(); q=a*z+c*y; r=c.conj()*x+b*z.conj(); s=c.conj()*z+b*y
    return np.stack([p*a+q*c.conj(),r*c+s*b,p*c+q*b])
def fit(x,Rs,Ws,it=40,free=0,adapt=False):
    Z=T(x); X=cov(Z); F,M=Z.shape[1:]; e=(X[0]+X[1]).real.mean(1,keepdims=True)*1e-4+1e-14; X[0]+=e; X[1]+=e
    if Ws is None: S=[np.repeat((X[0]+X[1]).real[None],1,0)[0]/len(Rs)+1e-14 for _ in Rs]
    else: Ws=[w.copy()+1e-9 for w in Ws]; As=[np.full((w.shape[1],M),(X[0]+X[1]).real.sum(0).mean()/w.shape[1]/len(Rs)) for w in Ws]; S=[w@a+1e-14 for w,a in zip(Ws,As)]
    Rf=[R[:,:,None] for R in Rs]
    for i in range(it):
        for k in range(len(Rs)):
            Sg=sum(s*R for s,R in zip(S,Rf)); I=inv(Sg); num=np.maximum(tr2(quad(I,X),Rf[k]),0); den=np.maximum(tr2(I,Rf[k]),1e-20)
            if Ws is None:
                from scipy.ndimage import uniform_filter; S[k]=S[k]*np.sqrt(uniform_filter(num*S[k],(3,5))/np.maximum(uniform_filter(den*S[k],(3,5)),1e-30))+1e-16
            else:
                As[k]*=np.sqrt((Ws[k].T@num)/(Ws[k].T@den)); 
                if adapt and i>=it//2:
                    Ws[k]*=np.sqrt((num@As[k].T)/np.maximum(den@As[k].T,1e-30))
                S[k]=Ws[k]@As[k]+1e-14
    if free:                                                                     # a few per-bin steps from the model
        for i in range(free):
            for k in range(len(Rs)):
                Sg=sum(s*R for s,R in zip(S,Rf)); I=inv(Sg); S[k]=S[k]*np.sqrt(np.maximum(tr2(quad(I,X),Rf[k]),1e-20)/np.maximum(tr2(I,Rf[k]),1e-20))
    Sg=sum(s*R for s,R in zip(S,Rf)); I=inv(Sg)
    def run(y):
        Y=T(y); v=(I[0]*Y[0]+I[2]*Y[1],I[2].conj()*Y[0]+I[1]*Y[1]); o=[]
        for s,R in zip(S,Rf):
            q=np.stack([s*(R[0]*v[0]+R[2]*v[1]),s*(R[2].conj()*v[0]+R[1]*v[1])]); w=istft(q,SR,nperseg=N,noverlap=N-H)[1].T[:len(y)].real; o.append(np.pad(w,((0,len(y)-len(w)),(0,0))).astype(np.float32))
        return o
    return run


sys.path.insert(0, str(Path(__file__).parent))
from guitar_split import judge

B = Path(__file__).resolve().parents[2] / "data/_bench"
# Who plays where, as heard by Fred (2027-01-02): start, end, guitars. The last one takes everything the others don't.
HEARD = {"nide": [(265.0, 290.9, ("guitar_2", "guitar_3"))]}

# Decided by hand from position and tone measurements where the automatic rule was wrong or silent
PAIR = ("guitar_1", "guitar_2")
FIX = {"chuang": [(0.0, 12.0, "rest")], "dingxi": [(336.0, 340.0, PAIR), (347.0, 351.5, PAIR), (351.5, 364.6, ("guitar_1",))]}


def point(t, d=.3):
    c, s = np.cos(np.radians(t)), np.sin(np.radians(t)); F = N // 2 + 1
    return np.stack([np.full(F, (1 - d) * c * c + d / 2), np.full(F, (1 - d) * s * s + d / 2), np.full(F, (1 - d) * c * s + 0j)])


def main(song, write):
    d = B / song / "sw_guitars"; x = sf.read(B / song / "bsrofo_sw/guitar.flac", dtype="float32")[0]; sec = json.loads((d / "_sections.json").read_text()); cut = lambda y, a, b: y[int(a * SR):int(b * SR)]
    G = {k: sf.read(d / f"{k}.flac", dtype="float32")[0] for k in ("guitar_1", "guitar_2", "guitar_3") if (d / f"{k}.flac").exists()}
    sp = lambda k, kind: np.concatenate([cut(G[k], a, b) for a, b, q in sec if q == kind])[: 60 * SR]
    W = {k: spectral(sp(k, "split"), 48) for k in ("guitar_1", "guitar_2")}; R = {k: spatial(sp(k, "split")) for k in W}
    if "guitar_3" in G: y = sp("guitar_3", "distorted"); W["guitar_3"] = spectral(y, 48); R["guitar_3"] = spatial(y)
    plan = []                                                                    # start, end, guitars or "rest", positions
    for a, b, kind in sec:
        if kind == "distorted": plan.append((a, b, ("guitar_3",), None)); continue
        if kind == "one guitar": plan.append((a, b, ("guitar_1",), None)); continue
        h = [v for v in HEARD.get(song, []) if v[0] < b - 1 and v[1] > a + 1]
        if h: plan.append((a, b, h[0][2], None)); continue
        t = np.arange(a, b, 2.5); two = np.full(len(t), kind == "split"); P = [[] for _ in t]
        for s in (np.r_[np.arange(a, b - 10 + .01, 2.5), b - 10] if b - a >= 10 else []):
            y = cut(x, s, s + 10)
            if (y ** 2).mean() < 1e-5: continue
            j = judge(y); hit = (t + 1.2 >= s) & (t < s + 10)
            if j["two"] and j["pair"][0] < 45 < j["pair"][1]:
                two |= hit
                for i in np.where(hit)[0]: P[i].append(j["pair"])
        i = 0
        while i < len(t):
            k = i
            while k < len(t) and two[k] == two[i]: k += 1
            u, v = float(t[i]), float(t[k]) if k < len(t) else float(b); q = [p for r in P[i:k] for p in r]
            plan.append((u, v, ("guitar_1", "guitar_2") if two[i] else "rest", tuple(np.median(np.array(q, float), 0)) if q else None)); i = k
    # short unclear gaps next to a split section join it
    for i, (a, b, g, p) in enumerate(plan):
        n = [plan[j] for j in (i - 1, i + 1) if 0 <= j < len(plan) and plan[j][2] == ("guitar_1", "guitar_2")]
        if g == "rest" and b - a < 3 and n: plan[i] = (a, b, n[0][2], n[0][3])
    for a, b, g in FIX.get(song, []):
        new = []
        for u, v, h, p in plan:                                                  # cut the fixed stretch out of whatever covers it
            if v <= a or u >= b: new.append((u, v, h, p)); continue
            if u < a: new.append((u, a, h, p))
            if v > b: new.append((b, v, h, p))
        plan = new + [(a, b, g, None)]
    plan.sort(key=lambda v: v[0])
    out = {k: np.zeros_like(x) for k in [*G, "guitar_rest"]}; M = int(.05 * SR); pad = int(1 * SR)
    for a, b, g, p in plan:
        i, j = int(a * SR), min(int(b * SR), len(x)); lo, hi = max(i - pad, 0), min(j + pad, len(x)); y = x[lo:hi]
        if g == "rest": part = {"guitar_rest": y}
        elif len(g) == 1: part = {g[0]: y}
        elif (y ** 2).mean() < 1e-7: part = {"guitar_rest": y}
        else:
            Rs = [point(t) for t in p] if p else [R[k] for k in g]; part = dict(zip(g, fit(y, Rs, [W[k] for k in g], adapt=True)(y)))
        w = np.zeros(hi - lo, np.float32); w[i - lo:j - lo] = 1                   # 0.05 s crossfades that add up to 1
        r = np.linspace(0, 1, 2 * M, dtype=np.float32)
        if i > lo: w[i - lo - M:i - lo + M] = r
        if j < hi: w[j - lo - M:j - lo + M] = r[::-1]
        for k, v in part.items(): out[k][lo:hi] += w[:, None] * v
        lv = lambda y: 10 * np.log10((y[i - lo:j - lo] ** 2).mean() + 1e-9); print(f"   {int(a)//60}:{a%60:04.1f}-{int(b)//60}:{b%60:04.1f} {g} {p and tuple(int(q) for q in p)} " + " ".join(f"{k}={lv(v):.0f}" for k, v in part.items()), flush=True)
    print(song, f"sum error {10*np.log10(((sum(out.values()) - x) ** 2).sum() / (x ** 2).sum()):.0f} dB; peak", {k: round(float(abs(v).max()), 2) for k, v in out.items()})
    if write:
        for k, v in out.items(): sf.write(d / f"{k}.flac", v, SR, subtype="PCM_24")
        (d / "_plan.json").write_text(json.dumps([[a, b, g if g == "rest" else list(g)] for a, b, g, _ in plan]))


if __name__ == "__main__":
    for s in [v for v in sys.argv[1:] if v != "--write"]: main(s, "--write" in sys.argv)
