"""Independent check: which instruments does an AudioSet tagger (AST) hear in each separated stem?

usage: tagger_judge.py <song> <stack> [...]              whole song -> data/_bench/<song>/<stack>/_ast.json
       tagger_judge.py <song>:<start>-<end> <stack> [...]  one excerpt; a full-song stack is cut to it
10 s windows; windows more than 35 dB below the mix are skipped. A proxy, not a listener: read it as
"is the energy in this stem recognisable as the instrument on the label", and calibrate on drums/vocals/bass.
"""
import json, sys
from pathlib import Path
import librosa, numpy as np, torch
from transformers import ASTFeatureExtractor, ASTForAudioClassification
ROOT = Path(__file__).resolve().parents[2] / "data/_bench"
ID = "MIT/ast-finetuned-audioset-10-10-0.4593"
fe, model = ASTFeatureExtractor.from_pretrained(ID), ASTForAudioClassification.from_pretrained(ID).eval()
LAB = model.config.id2label
GROUP = {
    "vocals": ["Singing", "Male singing", "Female singing", "Speech", "Choir", "Chant", "Vocal music"],
    "drums": ["Drum kit", "Drum", "Snare drum", "Bass drum", "Cymbal", "Hi-hat", "Percussion", "Drum roll", "Rimshot"],
    "bass": ["Bass guitar", "Double bass"],
    "ac_gtr": ["Acoustic guitar", "Strum", "Steel guitar, slide guitar"],
    "el_gtr": ["Electric guitar", "Distortion", "Tapping (guitar technique)"],
    "gtr_any": ["Guitar", "Plucked string instrument"],
    "piano": ["Piano", "Electric piano", "Keyboard (musical)"],
    "synth": ["Synthesizer", "Organ", "Electronic organ", "Hammond organ", "Sampler"],
    "strings": ["Violin, fiddle", "Cello", "Bowed string instrument", "String section", "Pizzicato", "Orchestra"],
    "brass": ["Trumpet", "Brass instrument", "Trombone", "French horn"],
    "woodwind": ["Flute", "Clarinet", "Saxophone", "Wind instrument, woodwind instrument", "Harmonica", "Accordion"],
}
inv = {v: k for k, v in LAB.items()}
IDX = {g: [inv[n] for n in ns if n in inv] for g, ns in GROUP.items()}
SR = 16000
song, _, span = sys.argv[1].partition(":")
s0, s1 = map(float, span.split("-")) if span else (0.0, None)
def load(f, whole):
    off = 0 if (whole or not span) else s0
    x, _ = librosa.load(f, sr=SR, mono=True, offset=off, duration=(s1 - s0) if span else None)
    return x
mix = load(ROOT / song / "mix.flac", False)
for stack in sys.argv[2:]:
    d = ROOT / song / stack
    if span and (ROOT / song / f"{stack}_{span}").is_dir():
        d = ROOT / song / f"{stack}_{span}"
    out = {}; cut = d.name.endswith("_" + span) if span else False
    for f in sorted(d.glob("*.flac")):
        x = 2 * load(f, cut); n = 10 * SR; rows = []   # stems are stored 6 dB down
        for i in range(0, min(len(x), len(mix)) - n + SR, n):
            w, m = x[i:i + n], mix[i:i + n]
            rel = float(10 * np.log10((w ** 2).mean() / ((m ** 2).mean() + 1e-12) + 1e-12))
            if rel < -35: continue
            w = w / (np.abs(w).max() + 1e-9) * 0.5
            with torch.no_grad():
                p = torch.sigmoid(model(**fe(w, sampling_rate=SR, return_tensors="pt")).logits)[0].numpy()
            rows.append(dict(t=s0 + i // SR, rel=rel, **{g: float(p[ix].max()) for g, ix in IDX.items()}))
        out[f.stem] = rows
        if rows:
            w = np.array([10 ** (r["rel"] / 20) for r in rows]); s = {g: float((w * [r[g] for r in rows]).sum() / w.sum()) for g in GROUP}
            top = sorted(s.items(), key=lambda kv: -kv[1])[:4]; lev = 10 * np.log10(np.mean([10 ** (r["rel"] / 10) for r in rows]))
            print(f"{sys.argv[1]:>15} {stack[:26]:>26} {f.stem[:20]:>20} {lev:6.1f}dB n={len(rows):2d} " + "  ".join(f"{k} {v:.2f}" for k, v in top), flush=True)
    (d / (f"_ast_{span}.json" if span else "_ast.json")).write_text(json.dumps(out))
