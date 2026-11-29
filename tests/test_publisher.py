import json

import httpx
import pytest

from clinic.publisher import GitHubPublisher, PublishError
from clinic.repair import ADAPTER, ADAPTER_SOURCE, AFTER, BEFORE, CHECKS, TARGET


class FakeGitHub:
    def __init__(self, *, matched=True, conflict=False):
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
            return self.reply({"tree": [{"path": "demo_service", "type": "tree", "sha": "demo-tree"}]})
        if method == "GET" and path == "git/trees/demo-tree":
            return self.reply({"tree": [
                {"path": filename.split("/")[-1], "mode": "100644",
                 "sha": GitHubPublisher.blob_sha(source if self.matched else "# different\n")}
                for filename, source in ((TARGET, BEFORE), (ADAPTER, ADAPTER_SOURCE))
            ]})
        if path == "git/commits/patch":
            return self.reply({"tree": {"sha": "new-tree"}, "parents": [{"sha": "baseline"}]})
        if method == "POST" and path == "git/trees":
            payload = json.loads(request.content)
            assert payload["base_tree"] == "old-tree"
            assert payload["tree"] == [{"path": TARGET, "type": "blob", "mode": "100644", "content": AFTER}]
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

    @staticmethod
    def reply(value, status=200):
        return httpx.Response(status, json=value)


def test_publisher_creates_and_reuses_one_draft():
    server = FakeGitHub()
    validation = {"checks": dict.fromkeys(CHECKS, True), "elapsed_ms": 777}
    with GitHubPublisher("example/medic", "test-token", transport=httpx.MockTransport(server)) as publisher:
        first = publisher.publish("incident-a", validation)
        again = publisher.publish("incident-a", validation)
    assert first == again
    assert first["number"] == 1
    assert server.posts.count("git/refs") == 1
    assert server.posts.count("pulls") == 1


def test_publisher_aborts_before_mutating_different_source():
    server = FakeGitHub(matched=False)
    with GitHubPublisher("example/medic", "test-token", transport=httpx.MockTransport(server)) as publisher:
        with pytest.raises(PublishError, match="differs from the tested baseline"):
            publisher.publish("incident-a", {})
    assert not server.posts


def test_publisher_recovers_if_the_ref_and_pr_appeared_during_requests():
    server = FakeGitHub(conflict=True)
    validation = {"checks": dict.fromkeys(CHECKS, True), "elapsed_ms": 777}
    with GitHubPublisher("example/medic", "test-token", transport=httpx.MockTransport(server)) as publisher:
        assert publisher.publish("incident-a", validation)["number"] == 1
