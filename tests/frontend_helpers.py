"""Shared helpers for the Streamlit frontend tests (AppTest, fake backend)."""
import sys
from pathlib import Path

from streamlit.testing.v1 import AppTest

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
APP = str(FRONTEND / "app.py")
sys.path.insert(0, str(FRONTEND))
from kv_ui.i18n import T  # noqa: E402  (the app's own interface text, so tests follow translations)

GUEST = {"role": "guest"}


def app(user: dict | None = None, screen: str = "assistant", lang: str | None = None) -> AppTest:
    """The app as `user` (a guest by default) on `screen`, not yet run."""
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["user"] = user or GUEST
    at.session_state["screen"] = screen
    if lang:
        at.session_state["lang"] = lang
    return at


def button(at, label: str):
    return next(b for b in at.button if b.label == label)


def ask_button(at, lang: str = "en"):
    return button(at, T[lang]["ask"])


def answers(at) -> list[str]:
    """The text of every answer shown (inside answer cards)."""
    return [m.value for m in at.markdown if not m.value.startswith("<") and not m.value.startswith("**")]


def source_labels(at) -> list[str]:
    return [e.label for e in at.expander if e.label.startswith(("📄", "📊", "🌦️", "📡", "🔗"))]


def chat(at, text: str):
    """Type in the Assistant's single chat box and send."""
    return at.chat_input(key="chat").set_value(text).run()


def record(at, data: bytes = b"RIFF-fake-recording", name: str = "q.wav"):
    """A recording sent from the chat box (attached as a file; the mic arrives the same way)."""
    return at.chat_input(key="chat").upload(name, data).run()
