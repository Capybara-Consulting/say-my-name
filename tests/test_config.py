"""Config file (~/.config/say-my-name/config): parsing, precedence,
bin_dirs tier. Offline — the live end-to-end (config-driven debug +
bin_dirs through the CLI) lives in test_battery.py."""
import os


class TestConfigParsing:
    def test_missing_file_is_empty(self, termcmd, monkeypatch, tmp_path):
        monkeypatch.setenv("TERMCMD_CONFIG", str(tmp_path / "absent"))
        assert termcmd.load_config() == {}

    def test_parses_keys_comments_and_unknowns(self, termcmd, monkeypatch,
                                               tmp_path):
        p = tmp_path / "config"
        p.write_text(
            "# say-my-name config\n"
            "gate = http://127.0.0.1:9999\n"
            "model = other.gguf   # trailing comment\n"
            "bin_dirs = ~/.opt/bin:~/bin\n"
            "temp = 0.2\n"
            "debug = on\n"
            "anything_else = ignored\n")
        monkeypatch.setenv("TERMCMD_CONFIG", str(p))
        cfg = termcmd.load_config()
        assert cfg == {
            "gate": "http://127.0.0.1:9999",
            "model": "other.gguf",
            "bin_dirs": "~/.opt/bin:~/bin",
            "temp": "0.2",
            "debug": "on",
        }

    def test_malformed_lines_skipped(self, termcmd, monkeypatch, tmp_path):
        p = tmp_path / "config"
        p.write_text("not a pair\n=\n= novalue\n\n")
        monkeypatch.setenv("TERMCMD_CONFIG", str(p))
        assert termcmd.load_config() == {}

    def test_bin_dirs_env_beats_file(self, termcmd, monkeypatch, tmp_path):
        p = tmp_path / "config"
        p.write_text("bin_dirs = %s\n" % (tmp_path / "cfg"))
        monkeypatch.setenv("TERMCMD_CONFIG", str(p))
        monkeypatch.delenv("TERMCMD_BIN_DIRS", raising=False)
        assert termcmd.bin_dirs() == [str(tmp_path / "cfg")]
        monkeypatch.setenv("TERMCMD_BIN_DIRS", "/envbin")
        assert termcmd.bin_dirs() == ["/envbin"]

    def test_bin_dirs_default_tier(self, termcmd, monkeypatch, tmp_path):
        monkeypatch.setenv("TERMCMD_CONFIG", str(tmp_path / "absent"))
        monkeypatch.delenv("TERMCMD_BIN_DIRS", raising=False)
        assert termcmd.bin_dirs() == [
            os.path.expanduser("~/.local/bin"),
            os.path.expanduser("~/bin"),
            "/usr/local/bin"]


class TestPathKeyword:
    """bin_dirs = $PATH: every PATH dir except the distro system bins."""

    def test_personal_dirs_only(self, termcmd, monkeypatch, tmp_path):
        p = tmp_path / "config"
        p.write_text("bin_dirs = $PATH\n")
        monkeypatch.setenv("TERMCMD_CONFIG", str(p))
        monkeypatch.setenv(
            "PATH",
            "%s:/usr/bin:/bin:%s:/usr/bin:/sbin" % (
                tmp_path, tmp_path / "missing"))
        monkeypatch.delenv("TERMCMD_BIN_DIRS", raising=False)
        # dedup, missing dirs skipped, system bins excluded, order kept
        assert termcmd.bin_dirs() == [str(tmp_path)]

    def test_local_bin_is_personal(self, termcmd, monkeypatch, tmp_path):
        p = tmp_path / "config"
        p.write_text("bin_dirs = auto\n")
        monkeypatch.setenv("TERMCMD_CONFIG", str(p))
        monkeypatch.setenv("PATH", "/usr/local/bin:%s:/usr/bin" % tmp_path)
        monkeypatch.delenv("TERMCMD_BIN_DIRS", raising=False)
        assert termcmd.bin_dirs() == ["/usr/local/bin", str(tmp_path)]

    def test_env_form(self, termcmd, monkeypatch, tmp_path):
        monkeypatch.setenv("TERMCMD_BIN_DIRS", "$PATH")
        monkeypatch.setenv("PATH", "%s:/usr/sbin:/sbin:/usr/bin" % tmp_path)
        assert termcmd.bin_dirs() == [str(tmp_path)]
