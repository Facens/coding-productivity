"""Tokens behind 1Password references, with `op` faked."""

import subprocess
import sys

import pytest

import extract_github
import extract_gitlab
from lib import keychain, onepassword
from lib.config import Config

REF = "op://Work/GitLab token/credential"
GITLAB = "PLATFORM=gitlab\nGITLAB_URL=https://gitlab.example.com\nSTORAGE_BACKEND=duckdb\nDB_PATH=d\n"


@pytest.fixture
def op(monkeypatch):
    """Records each `op` call; set .result or .error to change the answer."""
    class Fake:
        calls = []
        result = subprocess.CompletedProcess([], 0, "op-token", "")
        error = None

        def __call__(self, argv, **kwargs):
            self.calls.append(argv)
            if self.error:
                raise self.error
            return self.result

    fake = Fake()
    fake.calls = []
    monkeypatch.delenv("OP_SERVICE_ACCOUNT_TOKEN", raising=False)
    monkeypatch.setattr(onepassword.shutil, "which", lambda name: "/bin/op")
    monkeypatch.setattr(onepassword.subprocess, "run", fake)
    return fake


def _config(tmp_dir, body):
    path = tmp_dir / ".coding-productivity.env"
    path.write_text(body)
    path.chmod(0o600)
    return Config(path)


@pytest.mark.parametrize("line", [f"GITLAB_TOKEN={REF}\n", f'GITLAB_TOKEN="{REF}"  # in 1Password\n'])
def test_reference_is_read_once_and_never_saved(tmp_dir, op, line):
    cfg = _config(tmp_dir, GITLAB + line)
    assert (cfg.GITLAB_TOKEN, cfg.GITLAB_TOKEN) == ("op-token", "op-token")
    assert op.calls == [["/bin/op", "read", "--no-newline", REF]]
    cfg.update("REPOS", "a/b")
    cfg.write(cfg._path)
    text = cfg._path.read_text()
    assert "op-token" not in text and REF in text


def test_reference_wins_over_the_keychain(tmp_dir, op, monkeypatch):
    monkeypatch.setattr(keychain, "get", lambda host: "kc-token")
    assert _config(tmp_dir, GITLAB + f"GITLAB_TOKEN={REF}\n").GITLAB_TOKEN == "op-token"
    assert _config(tmp_dir, GITLAB + "GITLAB_TOKEN=\n").GITLAB_TOKEN == "kc-token"


def test_plain_token_never_calls_op(tmp_dir, op):
    assert _config(tmp_dir, GITLAB + "GITLAB_TOKEN=plain\n").GITLAB_TOKEN == "plain"
    assert op.calls == []


def test_account_is_passed_except_to_a_service_account(tmp_dir, op, monkeypatch):
    body = GITLAB + f"GITLAB_TOKEN={REF}\nOP_ACCOUNT=acme.1password.com\n"
    _config(tmp_dir, body).GITLAB_TOKEN
    assert op.calls[-1][-2:] == ["--account", "acme.1password.com"]
    monkeypatch.setenv("OP_SERVICE_ACCOUNT_TOKEN", "ops_x")
    _config(tmp_dir, body).GITLAB_TOKEN
    assert "--account" not in op.calls[-1]


def test_validate_checks_the_form_without_asking_1password(tmp_dir, op):
    assert _config(tmp_dir, GITLAB + f"GITLAB_TOKEN={REF}\n").validate() == []
    errors = _config(tmp_dir, GITLAB + "GITLAB_TOKEN=op://Work/item\n").validate()
    assert len(errors) == 1 and "op://vault/item/field" in errors[0]
    assert op.calls == []


@pytest.mark.parametrize("ref, ok", [
    ("op://v/i/f", True), ("op://v/i/section/f", True), ("op://v/i/f?attribute=value", True),
    ("op://v/i", False), ("op://v/i/s/f/x", False), ("op://v/i(1)/f", False), ("op://v//f", False),
])
def test_reference_form(ref, ok):
    assert onepassword.is_valid(ref) is ok


def test_failures_say_why(op, monkeypatch):
    op.result = subprocess.CompletedProcess([], 1, "", "[ERROR] item not found\n")
    with pytest.raises(onepassword.OnePasswordError, match="item not found"):
        onepassword.read(REF)
    op.result = subprocess.CompletedProcess([], 0, "", "")
    with pytest.raises(onepassword.OnePasswordError, match="empty"):
        onepassword.read(REF)
    op.error = subprocess.TimeoutExpired("op", 1)
    with pytest.raises(onepassword.OnePasswordError, match="service account"):
        onepassword.read(REF)
    monkeypatch.setattr(onepassword.shutil, "which", lambda name: None)
    with pytest.raises(onepassword.OnePasswordError, match="not installed"):
        onepassword.read(REF)


@pytest.mark.parametrize("module, body", [
    (extract_gitlab, GITLAB + f"GITLAB_TOKEN={REF}\nREPOS=1\n"),
    (extract_github, f"PLATFORM=github\nGITHUB_TOKEN={REF}\nSTORAGE_BACKEND=duckdb\nDB_PATH=d\nREPOS=a/b\n"),
])
def test_extractors_stop_with_the_reason(tmp_dir, op, monkeypatch, capsys, module, body):
    op.result = subprocess.CompletedProcess([], 1, "", "account is locked")
    monkeypatch.chdir(tmp_dir)
    cfg = _config(tmp_dir, body)
    monkeypatch.setattr(sys, "argv", ["extract", "--config", str(cfg._path), "--full"])
    with pytest.raises(SystemExit) as stop:
        module.main()
    assert stop.value.code == 1
    out = capsys.readouterr()
    assert "account is locked" in out.out + out.err
