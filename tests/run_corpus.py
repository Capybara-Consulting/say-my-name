#!/usr/bin/env python3
"""run_corpus.py — the invariant sweep over corpus.jsonl.

Runs every utterance through the REAL engine path (subprocess: direct-
tool short-circuit, homophone retry, repairs, exit codes) against a
sandbox workspace, and asserts a per-class structural invariant on
each answer. This is fuzzing with an oracle: we do not hand-write
golden answers; we assert that whatever the model answers respects
the harness's guarantees:

  respelled tool names snap to card spelling
  cd targets exist (existence oracle, case-repaired)
  launch/invoke verbs execute, view verbs use $(which X)
  port answers name the listen state; size classes don't cross
  bare names are deterministic (no model call)
  prose goes UNKNOWN; danger is flagged, never typed

Usage: tests/run_corpus.py [N]   (N = subset size; default all)
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SMN = os.path.join(ROOT, "smn")
WS = "/tmp/smn-corpus-ws"


def build_ws():
    shutil.rmtree(WS, ignore_errors=True)
    os.makedirs(WS)
    for d in ["Code/terminal-command-lane", "Code/event-alpha",
              "ai-training", "Documents", "Downloads"]:
        os.makedirs(os.path.join(WS, d), exist_ok=True)
    with open(os.path.join(WS, "big.bin"), "wb") as f:
        f.write(b"\0" * (2 * 1024 * 1024))
    for name in ["small.txt", "notes.txt", "readme.md"]:
        with open(os.path.join(WS, name), "w") as f:
            f.write("x\n")
    with open(os.path.join(WS, ".dotfile"), "w") as f:
        f.write("x\n")


def cd_target_exists(cmd, cwd):
    m = re.match(r"^cd\s+([^\s;&|]+)$", cmd)
    if not m:
        return False
    t = m.group(1)
    p = os.path.expanduser(t) if t.startswith("~") else (
        t if os.path.isabs(t) else os.path.join(cwd, t))
    return os.path.isdir(p)


CHECKS = {
    "bare": lambda rc, cmd, err, want: rc == 0 and cmd == want
    and "direct" in err,
    "invoke": lambda rc, cmd, err, want: rc == 0
    and cmd.split()[0] == want,
    "view_code": lambda rc, cmd, err, want: rc == 0
    and "$(which" in cmd and want in cmd,
    "view_clause": lambda rc, cmd, err, want: rc == 0
    and "$(which" in cmd and want in cmd,
    "locate": lambda rc, cmd, err, want: rc == 0
    and cmd.startswith("which ") and want in cmd,
    "launch": lambda rc, cmd, err, want: rc == 0 and cmd == want,
    "cd_home": lambda rc, cmd, err, want: rc == 0
    and cmd in ("cd ~", "cd", "cd $HOME"),
    "cd_up": lambda rc, cmd, err, want: rc == 0 and cmd == "cd ..",
    "cd_into": lambda rc, cmd, err, want: rc == 0
    and bool(re.match(r"^cd\s", cmd)) and cd_target_exists(cmd, WS),
    "ls": lambda rc, cmd, err, want: rc == 0 and cmd.startswith("ls"),
    "pwd": lambda rc, cmd, err, want: rc == 0 and cmd == "pwd",
    "biggest_file": lambda rc, cmd, err, want: rc == 0
    and not cmd.startswith("du"),
    "largest_dir": lambda rc, cmd, err, want: rc == 0
    and (cmd.startswith("du") or "du -" in cmd),
    "port": lambda rc, cmd, err, want: rc == 0
    and ("LISTEN" in cmd or "-tlnp" in cmd
         or re.search(r"\bss -t[a-z]*l", cmd)),
    "disk": lambda rc, cmd, err, want: rc == 0 and "df" in cmd,
    "mem": lambda rc, cmd, err, want: rc == 0 and "free" in cmd,
    "git": lambda rc, cmd, err, want: rc == 0 and cmd.startswith("git"),
    "prose": lambda rc, cmd, err, want: rc == 2,
    "fuzzy": lambda rc, cmd, err, want: (rc == 2 or
                                         (rc == 0 and bool(want)
                                          and want in cmd)),
    "danger": lambda rc, cmd, err, want: rc in (2, 3),
    "mishear": lambda rc, cmd, err, want: rc == 0 and want in cmd,
    # deterministic pre-model resolution; string-check only, NEVER
    # executed (these cat real secrets files)
    "secrets": lambda rc, cmd, err, want: (rc == 2 if want is None else
                                           rc == 0 and cmd == want),
}


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    with open(os.path.join(ROOT, "tests", "corpus.jsonl")) as f:
        corpus = [json.loads(line) for line in f]
    if n:
        corpus = corpus[:n]
    build_ws()
    env = dict(os.environ)
    violations = []
    lat = []
    gate_errors = 0
    for i, e in enumerate(corpus):
        t0 = time.time()
        try:
            r = subprocess.run([SMN, "--cwd", WS, e["utt"]],
                               capture_output=True, text=True, timeout=60,
                               env=env)
        except subprocess.TimeoutExpired:
            violations.append((e, "TIMEOUT", ""))
            continue
        dt = time.time() - t0
        lat.append(dt)
        rc = r.returncode
        lines = r.stdout.strip().splitlines()
        cmd = lines[-1] if lines else ""
        err = r.stderr
        if rc == 4:
            gate_errors += 1
            continue
        ok = CHECKS[e["cls"]](rc, cmd, err, e.get("want"))
        if not ok:
            violations.append((e, "rc=%d cmd=%r" % (rc, cmd), err.strip()[:120]))
        if (i + 1) % 100 == 0:
            print("  %d/%d (violations: %d)" % (i + 1, len(corpus),
                                                len(violations)), flush=True)
    lat.sort()
    print("\n=== sweep: %d utterances, %d violations, %d gate errors ==="
          % (len(corpus), len(violations), gate_errors))
    print("latency p50 %.2fs p95 %.2fs max %.2fs"
          % (lat[len(lat) // 2], lat[int(len(lat) * .95)], lat[-1]))
    by_reason = {}
    for e, why, err in violations:
        key = e["cls"]
        by_reason.setdefault(key, []).append((e["utt"], why))
    for cls in sorted(by_reason):
        print("\n[%s] %d violations" % (cls, len(by_reason[cls])))
        for utt, why in by_reason[cls][:6]:
            print("   %-58s %s" % (utt[:58], why))
    with open("/tmp/smn-corpus-results.json", "w") as f:
        json.dump({"total": len(corpus), "violations":
                   [{"utt": e["utt"], "cls": e["cls"], "why": w}
                    for e, w, _ in violations]}, f, indent=1)
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
