import numpy as np
import pytest
import soundfile as sf

import library


@pytest.mark.parametrize("subtype,peak", [("PCM_16", 0.9), ("PCM_24", 0.9), ("FLOAT", 0.9), ("FLOAT", 1.4)])
def test_browser_gets_the_level_in_the_file(tmp_path, subtype, peak):
    x = peak * np.sin(np.arange(4000) / 20)[:, None] * [1, 0.5]
    path = tmp_path / "vocals.wav"
    sf.write(path, x, 8000, subtype=subtype)
    stem = library._stem("t", [(path, 0)], 1.0)
    got = np.frombuffer(library.pcm(stem, 1000, 2000), "int16").reshape(-1, 2) / 32768 * stem.info["gain"]
    assert np.abs(got - x[1000:3000]).max() < 1e-3


def test_excerpts_sit_at_their_place_in_the_song(tmp_path):
    path = tmp_path / "strings.wav"
    sf.write(path, np.full((8000, 2), 0.5), 8000, subtype="PCM_16")
    stem = library._stem("t", [(path, 2)], 1.0, frames=40000)
    got = np.frombuffer(library.pcm(stem, 15000, 10000), "int16").reshape(-1, 2)
    assert (got[:1000] == 0).all() and (got[1000:9000] == 16384).all() and (got[9000:] == 0).all()


def test_half_written_guitars_do_not_break_the_song(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "BENCH", tmp_path)
    song = tmp_path / "dashi"
    (song / "sw_guitars").mkdir(parents=True)
    tone = np.full((8000, 2), 0.1)
    sf.write(song / "mix.flac", tone, 8000)
    for n in (1, 2, 10):
        sf.write(song / "sw_guitars" / f"guitar_{n}.flac", tone, 8000)
    (song / "sw_guitars" / "guitar_3.flac").write_bytes(b"fLaC")
    (song / "sw_guitars" / "guitars.json").write_text('{"guitar_1": ')
    assert [s.info["label"] for s in library._bench_song("dashi").stems] == ["Guitar 1", "Guitar 2", "Guitar 10"]


def test_truncated_audio_is_left_out(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "BENCH", tmp_path)
    monkeypatch.setattr(library, "DATA", tmp_path)
    monkeypatch.setattr(library, "CACHE", tmp_path / "_player")
    song = tmp_path / "dashi"
    (song / "sw_guitars").mkdir(parents=True)
    noise = np.random.default_rng(0).uniform(-0.5, 0.5, (80000, 2))
    for name in ("mix", "sw_guitars/guitar_1", "sw_guitars/guitar_2"):
        sf.write(song / f"{name}.flac", noise, 8000)
    cut = song / "sw_guitars" / "guitar_2.flac"
    cut.write_bytes(cut.read_bytes()[:100_000])
    assert [s["label"] for s in library.describe(library._bench_song("dashi"))["stems"]] == ["Guitar 1"]


def test_a_third_guitar_joins_the_check():
    ids = [f"chuang/sw_guitars/guitar_{n}" for n in ("1", "10", "2", "3", "rest")]
    [q] = library.questions(ids)
    assert [t.rpartition("_")[2] for t in q["tracks"]] == ["1", "2", "3", "10", "rest"]


def test_blended_guitars_are_named_and_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "BENCH", tmp_path)
    song = tmp_path / "nide"
    (song / "sw_guitars").mkdir(parents=True)
    for name in ("mix", "sw_guitars/guitar_1", "sw_guitars/guitar_rest"):
        sf.write(song / f"{name}.flac", np.full((8000, 2), 0.1), 8000)
    (song / "sw_guitars" / "guitars.json").write_text('{"labels": {"guitar_rest": "Other guitars (blended)"}}')
    stems = library._bench_song("nide").stems
    assert [s.info["label"] for s in stems] == ["Guitar 1", "Other guitars (blended)"]
    q = library.questions([s.id for s in stems])[0]
    assert q["tracks"] == ["nide/sw_guitars/guitar_1", "nide/sw_guitars/guitar_rest"]


def test_guitar_counts():
    assert library._counts("2+", 10.0) == [[0.0, 10.0, "2+"]]
    assert library._counts([[5, 9, "3+"], [0, 5, 1], [9, 3, "1"], [1, 2, "many"], "x", None], 10.0) == [[0.0, 5.0, "1"], [5.0, 9.0, "3+"]]
    assert library._counts(None, 10.0) == [] and library._counts({"a": 1}, 10.0) == []


def test_excerpt_stands_in_until_the_whole_song_is_written(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "BENCH", tmp_path)
    song, run = tmp_path / "dashi", "bsrofo_sw-guitar_deformer_s"
    for d in (run, f"{run}_65-105"):
        (song / d).mkdir(parents=True)
    noise = np.random.default_rng(0).uniform(-0.5, 0.5, (80000, 2))
    sf.write(song / "mix.flac", noise, 8000)
    sf.write(song / f"{run}_65-105" / "ac_guitar.flac", noise, 8000)
    whole = song / run / "ac_guitar.flac"
    sf.write(whole, noise, 8000)
    data = whole.read_bytes()
    whole.write_bytes(data[:100_000])
    assert library._bench_song("dashi").stems[0].info["ranges"][0][0] == 65
    whole.write_bytes(data)
    assert library._bench_song("dashi").stems[0].info["ranges"][0][0] == 0


def test_blends():
    good = [[260, 290, ["guitar_2", "guitar_3?"]]]
    assert library._blends(good) == [[260.0, 290.0, ["guitar_2", "guitar_3?"]]]
    assert library._blends([[5, 1, ["guitar_2"]], [1, 2, "guitar_2"], [1, 2, [3]], None, [1]]) == [] and library._blends(None) == []
