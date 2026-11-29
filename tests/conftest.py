"""Shared fixtures: module import, demo tool scoping, endpoint guard.

pytest is the test runner (the old hand-rolled battery survives only as a
compatibility alias). Live tests talk to a real OpenAI-compatible endpoint
and carry the `live` marker; they skip automatically when nothing answers
at TERMCMD_GATE.
"""
import importlib.util
import os
import socket
from importlib.machinery import SourceFileLoader
from urllib.parse import urlparse

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEMO_BIN = os.path.join(ROOT, "demo", "bin")

# hermetic: never read the developer's real ~/.config/say-my-name/config
# during tests (individual tests override TERMCMD_CONFIG explicitly)
os.environ.setdefault("TERMCMD_CONFIG", os.devnull)


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "live: talks to a local OpenAI-compatible endpoint; skipped when down")


@pytest.fixture(scope="session")
def termcmd():
    """termcmd as an importable module (it has no .py extension)."""
    loader = SourceFileLoader("termcmd", os.path.join(ROOT, "termcmd"))
    spec = importlib.util.spec_from_loader("termcmd", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class Fixture:
    """Battery workspace: known contents, the demo tools as the tool index,
    and a listening socket so the port question has a real answer."""

    def __init__(self, d, port, sock, card):
        self.dir = d
        self.port = port
        self.card = card
        self._sock = sock  # keeps the listener alive for the session


@pytest.fixture(scope="session")
def fixture_dir(termcmd, tmp_path_factory):
    d = tmp_path_factory.mktemp("battery")
    for f in ("a.txt", "b.txt", "c.log", ".hidden"):
        (d / f).write_text("x\n")
    (d / "sub").mkdir()
    (d / "sub" / "deep.md").write_text("y\n")
    (d / "big.bin").write_bytes(b"\0" * (2 * 1024 * 1024))
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    port = sock.getsockname()[1]
    # hermeticity: the battery card must never read the developer's real
    # history or rc (it did — a session full of ss -tn lines steered the
    # port answer away from the pattern line). Pin both to fixture files.
    (d / "history").write_text("ls -l\ncat README.md\ngit status\n")
    os.environ["HISTFILE"] = str(d / "history")
    os.environ["TERMCMD_ZSHRC"] = "/dev/null"
    # scope the tool index to the demo tools; never read the real ~/.local/bin
    os.environ["TERMCMD_BIN_DIRS"] = DEMO_BIN
    os.environ["PATH"] = DEMO_BIN + os.pathsep + os.environ.get("PATH", "")
    card = termcmd.build_card(str(d))
    return Fixture(str(d), port, sock, card)


@pytest.fixture(scope="session")
def gate(termcmd):
    """Skip live tests unless a local endpoint answers at TERMCMD_GATE."""
    url = os.environ.get("TERMCMD_GATE", termcmd.DEFAULT_GATE)
    u = urlparse(url)
    host = u.hostname or "127.0.0.1"
    port = u.port or (443 if u.scheme == "https" else 80)
    try:
        with socket.create_connection((host, port), timeout=2):
            return url
    except OSError:
        pytest.skip(f"no endpoint at {url} (run pytest -m 'not live' to skip)")
