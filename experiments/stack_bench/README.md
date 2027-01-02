# stack_bench

Scripts behind the separation-stack comparison (issue 4). Audio, stems and weights stay in the git-ignored
`data/_bench/` and `weights/`; nothing here contains audio.

Recommended stack:

1. `run_separator.py bsrofo_sw BS-Roformer-SW.ckpt <song>`: 6 stems, about 0.5x real time on an M2 Pro 16 GB.
2. `run_separator.py sw_drumsep MDX23C-DrumSep-aufr33-jarredou.ckpt <song> --input-stem bsrofo_sw/drums`: about 0.23x.
3. Guitars, CPU only, about 2 minutes a song (timed while another model was running):
   - `run_guitars.py <song> --write` finds the sections where two guitars are clearly apart, and the wide distorted ones.
   - `guitar_counts.py <song>` writes minimum counts (1+, 2+). One position never proves one guitar.
   - `follow_guitars.py <song> --write` learns each guitar's position and tone from its clear sections and continues it in
     the others. What can't be split stays in `guitar_rest`. `HEARD` holds what a listener said, `FIX` holds manual decisions.
   Names, counts and descriptions in `guitars.json` were edited by hand after the last step; rerunning `guitar_counts.py`
   replaces its counts. Two similar guitars in the same position can't be split.
4. On demand, `run_deformer.py s --input-stem bsrofo_sw/other <song>`: strings / wind. 2.8x to 6x, silent windows are skipped.

| Script | Does |
|---|---|
| `prepare.sh` | converts `data/` songs to 44.1 kHz FLAC |
| `deformer_lowmem.py` | makes DeFormer fit in 16 GB (chunked attention, slot-by-slot decode, fp16) |
| `run_fission.sh`, `run_sam.py` | the other candidates |
| `activity.py`, `tagger_judge.py`, `agreement.py` | proxy measurements: level and residual, AST tags, SI-SDR between stacks |
| `guitar_split.py` | guitar positions, the two-guitar test, the split itself, distorted sections |
| `follow_guitars.py` | position x tone model of each guitar, applied through the whole song |
| `transcribe.py` | Basic Pitch MIDI and note statistics |
| `make_listen.py` | builds `data/_bench/listen` for A/B listening |

Stems are stored 6 dB down to avoid clipping: multiply by 2 to get mix level.

The tools need conflicting packages, so each ran in its own Python 3.12 environment:
audio-separator 0.49.2 + DeFormer (torch 2.16), SAM Audio (torch 2.8), Basic Pitch 0.4, AST (torch 2.5.1, transformers 4.40.2).
stem-fission uses the repo's `.venv`.
