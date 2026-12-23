"""Tokens in the macOS keychain, with `security` faked."""

import subprocess

import pytest

import token_store
from lib import keychain
from lib.config import Config


class FakeSecurity:
    """Stands in for subprocess.run on /usr/bin/security."""

    def __init__(self):
        self.items = {}
        self.calls = []

    def __call__(self, argv, input=None, **kwargs):
        self.calls.append(argv)
        args = argv[1:]
        if args == ["-i"]:
            words = [w.strip('"') for w in input.split()]
            self.items[words[words.index("-a") + 1]] = words[words.index("-w") + 1]
            return subprocess.CompletedProcess(argv, 0, "", "")
        host = args[args.index("-a") + 1]
        if host not in self.items:
            return subprocess.CompletedProcess(argv, 44, "", "not found")
        if args[0] == "delete-generic-password":
            del self.items[host]
            return subprocess.CompletedProcess(argv, 0, "", "")
        return subprocess.CompletedProcess(argv, 0, self.items[host] + "\n", "")


@pytest.fixture
def security(monkeypatch):
    fake = FakeSecurity()
    monkeypatch.delenv("CODING_PRODUCTIVITY_NO_KEYCHAIN")
    monkeypatch.setattr(keychain.sys, "platform", "darwin")
    monkeypatch.setattr(keychain.os.path, "exists", lambda path: True)
    monkeypatch.setattr(keychain.subprocess, "run", fake)
    return fake


def _config(tmp_dir, body):
    path = tmp_dir / ".coding-productivity.env"
    path.write_text(body)
    path.chmod(0o600)
    return Config(path)


GITLAB = "PLATFORM=gitlab\nGITLAB_URL=https://gitlab.example.com\nSTORAGE_BACKEND=duckdb\nDB_PATH=d\n"


@pytest.mark.parametrize("line", ["", "GITLAB_TOKEN=\n", "GITLAB_TOKEN=  # in keychain\n"])
def test_empty_setting_reads_keychain(tmp_dir, security, line):
    security.items["gitlab.example.com"] = "kc-token"
    cfg = _config(tmp_dir, GITLAB + line)
    assert cfg.GITLAB_TOKEN == "kc-token"
    assert cfg.validate() == []


def test_token_in_file_wins_and_keychain_is_not_read(tmp_dir, security):
    security.items["gitlab.example.com"] = "kc-token"
    cfg = _config(tmp_dir, GITLAB + "GITLAB_TOKEN=file-token\n")
    assert cfg.GITLAB_TOKEN == "file-token"
    assert security.calls == []


def test_keychain_token_is_never_written_to_the_file(tmp_dir, security):
    security.items["github.com"] = "kc-token"
    cfg = _config(tmp_dir, "PLATFORM=github\nGITHUB_TOKEN=\n")
    assert cfg.GITHUB_TOKEN == "kc-token"
    cfg.update("REPOS", "acme/api")
    cfg.write(cfg._path)
    assert "kc-token" not in cfg._path.read_text()


def test_no_token_anywhere_is_an_error(tmp_dir, security):
    cfg = _config(tmp_dir, GITLAB)
    assert cfg.GITLAB_TOKEN is None
    assert any("GITLAB_TOKEN" in e for e in cfg.validate())


@pytest.mark.parametrize("url, host", [
    (None, "gitlab.com"),
    ("https://GitLab.example.com/", "gitlab.example.com"),
    ("gitlab.example.com:8443", "gitlab.example.com:8443"),
    ("https://oauth2@gitlab.example.com", "gitlab.example.com"),
])
def test_host_for(url, host):
    assert keychain.host_for("gitlab", url) == host


def test_store_keeps_the_token_off_the_command_line(security):
    keychain.store("github.com", "ghp_abc123")
    assert security.items == {"github.com": "ghp_abc123"}
    assert not any("ghp_abc123" in word for argv in security.calls for word in argv)


@pytest.mark.parametrize("bad", ["", 'a" -s x', "a b", "a\nb"])
def test_store_refuses_text_that_could_break_the_command(security, bad):
    with pytest.raises(ValueError):
        keychain.store("github.com", bad)
    assert security.calls == []


def test_token_store_cli(security, monkeypatch, capsys):
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO("glpat-secret9876\n"))
    args = ["gitlab", "--url", "https://gitlab.example.com"]
    assert token_store.main(["store", *args]) == 0
    assert token_store.main(["check", *args]) == 0
    out = capsys.readouterr().out
    assert "****9876" in out and "glpat-secret9876" not in out
    assert token_store.main(["delete", *args]) == 0
    assert token_store.main(["check", *args]) == 1


def test_skipped_when_turned_off():
    assert keychain.get("github.com") is None


@pytest.mark.parametrize("before, after", [
    ("PLATFORM=github\nGITHUB_TOKEN=old\nREPOS=a/b\n", "PLATFORM=github\nGITHUB_TOKEN=ghp_new1\nREPOS=a/b\n"),
    ("PLATFORM=github\n", "PLATFORM=github\nGITHUB_TOKEN=ghp_new1\n"),
    (None, "GITHUB_TOKEN=ghp_new1\n"),
])
def test_store_in_settings_file_without_a_keychain(tmp_dir, monkeypatch, capsys, before, after):
    """The keychain is turned off here (conftest), as on Linux."""
    import io
    path = tmp_dir / ".coding-productivity.env"
    if before is not None:
        path.write_text(before)
        path.chmod(0o644)
    monkeypatch.setattr("sys.stdin", io.StringIO("ghp_new1\n"))
    assert token_store.main(["store", "github", "--env-file", str(path)]) == 0
    assert path.read_text() == after
    assert path.stat().st_mode & 0o777 == 0o600
    assert Config(path).GITHUB_TOKEN == "ghp_new1"
    assert "ghp_new1" not in capsys.readouterr().out


def test_empty_token_leaves_the_settings_file_alone(tmp_dir, monkeypatch):
    import io
    path = tmp_dir / ".coding-productivity.env"
    path.write_text("GITHUB_TOKEN=old\n")
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert token_store.main(["store", "github", "--env-file", str(path)]) == 1
    assert path.read_text() == "GITHUB_TOKEN=old\n"
