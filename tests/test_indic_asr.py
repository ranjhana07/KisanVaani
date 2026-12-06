"""IndicConformer loader (kisanvaani/indic_asr.py): CTC decoding and loading.
No model is loaded or downloaded here."""
from types import SimpleNamespace

import numpy as np

from kisanvaani import indic_asr


def test_ctc_decoding_collapses_repeats_and_blanks():
    """Greedy CTC over the language's vocabulary slice, as in the model's own loader."""
    m = indic_asr.IndicASR.__new__(indic_asr.IndicASR)
    vocab_size = 257  # 256 tokens + blank (index 256) after the language mask
    path = [0, 0, 256, 1, 1, 256, 256, 2]  # "▁நா", "ளை", "▁மழை" with repeats and blanks
    logits = np.full((1, len(path), vocab_size), -10.0, np.float32)
    for t, tok in enumerate(path):
        logits[0, t, tok] = 5.0
    m.ctc = SimpleNamespace(run=lambda names, feeds: [logits])
    m.masks = {"ta": list(range(vocab_size))}
    m.vocab = {"ta": ["▁நா", "ளை", "▁மழை"] + ["x"] * 254}
    text, confidence = m._ctc(np.zeros((1, 1, 1), np.float32), "ta")
    assert text == "நாளை மழை" and confidence > 0.99


def test_all_blank_output_is_empty_with_zero_confidence():
    m = indic_asr.IndicASR.__new__(indic_asr.IndicASR)
    logits = np.full((1, 5, 257), -10.0, np.float32)
    logits[0, :, 256] = 5.0
    m.ctc = SimpleNamespace(run=lambda names, feeds: [logits])
    m.masks = {"hi": list(range(257))}
    m.vocab = {"hi": ["x"] * 256}
    assert m._ctc(np.zeros((1, 1, 1), np.float32), "hi") == ("", 0.0)


def test_language_not_loaded_is_refused():
    m = indic_asr.IndicASR.__new__(indic_asr.IndicASR)
    m.joint_post = {"hi": None}
    try:
        m.transcribe(np.zeros(16000, np.float32), "en")
    except ValueError as e:
        assert "en" in str(e)
    else:
        raise AssertionError("expected ValueError")


def test_model_loads_once_from_the_local_cache_only(monkeypatch):
    import huggingface_hub
    seen, loads = {}, []
    monkeypatch.setattr(huggingface_hub, "snapshot_download", lambda repo, **kw: seen.update(repo=repo, **kw) or "x")
    monkeypatch.setattr(indic_asr, "IndicASR", lambda folder: loads.append(folder) or ("loaded", folder))
    indic_asr.reset()
    try:
        assert indic_asr.get_model()[0] == "loaded" and indic_asr.get_model() is indic_asr.get_model()
        assert seen == {"repo": "ai4bharat/indic-conformer-600m-multilingual", "local_files_only": True}
        assert len(loads) == 1
    finally:
        indic_asr.reset()
