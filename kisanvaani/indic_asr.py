"""AI4Bharat IndicConformer (600M, multilingual) speech recognition for Hindi, Marathi, Telugu and Tamil.

Trained on Indian-language speech, so it copes with local accents and words (it replaced Whisper
`small`, which did much worse on our test clips). It has no English and no language detection:
speech.py passes the language the farmer chose.

The model is published as ONNX parts plus a TorchScript audio preprocessor, with a small loader
(`model_onnx.py`). The loader is not executed (no `trust_remote_code`); the same steps are written
here: preprocessor -> encoder -> CTC or RNN-T decoding with the language's vocabulary. Files are
read from the local Hugging Face cache only (the model is gated: it was downloaded once with the
developer's own login), and only the parts for our four languages are loaded, once, and shared.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

import numpy as np

from kisanvaani.config import get_settings

LANGUAGES = ("hi", "mr", "te", "ta")
BLANK_ID = 256          # config.json
SOS = 256               # config.json (RNN-T start symbol)
MAX_SYMBOLS = 10        # config.json RNNT_MAX_SYMBOLS
PRED_LAYERS, PRED_HIDDEN = 2, 640


class IndicASR:
    def __init__(self, folder: Path, languages=LANGUAGES):
        import onnxruntime as ort
        import torch
        assets = folder / "assets"
        opts = ort.SessionOptions()
        opts.log_severity_level = 3
        opts.enable_cpu_mem_arena = False  # no pre-allocated pool: this model is ~2.5 GB already
        opts.enable_mem_pattern = False

        def session(name):
            return ort.InferenceSession(str(assets / f"{name}.onnx"), opts, providers=["CPUExecutionProvider"])

        self.torch = torch
        self.preprocessor = torch.jit.load(str(assets / "preprocessor.ts"), map_location="cpu")
        self.encoder = session("encoder")
        self.ctc = session("ctc_decoder")
        self.rnnt = session("rnnt_decoder")
        self.joint_enc = session("joint_enc")
        self.joint_pred = session("joint_pred")
        self.joint_pre = session("joint_pre_net")
        self.joint_post = {lang: session(f"joint_post_net_{lang}") for lang in languages}
        self.vocab = json.loads((assets / "vocab.json").read_text(encoding="utf-8"))
        self.masks = json.loads((assets / "language_masks.json").read_text(encoding="utf-8"))

    def _encode(self, audio: np.ndarray):
        wav = self.torch.from_numpy(audio.astype(np.float32)).unsqueeze(0)
        with self.torch.inference_mode():
            signal, length = self.preprocessor(input_signal=wav, length=self.torch.tensor([wav.shape[-1]]))
        return self.encoder.run(["outputs", "encoded_lengths"],
                                {"audio_signal": signal.numpy(), "length": length.numpy()})[0]

    def _ctc(self, enc: np.ndarray, lang: str) -> tuple[str, float]:
        logits = self.ctc.run(["logprobs"], {"encoder_output": enc})[0][0][:, self.masks[lang]]
        logp = logits - np.logaddexp.reduce(logits, axis=-1, keepdims=True)
        best = logp.argmax(-1)
        tokens = [int(t) for i, t in enumerate(best) if t != BLANK_ID and (i == 0 or t != best[i - 1])]
        text = "".join(self.vocab[lang][t] for t in tokens).replace("▁", " ").strip()
        speech = best != BLANK_ID
        confidence = float(np.exp(logp.max(-1)[speech]).mean()) if speech.any() else 0.0
        return text, confidence

    def _rnnt(self, enc: np.ndarray, lang: str) -> str:
        f_all = self.joint_enc.run(["output"], {"input": enc.transpose(0, 2, 1)})[0]
        hyp = [SOS]
        state = (np.zeros((PRED_LAYERS, 1, PRED_HIDDEN), np.float32), np.zeros((PRED_LAYERS, 1, PRED_HIDDEN), np.float32))
        for t in range(f_all.shape[1]):
            f = f_all[:, t:t + 1, :]
            for _ in range(MAX_SYMBOLS):
                g, _, s0, s1 = self.rnnt.run(["outputs", "prednet_lengths", "states", "162"],
                                             {"targets": np.array([[hyp[-1]]], np.int32),
                                              "target_length": np.array([1], np.int32),
                                              "states.1": state[0], "onnx::Slice_3": state[1]})
                g = self.joint_pred.run(["output"], {"input": g.transpose(0, 2, 1)})[0]
                out = self.joint_pre.run(["output"], {"input": (f + g).astype(np.float32)})[0]
                token = int(self.joint_post[lang].run(["output"], {"input": out})[0].argmax(-1).item())
                if token == BLANK_ID:
                    break
                hyp.append(token)
                state = (s0, s1)
        return "".join(self.vocab[lang][t] for t in hyp[1:]).replace("▁", " ").strip()

    def transcribe(self, audio: np.ndarray, lang: str, decoding: str = "ctc") -> tuple[str, float | None]:
        """16 kHz mono float audio -> (text, confidence). Confidence (mean token probability) is
        available for CTC decoding only."""
        if lang not in self.joint_post:
            raise ValueError(f"IndicConformer is not loaded for {lang!r}")
        enc = self._encode(audio)
        if decoding == "rnnt":
            return self._rnnt(enc, lang), None
        return self._ctc(enc, lang)


_model: IndicASR | None = None
_lock = threading.Lock()


def _load() -> IndicASR:
    from huggingface_hub import snapshot_download
    folder = Path(snapshot_download(get_settings().stt_indic_model, local_files_only=True))
    return IndicASR(folder)


def get_model() -> IndicASR:
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                _model = _load()
    return _model


def loaded() -> bool:
    """Is the model in memory already? (For the speech service's /health; never loads it.)"""
    return _model is not None


def reset() -> None:
    global _model
    _model = None
