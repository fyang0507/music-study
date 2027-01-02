"""Finds songs and stems on disk and describes them to the browser.

Two layouts are understood:
  data/_bench/<song>/<run>/<stem>.flac   the separation benchmark (several stacks per song, some on 40 s excerpts)
  data/<track-slug>/stems/<stem>.wav     output of `music-stem`
Separate guitarists go in data/_bench/<song>/sw_guitars/: guitar_1.flac, guitar_2.flac, ... plus an optional
guitar_rest.flac for sound that belongs to no single guitar, and an optional guitars.json with a short description
per row, e.g. {"guitar_1": "clean, mostly on the left"}, "about" for how the split was made,
and "labels" to rename rows, e.g. {"labels": {"guitar_rest": "Other guitars (blended)"}}.
"counts" says how many guitars a row holds, "1" when sure and "2+" for "at least 2", for the whole row or by section
in seconds: {"counts": {"guitar_1": "1", "guitar_rest": [[85, 106, "2+"], [121, 145.4, "3+"]]}}. Without that folder a song has one guitar row.
"blends" says who plays inside a row that holds several guitars, by section. Add "?" to a guitar that is only probably there:
{"blends": {"guitar_rest": [[260, 290, ["guitar_2", "guitar_3?"]]]}}. Their own rows then point to the blend in that stretch.
Nothing here writes to those folders. Derived data goes to data/_player/.
"""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
BENCH = DATA / "_bench"
CACHE = DATA / "_player"
PEAKS_PER_SEC = 100
SILENT_DB = -48    # same cut-off as experiments/stack_bench/make_listen.py
LEFTOVER_DB = -40  # stricter for bits of other instruments that were left in the remainder

# file stem -> (label, family). The family decides the colour and the Compare tab.
PARTS = {
    "vocals": ("Vocals", "vocals"),
    "drums": ("Drums", "drums"), "kick": ("Kick", "drums"), "snare": ("Snare", "drums"), "toms": ("Toms", "drums"),
    "hh": ("Hi-hat", "drums"), "ride": ("Ride", "drums"), "crash": ("Crash", "drums"),
    "bass": ("Bass", "bass"),
    "guitar": ("Guitar", "guitar"),
    "guitar_rest": ("Leftover guitar sound", "guitar"),
    "ac_guitar": ("Acoustic guitar", "guitar"), "acoustic_guitar": ("Acoustic guitar", "guitar"),
    "e_guitar": ("Electric guitar", "guitar"), "electric_guitar": ("Electric guitar", "guitar"),
    "lead_electric_guitar": ("Lead guitar", "guitar"), "rhythm_electric_guitar": ("Rhythm guitar", "guitar"),
    "piano": ("Piano", "keys"), "keys": ("Keys", "keys"),
    "strings": ("Strings", "strings"), "string_section": ("Strings", "strings"), "cello": ("Cello", "strings"),
    "wind": ("Brass and winds", "winds"), "brass_section": ("Brass and winds", "winds"), "trumpet": ("Trumpet", "winds"),
    "pitched_perc": ("Pitched percussion", "other"), "sitar": ("Sitar", "other"), "sfx": ("Effects", "other"),
    "other": ("Everything else", "other"),
}
ORDER = list(PARTS)

# run folder (without the excerpt suffix) -> (stack id or None when it is only for comparing, parent part, how it was made)
RUNS = {
    "bsrofo_sw": ("rec", None, "BS-RoFormer SW"),
    "sw_drumsep": ("rec", "drums", "SW drums, then drumsep"),
    "sw_guitars": ("rec", "guitar", "SW guitar, split by player"),
    "bsrofo_sw-other_deformer_s": ("rec", "other", "SW remainder, then DeFormer-S"),
    "bsrofo_sw-guitar_deformer_s": (None, None, "SW guitar, then DeFormer-S"),
    "htdemucs6s": ("htdemucs", None, "HTDemucs 6s"),
    "fission_small": ("fission", None, "stem-fission"),
    "deformer_s": ("deformer_s", None, "DeFormer-S on the mix"),
    "deformer_m": ("deformer_m", None, "DeFormer-M on the mix"),
    "sam-audio-small": (None, None, "SAM Audio on the mix"),
    "bsrofo_sw-other_sam-audio-small": (None, None, "SW remainder, then SAM Audio"),
    "bsrofo_sw-guitar_sam-audio-small": (None, None, "SW guitar, then SAM Audio"),
}
STACKS = {  # times are the benchmark's estimates for a 4-minute song on the M2 Pro
    "rec": ("Recommended", "BS-RoFormer SW plus a drum kit split, about 3 min per song. Strings and winds add 11 to 24 min."),
    "htdemucs": ("HTDemucs 6s", "6 parts, about 30 s per song"),
    "fission": ("stem-fission", "4 parts, 18 to 29 min per song"),
    "deformer_s": ("DeFormer-S", "up to 12 parts, about 25 min per song"),
    "deformer_m": ("DeFormer-M", "up to 12 parts, about 72 min per song"),
}

BENCH_SONGS = {
    "dashi": ("大石碎胸口", "万能青年旅店", [
        (65, 105, "Low strings with acoustic and electric guitar"),
        (185, 225, "Strings hand over to trumpet"),
        (380, 420, "Trumpet over distorted guitar")]),
    "nide": ("你的城市", "声音玩具", [(150, 190, "Two guitars and piano")]),
    "chuang": ("床", "草东没有派对", [(110, 150, "Full band")]),
    "dingxi": ("定西", "李志", [(20, 60, "Orchestral intro"), (270, 310, "Full band with orchestra")]),
}
USABLE = ["Good enough", "Partly", "Not usable"]
SPLIT = ("A dashed line means that guitar isn't separated there and may be playing inside another row. "
         "1+ means at least one guitar, so there may be more. 2+ needs proof: two positions playing different notes.")
# Listening checks. Each opens a loop (span, in seconds) with only its tracks on top and the rest of the band below.
# A check is hidden while one of its tracks doesn't exist. "play" names the tracks that are on at first, if not the whole group.
QUESTIONS = [
    {"id": "nide-guitar-2", "song": "nide", "title": "Guitar 2 from 4:25 to 4:51",
     "span": [265, 291], "tracks": ["nide/sw_guitars/guitar_2"], "play": ["nide/sw_guitars/guitar_2"],
     "note": "Some of the distorted guitar is expected to leak in here. " + SPLIT, "asks": [
         {"id": "complete", "ask": "Does Guitar 2 sound like one complete guitar here?",
          "answers": ["Yes", "Yes, with some leak", "Notes are missing", "No", "Can't tell"]}]},
    {"id": "nide-same-guitar", "song": "nide", "title": "Guitar 1 before and after 1:25",
     "span": [70, 100], "tracks": ["nide/sw_guitars/guitar_1"], "play": ["nide/sw_guitars/guitar_1"], "asks": [
         {"id": "same", "ask": "Is Guitar 1 the same guitar before and after 1:25?",
          "answers": ["Same guitar", "Different guitars", "Can't tell"]}]},
    {"id": "nide-chord", "song": "nide", "title": "The distorted sound at 2:40",
     "span": [158, 172], "tracks": ["nide/sw_guitars/guitar_1"], "asks": [
         {"id": "who", "ask": "Who plays the distorted sound at 2:40?",
          "answers": ["A third guitar", "Guitar 1 and Guitar 2 together", "All three together", "Can't tell"]}]},
    {"id": "chuang-one-or-two", "song": "chuang", "title": "Two parts or one doubled",
     "span": [90, 135], "tracks": ["chuang/sw_guitars/guitar_1"],
     "note": SPLIT, "asks": [
         {"id": "parts", "ask": "Do the acoustic and electric guitars play two different parts, or the same part twice?",
          "answers": ["Two different parts", "The same part twice", "Can't tell"]}]},
    {"id": "guitars-type", "song": "dashi", "title": "Acoustic and electric guitar",
     "span": [65, 105], "tracks": ["dashi/bsrofo_sw-guitar_deformer_s/ac_guitar", "dashi/bsrofo_sw-guitar_deformer_s/e_guitar"],
     "asks": [{"id": "usable", "ask": "Can you follow the acoustic and the electric guitar separately?", "answers": USABLE}]},
    {"id": "orchestra", "song": "dingxi", "title": "Strings and winds",
     "span": [20, 60], "tracks": ["dingxi/bsrofo_sw-other_deformer_s/strings", "dingxi/bsrofo_sw-other_deformer_s/wind"],
     "asks": [{"id": "usable", "ask": "Is the orchestra separated well enough to study how it is arranged?", "answers": USABLE}]},
]


def questions(stems):
    """The checks whose tracks exist. A check on sw_guitars covers whatever guitar tracks that song has now."""
    out = []
    for q in QUESTIONS:
        folder = q["tracks"][0].rpartition("/")[0]
        if folder.endswith("/sw_guitars"):
            number = lambda i: int(n) if (n := i.rpartition("_")[2]).isdigit() else 999  # guitar_rest goes last
            tracks = sorted((i for i in stems if i.startswith(f"{folder}/guitar_")), key=number)
            if len(tracks) > 1 and all(t in stems for t in q["tracks"]):
                out.append({**q, "tracks": tracks})
        elif all(t in stems for t in q["tracks"]):
            out.append(q)
    return out


@dataclass
class Stem:
    """One lane. Usually a single file; excerpt-only runs have one file per excerpt, placed on the song's timeline."""
    id: str
    files: list[tuple[Path, int]]  # (file, first frame within the song)
    gain: float
    info: dict  # what the browser gets


@dataclass
class Song:
    id: str
    meta: dict
    mix: Stem | None
    stems: list[Stem]


def _readable(path):
    """False for a file that is missing or still being written, so one unfinished stem doesn't hide every song."""
    try:
        with sf.SoundFile(path) as f:  # the last sample is only there once the whole file is
            return f.frames > 0 and f.seek(f.frames - 1) >= 0 and len(f.read(1)) == 1
    except sf.LibsndfileError:
        return False


def _stem(sid, files, gain, frames=None, **extra):
    """files: [(path, start second)]. frames: length of the song, when the files cover only parts of it."""
    infos = [sf.info(p) for p, _ in files]
    sr, part = infos[0].samplerate, files[0][0].stem
    placed = [(p, round(t * sr)) for p, t in files]
    label, family = PARTS.get(part) or (part.replace("_", " ").capitalize(), "guitar" if part.startswith("guitar_") else "other")
    # Float files can exceed full scale. pcm() sends them at half level, and the browser doubles them back.
    sent = gain * 2 if infos[0].subtype in ("FLOAT", "DOUBLE") else gain
    info = {"id": sid, "part": part, "label": label, "family": family, "gain": sent, "detail": "", "sr": sr,
            "frames": frames or infos[0].frames, "stack": None, "parent": None, "how": "",
            "ranges": [[start / sr, (start + i.frames) / sr] for (_, start), i in zip(placed, infos)], **extra}
    return Stem(sid, placed, gain, info)


def _order(s):
    part = s.info["part"]
    if re.fullmatch(r"guitar_\d+", part):
        return ORDER.index("guitar"), int(part[7:])
    return ORDER.index(part) if part in ORDER else len(ORDER), 0


def _counts(value, length):
    """[[start, end, "2+"], ...] from a guitars.json count, leaving out anything malformed."""
    if isinstance(value, (str, int)):
        value = [[0, length, value]]
    out = []
    for row in value if isinstance(value, list) else []:
        try:
            a, b, n = float(row[0]), float(row[1]), str(row[2]).strip()
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        if a < b and re.fullmatch(r"[1-9]\d?\+?", n):
            out.append([a, b, n])
    return sorted(out)


def _blends(value):
    """[[start, end, ["guitar_2", "guitar_3?"]], ...] from guitars.json, leaving out anything malformed."""
    out = []
    for row in value if isinstance(value, list) else []:
        try:
            a, b, who = float(row[0]), float(row[1]), row[2]
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        who = [w for w in who if isinstance(w, str) and re.fullmatch(r"guitar_\w+\??", w)] if isinstance(who, list) else []
        if a < b and who:
            out.append([a, b, who])
    return sorted(out)


def _bench_song(key):
    title, artist, moments = BENCH_SONGS[key]
    d = BENCH / key
    if not (d / "mix.flac").exists():
        return None
    mix = _stem(f"{key}/mix", [(d / "mix.flac", 0)], 1.0, label="Original")
    runs, found = {p.name for p in d.iterdir() if p.is_dir()}, {}
    for name in sorted(runs):
        m = re.fullmatch(r"(.+?)(?:_(\d+)-(\d+))?", name)
        run, start = m[1], int(m[2] or 0)
        if run not in RUNS:
            continue
        if m[2] and (start, int(m[3])) not in {(a, b) for a, b, _ in moments}:
            continue
        for f in (d / name).glob("*.flac"):
            # Skip excerpts of a part that also exists for the whole song.
            if not _readable(f) or (m[2] and _readable(d / run / f.name)):
                continue
            found.setdefault((run, f.stem), []).append((f, start))
    notes = d / "sw_guitars" / "guitars.json"
    try:
        notes = json.loads(notes.read_text())
    except (OSError, ValueError):  # missing, or being written right now
        notes = {}
    if not isinstance(notes, dict):
        notes = {}
    labels = notes["labels"] if isinstance(notes.get("labels"), dict) else {}
    counts = notes["counts"] if isinstance(notes.get("counts"), dict) else {}
    blends = notes["blends"] if isinstance(notes.get("blends"), dict) else {}
    stems = []
    for (run, part), files in found.items():
        stack, parent, how = RUNS[run]
        extra = {"stack": stack, "parent": parent, "how": how}
        if run == "sw_guitars":
            extra["detail"] = str(notes.get(part, ""))
            named = str(labels.get(part, ""))
            extra["counts"] = _counts(counts.get(part), mix.info["frames"] / mix.info["sr"])
            extra["blends"] = _blends(blends.get(part))
        elif (run, part) == ("bsrofo_sw", "guitar") and not any(r == "sw_guitars" for r, _ in found):
            extra["counts"] = _counts("1+", mix.info["frames"] / mix.info["sr"])  # nobody has looked for more yet
        label, family = PARTS.get(part, (part, "other"))
        if run == "sw_guitars" and named:
            extra["label"] = named
        if parent == "other" and family in ("vocals", "drums", "bass", "guitar"):
            extra["label"] = f"{label}, leftover"
        # bench stems are stored 6 dB down, hence the gain of 2
        stems.append(_stem(f"{key}/{run}/{part}", sorted(files, key=lambda x: x[1]), 2.0, mix.info["frames"], **extra))
    meta = {"title": title, "artist": artist, "sections": [],
            "guitar_split": str(notes.get("about", "early split, mostly by stereo position")),
            "moments": [{"start": a, "end": b, "label": t} for a, b, t in moments]}
    return Song(key, meta, mix, sorted(stems, key=_order))


def _sections(md):
    """Section anchors from the first table of analysis.md whose rows look like | Name | `00:04–00:35` |."""
    out = []
    if md.exists():
        for line in md.read_text().splitlines():
            m = re.match(r"\|\s*\**([^|*]+?)\**\s*\|\s*`?(\d+):(\d\d)\s*[–-]\s*(\d+):(\d\d)", line)
            if m:
                out.append({"label": m[1], "start": int(m[2]) * 60 + int(m[3]), "end": int(m[4]) * 60 + int(m[5])})
            elif out:
                break
    return out


def _track_song(d):
    meta = json.loads((d / "meta.json").read_text()) if (d / "meta.json").exists() else {}
    audio, sep, tags = meta.get("audio", {}), meta.get("separation", {}), meta.get("audio", {}).get("tags", {})
    how = " ".join(filter(None, [Path(sep.get("tool", "stem-fission")).name, sep.get("model")]))
    stems = [_stem(f"{d.name}/stems/{f.stem}", [(f, 0)], 1.0, stack="fission", how=how)
             for f in sorted((d / "stems").iterdir())
             if f.suffix in (".wav", ".flac") and _readable(f) and f.stem not in ("no_vocals", "rhythm_section")]
    if not stems:
        return None
    mix, src = None, d / audio.get("file", "-")
    if src.exists():
        try:
            mix = _stem(f"{d.name}/mix", [(src, 0)], 1.0, label="Original")
        except sf.LibsndfileError:
            pass  # a format libsndfile can't read: the song still plays, without the original
        if mix and mix.info["sr"] != stems[0].info["sr"]:
            mix = None
    return Song(d.name, {"title": tags.get("title", d.name), "artist": tags.get("artist", ""), "moments": [],
                         "sections": _sections(d / "analysis.md")}, mix, sorted(stems, key=_order))


def scan():
    songs = [_bench_song(k) for k in BENCH_SONGS] if BENCH.exists() else []
    songs += [_track_song(d) for d in sorted(DATA.iterdir()) if not d.name.startswith("_") and (d / "stems").is_dir()]
    return {s.id: s for s in songs if s}


def _file_peaks(path, gain):
    """((peak, rms) bytes, energy, sample count) of one file, 100 pairs per second, cached on disk.
    Bytes are on a power scale so quiet playing stays visible."""
    st = path.stat()
    key = f"{path.relative_to(DATA)}".replace("/", "__")
    out = CACHE / "peaks" / f"{key}.{int(st.st_mtime)}-{st.st_size}.npz"
    if out.exists():
        z = np.load(out)
        return z["p"], float(z["energy"]), int(z["n"])
    hop = round(sf.info(path).samplerate / PEAKS_PER_SEC)
    rows, energy, n = [], 0.0, 0
    for x in sf.blocks(path, blocksize=hop * 3000, dtype="float32", always_2d=True):
        x = x * gain
        energy += float((x.astype("f8") ** 2).sum())
        n += x.size
        x = np.pad(x, ((0, -len(x) % hop), (0, 0))).reshape(-1, hop, x.shape[1])
        rows.append(np.stack([np.abs(x).max((1, 2)), np.sqrt((x ** 2).mean((1, 2)))], 1))
    p = (np.clip(np.concatenate(rows), 0, 1) ** 0.6 * 255).round().astype("u1")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f"{id(p)}.tmp.npz")
    np.savez(tmp, p=p, energy=energy, n=n)
    tmp.replace(out)
    return p, energy, n


def peaks(stem):
    """Waveform on the song's timeline, and the average level in dB where the stem has audio."""
    rate = PEAKS_PER_SEC / stem.info["sr"]
    line = np.zeros((int(stem.info["frames"] * rate) + 1, 2), "u1")
    energy = n = 0
    for path, start in stem.files:
        p, e, k = _file_peaks(path, stem.gain)
        at = round(start * rate)
        p = p[:len(line) - at]
        line[at:at + len(p)] = p
        energy, n = energy + e, n + k
    return line, float(10 * np.log10(energy / max(n, 1) + 1e-12))


def describe(song):
    """Full description of a song. The first call reads every stem to draw waveforms, so it takes a few seconds."""
    def level(stem):
        try:
            return peaks(stem)[1]
        except (OSError, sf.LibsndfileError):  # replaced or still being written: leave it out until the next reload
            return None

    with ThreadPoolExecutor(6) as pool:
        levels = list(pool.map(level, song.stems))
    stems = [s.info | {"db": round(db, 1), "silent": db < (LEFTOVER_DB if "leftover" in s.info["label"] else SILENT_DB)} for s, db in zip(song.stems, levels) if db is not None]
    used = {s["stack"] for s in stems}
    first = (song.mix or song.stems[0]).info
    return {"id": song.id, **song.meta, "sr": first["sr"], "frames": first["frames"], "mix": song.mix and song.mix.info,
            "stems": stems, "stacks": [{"id": k, "label": a, "note": b} for k, (a, b) in STACKS.items() if k in used]}


def pcm(stem, start, frames):
    """Interleaved 16-bit stereo. Gain is applied in the browser, so restoring the level can't clip here."""
    start = max(start, 0)
    frames = max(0, min(frames, stem.info["sr"] * 10, stem.info["frames"] - start))
    scale = stem.gain / stem.info["gain"] * 32767
    out = np.zeros((frames, 2), "int16")
    for path, at in stem.files:
        with sf.SoundFile(path) as f:
            lo, hi = max(start, at), min(start + frames, at + f.frames)
            if lo < hi:
                f.seek(lo - at)
                if f.subtype in ("FLOAT", "DOUBLE"):  # libsndfile does not scale these to 16 bit by itself
                    x = np.clip(f.read(hi - lo, dtype="float32", always_2d=True)[:, :2] * scale, -32768, 32767)
                else:
                    x = f.read(hi - lo, dtype="int16", always_2d=True)[:, :2]
                out[lo - start:lo - start + len(x)] = x  # mono is copied to both sides
    return out.tobytes()
