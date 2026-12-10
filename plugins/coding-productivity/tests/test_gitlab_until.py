"""GitLab ``until``: a bare date covers the whole day, as in the GitHub client."""
from lib.gitlab_client import GitLabClient


def _params(until):
    client = GitLabClient(token="t", base_url="https://gitlab.example")
    seen = {}

    def fake_paginate(endpoint, params=None):
        seen.update(params or {})
        return iter(())

    client._paginate = fake_paginate
    list(client.get_commits(1, since="2026-11-01", until=until))
    return seen


def test_bare_date_until_is_end_of_day():
    assert _params("2026-11-30")["until"] == "2026-11-30T23:59:59Z"


def test_timestamp_until_is_kept():
    assert _params("2026-11-30T12:00:00Z")["until"] == "2026-11-30T12:00:00Z"
