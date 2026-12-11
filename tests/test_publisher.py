import json
from dataclasses import replace

import httpx
import pytest

from clinic.publisher import GitHubPublisher, PublishError
from clinic import rules
from clinic.rules.base import read_source

QUOTE = rules.get("quote-empty-v1")
CHECKS = tuple(QUOTE.repair.checks)


class FakeGitHub:
    def __init__(self, *, matched=True, conflict=False, rule=QUOTE):
        repair = rule.repair
        self.target, self.after = repair.target, repair.after
        self.files = {repair.target: repair.before,
                      **{path: read_source(path) for path in repair.context}}
        self.matched = matched
        self.conflict = conflict
        self.branch = None
        self.pull = None
        self.posts = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/repos/example/medic").strip("/")
        assert request.headers["authorization"] == "Bearer test-token"
        method = request.method
        if method == "POST":
            self.posts.append(path)
        if path == "":
            assert request.url.path == "/repos/example/medic"
            return self.reply({"default_branch": "main", "owner": {"login": "example"}})
        if path == "git/ref/heads/main":
            return self.reply({"object": {"sha": "baseline"}})
        if path.startswith("git/ref/heads/codex/"):
            return self.reply(self.branch) if self.branch else self.reply({}, 404)
        if path == "git/commits/baseline":
            return self.reply({"tree": {"sha": "old-tree"}})
        if method == "GET" and path == "git/trees/old-tree":
            return self.reply({"tree": self.listing("")})
        if method == "GET" and path.startswith("git/trees/tree:"):
            return self.reply({"tree": self.listing(path.removeprefix("git/trees/tree:"))})
        if path == "git/commits/patch":
            return self.reply({"tree": {"sha": "new-tree"}, "parents": [{"sha": "baseline"}]})
        if method == "POST" and path == "git/trees":
            payload = json.loads(request.content)
            assert payload["base_tree"] == "old-tree"
            assert payload["tree"] == [{"path": self.target, "type": "blob", "mode": "100644", "content": self.after}]
            return self.reply({"sha": "new-tree"}, 201)
        if method == "POST" and path == "git/commits":
            assert json.loads(request.content)["parents"] == ["baseline"]
            return self.reply({"sha": "patch"}, 201)
        if method == "POST" and path == "git/refs":
            assert json.loads(request.content)["ref"].startswith("refs/heads/codex/codemedic-")
            self.branch = {"object": {"sha": "patch"}}
            return self.reply({} if self.conflict else self.branch, 422 if self.conflict else 201)
        if path == "pulls" and method == "GET":
            assert request.url.params["base"] == "main"
            return self.reply([self.pull] if self.pull else [])
        if path == "pulls" and method == "POST":
            payload = json.loads(request.content)
            assert payload["draft"] is True
            assert payload["base"] == "main"
            assert "3 HTTP regression checks passed" in payload["body"]
            self.pull = {"number": 1, "html_url": "https://github.com/example/medic/pull/1",
                         "head": {"sha": "patch"}}
            return self.reply({} if self.conflict else self.pull, 422 if self.conflict else 201)
        raise AssertionError(f"Unexpected request: {method} {path}")

    def listing(self, directory):
        prefix = f"{directory}/" if directory else ""
        entries = {}
        for path, source in self.files.items():
            if not path.startswith(prefix):
                continue
            name, *rest = path.removeprefix(prefix).split("/")
            if rest:
                entries[name] = {"path": name, "type": "tree", "sha": f"tree:{prefix}{name}"}
            else:
                entries[name] = {"path": name, "type": "blob", "mode": "100644",
                                 "sha": GitHubPublisher.blob_sha(source if self.matched else "# different\n")}
        return list(entries.values())

    @staticmethod
    def reply(value, status=200):
        return httpx.Response(status, json=value)


def test_publisher_creates_and_reuses_one_draft():
    server = FakeGitHub()
    validation = {"checks": dict.fromkeys(CHECKS, True), "elapsed_ms": 777}
    with GitHubPublisher("example/medic", "test-token", transport=httpx.MockTransport(server)) as publisher:
        first = publisher.publish("incident-a", validation, QUOTE)
        again = publisher.publish("incident-a", validation, QUOTE)
    assert first == again
    assert first["number"] == 1
    assert server.posts.count("git/refs") == 1
    assert server.posts.count("pulls") == 1


def test_publisher_aborts_before_mutating_different_source():
    server = FakeGitHub(matched=False)
    with GitHubPublisher("example/medic", "test-token", transport=httpx.MockTransport(server)) as publisher:
        with pytest.raises(PublishError, match="differs from the tested baseline"):
            publisher.publish("incident-a", {}, QUOTE)
    assert not server.posts


def test_publisher_recovers_if_the_ref_and_pr_appeared_during_requests():
    server = FakeGitHub(conflict=True)
    validation = {"checks": dict.fromkeys(CHECKS, True), "elapsed_ms": 777}
    with GitHubPublisher("example/medic", "test-token", transport=httpx.MockTransport(server)) as publisher:
        assert publisher.publish("incident-a", validation, QUOTE)["number"] == 1


def test_publisher_finds_nested_target():
    target = "services/a/b/pricing.py"
    nested = replace(QUOTE, id="nested", repair=replace(QUOTE.repair, target=target, context=(), sources=(target,)))
    server = FakeGitHub(rule=nested)
    validation = {"checks": dict.fromkeys(CHECKS, True), "elapsed_ms": 777}
    with GitHubPublisher("example/medic", "test-token", transport=httpx.MockTransport(server)) as publisher:
        assert publisher.publish("incident-a", validation, nested)["number"] == 1
    assert "git/trees" in server.posts
