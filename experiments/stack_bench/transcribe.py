"""Basic Pitch on stem excerpts + checks that need no ground truth.

usage: transcribe.py <start> <end> <out_dir> <stem.flac> [...]
chroma: correlation between the notes' pitch classes and the stem's own chromagram, per frame (1 = agrees).
"""
import sys, tempfile
from pathlib import Path
import librosa, mir_eval, numpy as np, pretty_midi, soundfile as sf
from basic_pitch import ICASSP_2022_MODEL_PATH
from basic_pitch.inference import Model, predict

def notes(model, f, s, e, out):
    x, sr = sf.read(f, start=int(s * 44100), frames=int((e - s) * 44100), dtype="float32", always_2d=True)
    with tempfile.NamedTemporaryFile(suffix=".wav") as t:
        sf.write(t.name, x, sr); _, midi, ev = predict(t.name, model, minimum_note_length=80, onset_threshold=0.5, frame_threshold=0.3)
    out.mkdir(parents=True, exist_ok=True); tag = f"{Path(f).parent.name}_{Path(f).stem}"; midi.write(str(out / f"{tag}.mid"))
    return tag, x.mean(1), sr, sorted((float(a), float(b), int(p)) for a, b, p, *_ in ev)

def stats(x, sr, n, dur):
    hop = 512; C = librosa.feature.chroma_cqt(y=x, sr=sr, hop_length=hop); R = np.zeros_like(C); poly = np.zeros(C.shape[1])
    for a, b, p in n:
        i, j = int(a * sr / hop), int(b * sr / hop) + 1; R[p % 12, i:j] = 1; poly[i:j] += 1
    ok = poly > 0
    c = [np.corrcoef(C[:, t], R[:, t])[0, 1] for t in np.where(ok)[0] if 0 < R[:, t].sum() < 12 and C[:, t].std() > 1e-6]
    return len(n) / dur, poly[ok].mean() if ok.any() else 0, float(np.mean(c)) if c else 0

def f1(a, b):
    if not a or not b: return 0.0
    iv = lambda n: (np.array([[x[0], x[1]] for x in n]), librosa.midi_to_hz(np.array([x[2] for x in n])))
    (ia, pa), (ib, pb) = iv(a), iv(b)
    return mir_eval.transcription.precision_recall_f1_overlap(ia, pa, ib, pb, onset_tolerance=0.05, offset_ratio=None)[2]

if __name__ == "__main__":
    s, e, out = float(sys.argv[1]), float(sys.argv[2]), Path(sys.argv[3]); model = Model(ICASSP_2022_MODEL_PATH); R = {}
    for f in sys.argv[4:]:
        tag, x, sr, n = notes(model, f, s, e, out); R[tag] = n; d, p, c = stats(x, sr, n, e - s)
        ps = [q[2] for q in n] or [0]
        print(f"{tag:>34} notes/s {d:5.1f}  polyphony {p:4.1f}  chroma {c:.2f}  range {librosa.midi_to_note(min(ps))}-{librosa.midi_to_note(max(ps))}", flush=True)
    k = list(R); print("note-onset F1 between sources (50 ms, same pitch):")
    for a in k: print(f"{a:>34} " + " ".join(f"{f1(R[a], R[b]):.2f}" for b in k))
