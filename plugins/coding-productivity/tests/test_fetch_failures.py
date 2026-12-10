"""A commit whose fetch fails is retried, then fails the repo; it is never dropped."""

import sys
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

import extract_github
import extract_gitlab
from lib import checkpoint
from lib.gitlab_client import GitLabClient
from lib.storage import DuckDBStorage


def _storage(tmp_dir):
    st = DuckDBStorage(str(tmp_dir / "t.duckdb"))
    st.create_tables()
    return st


def _shas(st):
    return {r["commit_sha"] for r in st.query("SELECT commit_sha FROM commits")}


# ── GitHub ───────────────────────────────────────────────────────────────────

def _gh_detail(sha, email="dev@example.com"):
    who = {"name": "Dev", "email": email, "date": "2026-11-20T10:00:00Z"}
    return {"commit": {"author": who, "committer": who, "message": "m"},
            "stats": {"additions": 1, "deletions": 0, "total": 1},
            "parents": [], "html_url": f"https://x/{sha}"}


class FakeGitHub:
    """get_commit_detail answers from *plan*: sha -> list of results, one per call."""

    def __init__(self, shas, plan):
        self.shas, self.plan, self.calls = shas, plan, []

    def get_branches(self, repo):
        return ["main"]

    def get_commits(self, repo, since=None, until=None, sha=None):
        for s in self.shas:
            yield {"sha": s, "repository": {"id": 1}}

    def get_commit_detail(self, repo, sha):
        self.calls.append(sha)
        results = self.plan.get(sha)
        if results is None:
            return _gh_detail(sha)
        return results.pop(0) if len(results) > 1 else results[0]


def _gh_extract(client, st, batch_size=500):
    return extract_github._extract_commits(
        client, st, "acme/a", since=None, until=None, batch_size=batch_size,
        anon_key=None, merges=None, mapping_path=None)


def test_github_commit_that_fails_once_is_retried_and_stored(tmp_dir):
    st = _storage(tmp_dir)
    client = FakeGitHub(["a1", "b1", "c1"], {"b1": [None, _gh_detail("b1")]})
    with patch.object(checkpoint, "_CHECKPOINT_DIR", tmp_dir / "ckpt"):
        assert _gh_extract(client, st) == 3
    assert _shas(st) == {"a1", "b1", "c1"}
    assert client.calls.count("b1") == 2


def test_github_commit_that_keeps_failing_fails_the_repo(tmp_dir):
    st = _storage(tmp_dir)
    client = FakeGitHub(["a1", "b1", "c1", "d1"], {"a1": [None]})
    with patch.object(checkpoint, "_CHECKPOINT_DIR", tmp_dir / "ckpt"):
        with pytest.raises(RuntimeError, match="1 commit.*a1"):
            _gh_extract(client, st, batch_size=1)
        # What was fetched is kept, the failed commit is not stored...
        assert _shas(st) == {"b1", "c1", "d1"}
        # ...and the checkpoint has no resume position, so the next run does not
        # skip past the failed commit.
        ckpt = checkpoint.load("acme_a", quiet=True)
        assert ckpt["phase"] == "commits" and "last_sha" not in ckpt
        # Next run, fetch works: only the missing commit is added.
        client.plan = {}
        assert _gh_extract(client, st) == 1
    assert _shas(st) == {"a1", "b1", "c1", "d1"}


def test_github_bot_commit_is_filtered_not_failed(tmp_dir):
    st = _storage(tmp_dir)
    bot = _gh_detail("b1", "49699333+dependabot[bot]@users.noreply.github.com")
    client = FakeGitHub(["a1", "b1"], {"b1": [bot]})
    with patch.object(checkpoint, "_CHECKPOINT_DIR", tmp_dir / "ckpt"):
        assert _gh_extract(client, st) == 1
    assert _shas(st) == {"a1"}


def test_github_process_repo_reports_the_failure_and_keeps_the_checkpoint(tmp_dir, monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("1 commit(s) could not be fetched")
    monkeypatch.setattr(extract_github, "_extract_commits", boom)
    with patch.object(checkpoint, "_CHECKPOINT_DIR", tmp_dir):
        stats = extract_github._process_repo(
            None, None, "acme/a", since=None, until=None, batch_size=10,
            anon_key=None, merges=None, mapping_path=None)
        assert "could not be fetched" in stats["error"]
        assert checkpoint.exists("acme_a")


def _gh_cfg(tmp_dir, repos):
    cfg = tmp_dir / ".coding-productivity.env"
    cfg.write_text(f"STORAGE_BACKEND=duckdb\nDB_PATH={tmp_dir / 't.duckdb'}\nPLATFORM=github\n"
                   f"GITHUB_TOKEN=x\nREPOS={repos}\n")
    cfg.chmod(0o600)
    return cfg


@pytest.mark.parametrize("results,code", [({"acme/a": {}, "acme/b": {"error": "x"}}, 1),
                                          ({"acme/a": {}, "acme/b": {}}, None)])
def test_github_main_exits_non_zero_when_a_repo_failed(tmp_dir, monkeypatch, results, code):
    cfg = _gh_cfg(tmp_dir, "acme/a,acme/b")
    monkeypatch.setattr(extract_github, "GitHubClient",
                        lambda token: NS(list_repos=lambda *a, **kw: [], request_count=0))
    monkeypatch.setattr(extract_github.coverage, "github_coverage", lambda *a: [])
    ran = []
    monkeypatch.setattr(extract_github, "_process_repo",
                        lambda client, storage, repo, **kw: ran.append(repo) or results[repo])
    args = ["--config", str(cfg), "--since", "2026-11-01"]
    if code:
        with pytest.raises(SystemExit) as exc:
            extract_github.main(args)
        assert exc.value.code == code
    else:
        extract_github.main(args)
    assert ran == ["acme/a", "acme/b"]  # a failed repo does not stop the others


# ── GitLab ───────────────────────────────────────────────────────────────────

def _glc(sha):
    return {"id": sha, "author_name": "Dev", "author_email": "dev@example.com",
            "committed_date": "2026-11-20T10:00:00Z", "title": "t", "message": "t",
            "stats": {"additions": 1, "deletions": 0, "total": 1}, "parent_ids": []}


class FakeGitLab:
    def __init__(self, shas, diffs):
        self.shas, self.diffs, self.calls = shas, diffs, []

    def get_branches(self, project_id):
        return [{"name": "main", "commit": {}}]

    def get_commits(self, project_id, since=None, until=None, ref_name=None):
        for s in self.shas:
            yield _glc(s)

    def get_commit_diff(self, project_id, sha):
        self.calls.append(sha)
        results = self.diffs.get(sha, [[{"diff": "+x\n", "new_path": "f", "old_path": "f"}]])
        return results.pop(0) if len(results) > 1 else results[0]


_PROJECT = {"id": 7, "name": "p", "path_with_namespace": "g/p"}


def _gl_extract(client, st, batch_size=500):
    return extract_gitlab._extract_commits(
        client, st, _PROJECT, since=None, until=None, batch_size=batch_size,
        existing_shas=set(), anon_key=None, merges=None, excluded=set())


def test_gitlab_diff_that_fails_once_is_retried_and_stored_with_its_diff(tmp_dir):
    st = _storage(tmp_dir)
    ok = [{"diff": "+x\n", "new_path": "f", "old_path": "f"}]
    client = FakeGitLab(["a1", "b1"], {"b1": [None, ok]})
    commits, diffs, _ = _gl_extract(client, st)
    assert (commits, diffs) == (2, 2)
    assert _shas(st) == {"a1", "b1"}
    assert {r["commit_sha"] for r in st.query("SELECT commit_sha FROM diffs")} == {"a1", "b1"}


def test_gitlab_diff_that_keeps_failing_fails_the_project_without_a_diffless_commit(tmp_dir):
    st = _storage(tmp_dir)
    client = FakeGitLab(["a1", "b1"], {"a1": [None]})
    with pytest.raises(RuntimeError, match="1 commit diff.*a1"):
        _gl_extract(client, st)
    assert _shas(st) == {"b1"}  # a1 is not stored without its diff


def test_gitlab_genuinely_empty_diff_is_skipped_not_failed(tmp_dir):
    st = _storage(tmp_dir)
    client = FakeGitLab(["a1", "b1"], {"a1": [[]]})
    assert _gl_extract(client, st)[0] == 1
    assert _shas(st) == {"b1"}
    assert client.calls.count("a1") == 1  # no retry for a real empty diff


def test_gitlab_client_tells_a_failed_request_from_an_empty_diff(monkeypatch):
    client = GitLabClient.__new__(GitLabClient)
    monkeypatch.setattr(client, "_request", lambda *a, **kw: None)
    assert client.get_commit_diff(7, "a1") is None
    monkeypatch.setattr(client, "_request", lambda *a, **kw: NS(json=lambda: []))
    assert client.get_commit_diff(7, "a1") == []


def _gl_run(tmp_dir, monkeypatch, fail_path):
    cfg = tmp_dir / ".coding-productivity.env"
    cfg.write_text(f"STORAGE_BACKEND=duckdb\nDB_PATH={tmp_dir / 't.duckdb'}\nPLATFORM=gitlab\n"
                   "GITLAB_TOKEN=x\nGITLAB_URL=https://gitlab.example.com\nREPOS=1,2\n")
    cfg.chmod(0o600)
    projects = {str(i): {"id": i, "name": f"p{i}", "path_with_namespace": f"g/p{i}"}
                for i in (1, 2)}
    monkeypatch.setattr(extract_gitlab, "GitLabClient", lambda **kw: NS(request_count=0))
    monkeypatch.setattr(extract_gitlab, "_resolve_project_id", lambda c, ident: projects[ident])
    monkeypatch.setattr(extract_gitlab.coverage, "gitlab_coverage", lambda *a: [])
    ran = []

    def commits(client, storage, project, **kw):
        ran.append(project["path_with_namespace"])
        if project["path_with_namespace"] == fail_path:
            raise RuntimeError("1 commit diff(s) could not be fetched")
        return 0, 0, 0
    monkeypatch.setattr(extract_gitlab, "_extract_commits", commits)
    monkeypatch.setattr(extract_gitlab, "_extract_merge_requests", lambda *a, **kw: (0, 0))
    return cfg, ran


def test_gitlab_failed_project_keeps_its_checkpoint_and_the_others_run(tmp_dir, monkeypatch):
    cfg, ran = _gl_run(tmp_dir, monkeypatch, "g/p1")
    with patch.object(checkpoint, "_CHECKPOINT_DIR", tmp_dir / "ckpt"):
        failed = extract_gitlab.run(extract_gitlab.Config(cfg), single_project=None,
                                    since="2026-11-01", until=None, batch_size=10)
        assert failed == ["g/p1"] and ran == ["g/p1", "g/p2"]
        assert checkpoint.load("g_p1", quiet=True)["phase"] == "commits"
        assert checkpoint.load("g_p2", quiet=True) is None


@pytest.mark.parametrize("failed,code", [(["g/p1"], 1), ([], None)])
def test_gitlab_main_exits_non_zero_when_a_project_failed(tmp_dir, monkeypatch, failed, code):
    monkeypatch.setattr(extract_gitlab, "run", lambda *a, **kw: failed)
    monkeypatch.setattr(sys, "argv", ["extract_gitlab.py", "--config", str(tmp_dir / "c.env"),
                                      "--since", "2026-11-01"])
    monkeypatch.setattr(extract_gitlab, "Config",
                        lambda path: NS(validate=lambda: []))
    if code:
        with pytest.raises(SystemExit) as exc:
            extract_gitlab.main()
        assert exc.value.code == code
    else:
        extract_gitlab.main()
