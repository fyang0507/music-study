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
