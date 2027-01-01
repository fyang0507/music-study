# music-study

An agentic workspace for deep song analysis, ear training, and AI-assisted music production.

All code, agent instructions, and tools live in this repository. All soundtrack-specific audio, separated stems, metadata, and personal notes stay local under `data/` (gitignored).

## Directory Structure

```text
music-study/
├── AGENT.md            # Persona, music-learning profile, 6-step workflow, and tool contract
├── pyproject.toml      # Python environment & CLI definition (managed with uv)
├── tools/
│   └── stem_tool.py    # Agent-first CLI wrapping Meta's stem-fission
├── weights/            # Local model weight cache (gitignored)
└── data/               # Local-only soundtrack folders (gitignored)
    └── <track-slug>/
        ├── <source audio>
        ├── stems/      # vocals.wav, drums.wav, bass.wav, other.wav, no_vocals.wav, rhythm_section.wav
        ├── meta.json   # Audio probe + separation manifest
        └── analysis.md # Song breakdown & ear-training notes
```

## Setup

Requires macOS/Linux with [`uv`](https://docs.astral.sh/uv/) and `ffmpeg` installed.

```bash
uv sync
```

## Usage

Drop a song into `data/<track-slug>/` and run:

```bash
# Fast 4-stem separation + practice mixdowns (v1-Small, default)
uv run music-stem data/<track-slug>

# Highest-quality separation (v1-Large)
uv run music-stem data/<track-slug> --model v1-Large --quality high

# Split isolated vocals into dry vocal + reverb tail
uv run music-stem data/<track-slug>/stems/vocals.wav --model dereverb-v1-Large
```

The command is idempotent (re-runs are skipped unless `--force` is passed) and emits structured JSON with all stem paths for downstream agent workflows.
