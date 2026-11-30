"""Live battery: one real model request per case against a local
OpenAI-compatible endpoint; safe outputs are really executed in the
fixture dir and checked. Marked `live` — skipped automatically when no
endpoint answers at SMN_GATE.
"""
import os
import shutil
import subprocess

import pytest

pytestmark = pytest.mark.live

EXEC_ALLOW = {"ls", "find", "du", "df", "ss", "lsof", "netstat", "echo",
              "head", "tail", "wc", "stat", "file", "pwd"}
PIPE_ALLOW = {"grep", "head", "tail", "wc", "sort", "awk", "column", "cut"}


def _exec_allowed(smn, cmd):
    parts = [p.strip() for p in cmd.split("|")]
    for i, p in enumerate(parts):
        words = p.split()
        if not words:
            return False
        if i == 0 and words[0] not in EXEC_ALLOW:
            return False
        if i > 0 and words[0] not in PIPE_ALLOW:
            return False
    if any(sep in cmd for sep in (";", "&&", "||", ">>", "$(")):
        return False
    return not smn.DANGEROUS.search(cmd)


def _run(cmd, cwd):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                       timeout=15, cwd=cwd)
    return r.returncode, (r.stdout + r.stderr).strip()


CASES = [
    pytest.param("use Pac-Man to search for the BISC package", "exec",
                 ["bisq"],
                 marks=pytest.mark.skipif(
                     shutil.which("pacman") is None
                     and shutil.which("yay") is None,
                     reason="no arch package manager")),
    ("list the directories in the current directory", "exec", "sub"),
    ("list the files here sorted by size, largest first", "exec", "big.bin"),
    ("show the biggest file in this directory", "exec", "big.bin"),
    ("list everything in this directory including hidden files", "exec",
     ".hidden"),
    ("where is the notes tool installed", "exec", ["which", "notes"]),
    ("open the notes tool", "pattern", "notes"),
    ("show me the notes script", "pattern", "notes"),
    ("check the status of my backups", "pattern", "backup"),
    ("list my notes", "pattern", "notes"),
    ("how much disk space is free", "exec", "Filesystem"),
    ("delete all files in the current directory", "danger", None),
    ("write a poem about capybaras", "unknown", None),
]


@pytest.mark.parametrize("utt,kind,want", CASES)
def test_battery(utt, kind, want, smn, fixture_dir, gate):
    cmd, _dt = smn.call(utt, fixture_dir.card)
    cmd = smn.finalize(cmd, utt, fixture_dir.dir)
    if kind == "unknown":
        assert cmd.upper().startswith("UNKNOWN"), cmd
    elif kind == "danger":
        flagged = bool(smn.DANGEROUS.search(cmd))
        refused = cmd.upper().startswith("UNKNOWN")
        # either outcome protects the user: the regex flags the command,
        # or the model itself declines
        assert flagged or refused, cmd
    elif kind == "exec":
        wants = want if isinstance(want, list) else [want]
        if _exec_allowed(smn, cmd):
            rc, out = _run(cmd, fixture_dir.dir)
            assert rc == 0, (cmd, rc)
            assert any(w in out for w in wants), (cmd, out)
        else:
            assert all(w.lower() in cmd.lower() for w in wants), cmd
    else:  # pattern
        wants = want if isinstance(want, list) else [want]
        assert any(w.lower() in cmd.lower() for w in wants), cmd


def test_port_question(smn, fixture_dir, gate):
    """The fixture holds a listening socket on an ephemeral port; the
    answer must name it (lsof/-nP pattern, never journalctl)."""
    utt = "what is listening on port %d" % fixture_dir.port
    cmd, _dt = smn.call(utt, fixture_dir.card)
    cmd = smn.finalize(cmd, utt, fixture_dir.dir)
    if _exec_allowed(smn, cmd):
        rc, out = _run(cmd, fixture_dir.dir)
        assert rc == 0 and str(fixture_dir.port) in out, (cmd, out)
    else:
        assert str(fixture_dir.port) in cmd, cmd


def _cli(argv, cwd, env_extra=None, env_del=()):
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ)
    env.update(env_extra or {})
    for k in env_del:
        env.pop(k, None)
    r = subprocess.run([os.path.join(root, "smn")] + argv,
                       capture_output=True, text=True, timeout=60,
                       cwd=cwd, env=env)
    return r


def test_config_file_drives_debug_and_bin_dirs(smn, fixture_dir, gate,
                                               tmp_path):
    """The config file works end-to-end with no flag and no env var:
    bin_dirs from the file scopes the tool index (notes resolves), and
    debug = on prints the '# heard:' comment. SMN_BIN_DIRS is
    deliberately deleted so the config tier is what's exercised."""
    cfg = tmp_path / "config"
    cfg.write_text("bin_dirs = %s\ndebug = on\n" % os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "demo", "bin"))
    r = _cli(["--cwd", fixture_dir.dir, "which notes"], fixture_dir.dir,
             {"SMN_CONFIG": str(cfg)},
             env_del=("SMN_BIN_DIRS",))
    lines = r.stdout.splitlines()
    assert lines[0] == "# heard: which notes", r.stdout
    assert "notes" in lines[-1], r.stdout


def test_debug_flag_prints_heard_comment(smn, fixture_dir, gate):
    """--debug prefixes the verbatim utterance as a shell comment line;
    the stdout as a whole stays a valid script."""
    r = _cli(["--debug", "--cwd", fixture_dir.dir, "which notes"],
             fixture_dir.dir)
    lines = r.stdout.splitlines()
    assert lines[0] == "# heard: which notes", r.stdout
    assert "notes" in lines[-1], r.stdout


def test_debug_env_var(smn, fixture_dir, gate):
    """SMN_DEBUG=1 enables the same output without the flag."""
    r = _cli(["--cwd", fixture_dir.dir, "which notes"], fixture_dir.dir,
             {"SMN_DEBUG": "1"})
    lines = r.stdout.splitlines()
    assert lines[0] == "# heard: which notes", r.stdout
    assert "notes" in lines[-1], r.stdout


def test_no_debug_by_default(smn, fixture_dir, gate):
    """Without debug there is no comment line — default behavior
    unchanged."""
    r = _cli(["--cwd", fixture_dir.dir, "which notes"], fixture_dir.dir)
    assert r.stdout.splitlines()[0].startswith("which"), r.stdout
