#!/usr/bin/env python3
"""Agent-friendly CLI wrapper around Meta's stem-fission for local music study."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

# Enable safe CPU fallback for any op not yet implemented on Apple Silicon MPS.
os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

AUDIO_EXTS = {".flac", ".wav", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".aiff"}
DEFAULT_WEIGHTS_DIR = Path(__file__).resolve().parent.parent / "weights"


def _find_bin(name: str) -> str:
    """Resolve binary from PATH or common Homebrew/uv locations."""
    found = shutil.which(name)
    if found:
        return found
    for prefix in ("/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".local/bin")):
        candidate = Path(prefix) / name
        if candidate.exists():
            return str(candidate)
    return name


def _resolve_audio_input(target: Path) -> tuple[Path, Path]:
    """Return (audio_file, track_dir). Accepts either an audio file or a data/<slug> dir."""
    if target.is_file():
        return target.resolve(), target.resolve().parent
    if target.is_dir():
        candidates = sorted(
            p for p in target.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTS
        )
        if not candidates:
            raise FileNotFoundError(f"No audio file found in directory: {target}")
        return candidates[0].resolve(), target.resolve()
    raise FileNotFoundError(f"Input path does not exist: {target}")


def _probe_audio(audio_path: Path) -> dict[str, Any]:
    ffprobe = _find_bin("ffprobe")
    cmd = [
        ffprobe,
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(audio_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        return {"file": audio_path.name}
    raw = json.loads(res.stdout)
    fmt = raw.get("format", {})
    tags = {k.lower(): v for k, v in fmt.get("tags", {}).items()}
    audio_stream = next((s for s in raw.get("streams", []) if s.get("codec_type") == "audio"), {})
    return {
        "file": audio_path.name,
        "duration_sec": round(float(fmt.get("duration", 0.0)), 2) if fmt.get("duration") else None,
        "sample_rate": int(audio_stream["sample_rate"]) if audio_stream.get("sample_rate") else None,
        "channels": audio_stream.get("channels"),
        "codec": audio_stream.get("codec_name"),
        "tags": {
            k: tags[k]
            for k in ("title", "artist", "album", "date", "year")
            if k in tags
        },
    }


def _convert_to_wav(src: Path, dst: Path) -> None:
    ffmpeg = _find_bin("ffmpeg")
    cmd = [ffmpeg, "-y", "-i", str(src), "-c:a", "pcm_s24le", str(dst)]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg conversion failed:\n{res.stderr}")


def _mix_stems(inputs: list[Path], output: Path) -> Path:
    """Sum stems cleanly without attenuating volume (normalize=0)."""
    ffmpeg = _find_bin("ffmpeg")
    cmd = [ffmpeg, "-y"]
    for p in inputs:
        cmd.extend(["-i", str(p)])
    cmd.extend([
        "-filter_complex",
        f"amix=inputs={len(inputs)}:duration=longest:dropout_transition=0:normalize=0",
        "-c:a",
        "pcm_f32le",
        str(output),
    ])
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg mixdown failed for {output.name}:\n{res.stderr}")
    return output


def _resolve_device(requested: str) -> str:
    if requested != "auto":
        return requested
    import torch

    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def _resolve_dtype(device: str, requested: str) -> tuple[Any, str]:
    import torch

    if requested == "auto":
        if device in ("cuda", "mps"):
            return torch.bfloat16, "bfloat16"
        return torch.float32, "float32"
    mapping = {
        "bfloat16": torch.bfloat16,
        "float16": torch.float16,
        "float32": torch.float32,
    }
    return mapping[requested], requested


def separate_track(
    input_path: Path,
    model: str = "v1-Small",
    quality: str | None = None,
    stems: list[str] | None = None,
    device: str = "auto",
    dtype: str = "auto",
    weights_dir: Path = DEFAULT_WEIGHTS_DIR,
    make_mixdowns: bool = True,
    force: bool = False,
) -> dict[str, Any]:
    audio_file, track_dir = _resolve_audio_input(input_path)
    stems_dir = track_dir / "stems"
    stems_dir.mkdir(parents=True, exist_ok=True)
    weights_dir.mkdir(parents=True, exist_ok=True)

    resolved_device = _resolve_device(device)
    torch_dtype, resolved_dtype = _resolve_dtype(resolved_device, dtype)

    expected_stems = stems or (
        ["vocals", "reverb"] if model == "dereverb-v1-Large" else ["vocals", "drums", "bass", "other"]
    )
    existing = {s: stems_dir / f"{s}.wav" for s in expected_stems}
    cache_hit = (not force) and all(p.exists() for p in existing.values())

    elapsed = 0.0
    if not cache_hit:
        from stem_fission import StemSeparator, load_audio, save_wav

        t0 = time.perf_counter()
        print(
            f"[music-stem] Loading {model} on {resolved_device} ({resolved_dtype})...",
            file=sys.stderr,
            flush=True,
        )
        separator = StemSeparator.from_pretrained(
            model,
            stems=stems,
            quality=quality,
            device=resolved_device,
            dtype=torch_dtype,
            weights_dir=weights_dir,
        )

        with tempfile.TemporaryDirectory(prefix="stem_fission_") as tmp:
            tmp_dir = Path(tmp)
            if audio_file.suffix.lower() == ".wav":
                wav_input = audio_file
            else:
                wav_input = tmp_dir / "input.wav"
                print(
                    f"[music-stem] Converting {audio_file.name} to WAV via ffmpeg...",
                    file=sys.stderr,
                    flush=True,
                )
                _convert_to_wav(audio_file, wav_input)

            waveform, sample_rate = load_audio(wav_input)
            print(
                f"[music-stem] Separating {audio_file.name} ({waveform.shape[-1] / sample_rate:.1f}s)...",
                file=sys.stderr,
                flush=True,
            )
            outputs = separator.separate(waveform, sample_rate)
            for name, tensor in outputs.items():
                save_wav(stems_dir / f"{name}.wav", tensor, sample_rate)

        elapsed = round(time.perf_counter() - t0, 2)
        print(f"[music-stem] Separation finished in {elapsed}s.", file=sys.stderr, flush=True)

    stem_paths = {
        s: str(stems_dir / f"{s}.wav")
        for s in expected_stems
        if (stems_dir / f"{s}.wav").exists()
    }

    mixdowns: dict[str, str] = {}
    if make_mixdowns and model != "dereverb-v1-Large":
        drums_p = stems_dir / "drums.wav"
        bass_p = stems_dir / "bass.wav"
        other_p = stems_dir / "other.wav"

        no_vocals = stems_dir / "no_vocals.wav"
        if drums_p.exists() and bass_p.exists() and other_p.exists():
            if force or not no_vocals.exists():
                _mix_stems([drums_p, bass_p, other_p], no_vocals)
            mixdowns["no_vocals"] = str(no_vocals)

        rhythm = stems_dir / "rhythm_section.wav"
        if drums_p.exists() and bass_p.exists():
            if force or not rhythm.exists():
                _mix_stems([drums_p, bass_p], rhythm)
            mixdowns["rhythm_section"] = str(rhythm)

    meta_path = track_dir / "meta.json"
    meta: dict[str, Any] = {}
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            meta = {}

    meta.update({
        "track_dir": str(track_dir),
        "audio": _probe_audio(audio_file),
        "separation": {
            "tool": "facebookresearch/stem-fission",
            "model": model,
            "device": resolved_device,
            "dtype": resolved_dtype,
            "quality": quality or ("medium" if model == "v1-Small" else "highest"),
            "cache_hit": cache_hit,
            "elapsed_sec": elapsed,
            "stems": stem_paths,
            "mixdowns": mixdowns,
        },
    })
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return meta


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Separate a local song into stems using Meta stem-fission (outputs JSON)."
    )
    parser.add_argument(
        "target",
        type=Path,
        help="Path to an audio file or a track directory under data/<track-slug>/",
    )
    parser.add_argument(
        "--model",
        default="v1-Small",
        choices=["v1-Small", "v1-Large", "dereverb-v1-Large"],
        help="Stem Fission model checkpoint (default: v1-Small)",
    )
    parser.add_argument(
        "--quality",
        default=None,
        choices=["medium", "high", "highest"],
        help="Quality preset (defaults to model's native default)",
    )
    parser.add_argument(
        "--device",
        default="auto",
        help="PyTorch device: auto (cuda -> mps -> cpu), mps, cuda, or cpu",
    )
    parser.add_argument(
        "--dtype",
        default="auto",
        choices=["auto", "bfloat16", "float16", "float32"],
        help="Model precision (default: bfloat16 on cuda/mps, float32 on cpu)",
    )
    parser.add_argument(
        "--stems",
        nargs="+",
        choices=["vocals", "drums", "bass", "other", "reverb"],
        default=None,
        help="Optional subset of stems to extract",
    )
    parser.add_argument(
        "--weights-dir",
        type=Path,
        default=DEFAULT_WEIGHTS_DIR,
        help="Local directory to cache model weights (gitignored)",
    )
    parser.add_argument(
        "--no-mixdowns",
        action="store_true",
        help="Skip generating no_vocals.wav and rhythm_section.wav practice tracks",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-run separation even if stems already exist",
    )

    args = parser.parse_args()
    result = separate_track(
        input_path=args.target,
        model=args.model,
        quality=args.quality,
        stems=args.stems,
        device=args.device,
        dtype=args.dtype,
        weights_dir=args.weights_dir,
        make_mixdowns=not args.no_mixdowns,
        force=args.force,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
