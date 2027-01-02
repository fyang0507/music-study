# Track player

A local page for listening to separated songs: one timeline per song, one lane per part.

```bash
uv run player/server.py
```

It opens http://localhost:8765. `uv` installs the two dependencies (numpy, soundfile) on first run. It only accepts
connections from this Mac, and there is no build step: edit a file in `static/` and reload the page.

**Arrangement** plays all parts of one separation stack. Tracks sit in instrument groups, taken
from each stem's `family` in `library.py`, so new stems join a group without changes to the page. `Mute` silences a row. `Solo` silences
its neighbours: on a group, the other groups; on a track, the other tracks in its group. So one guitar with the band is `Solo` on that
guitar. Click a track's name to hear only that track, and "Play everything" to bring all of it back.
**Compare versions** lines up different methods' versions of one instrument, recommended first; switching keeps your place.
**Needs your ears** opens a question on the tracks it is about. It starts with those groups soloed.

| Input | Does |
|---|---|
| Space | play / pause |
| ↑ ↓ | solo the next track, or play the next version, in the group you last used |
| ← → | back / forward 5 s |
| O | switch to the original recording |
| drag on the timeline | set a loop (L turns it on and off). Drag its edges, type its start and end, or pick a length to adjust it |
| pinch, Ctrl or Cmd + scroll, `+` `-` | zoom (Z switches between the loop and the whole song); scroll sideways to move |
| Esc | play everything |

## Where songs come from

- `data/_bench/<song>/<run>/` from `experiments/stack_bench`. Titles, moments and listening questions are in `library.py`.
- `data/<track-slug>/stems/` from `music-stem`. Section markers are read from the table in `analysis.md`.

Separated audio is never changed. Waveform caches and your answers (`verdicts.json`) go to `data/_player/`.

- Separate guitarists: `data/_bench/<song>/sw_guitars/guitar_1.flac`, `guitar_2.flac` and so on, described at the top of
  `library.py`. Reload the page to pick up new files. Songs without that folder show one guitar row.

## Test

```bash
uv run --no-project --with pytest --with numpy --with soundfile pytest player
```

## Files

| File | Role |
|---|---|
| `library.py` | finds songs and stems, computes waveforms, cuts audio slices |
| `server.py` | small standard-library web server around it |
| `static/app.js` | the page: lanes, mute/solo, drawing, input |
| `static/engine.js` | fetches one-second slices just ahead of playback, so a 7-minute song never sits in memory |
| `static/worklet.js` | the mixer. It reads all parts from a single position, so they can't drift; slow-down keeps pitch |
