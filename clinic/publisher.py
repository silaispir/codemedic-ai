import hashlib
import re
from urllib.parse import quote

import httpx

from clinic.repair import ADAPTER, ADAPTER_SOURCE, AFTER, BEFORE, FINGERPRINT, TARGET

REPO_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+")


class PublishError(Exception):
    pass


class GitHubPublisher:
    def __init__(self, repository: str, token: str, *, transport=None):
        if not REPO_PATTERN.fullmatch(repository) or repository.split("/")[1] in (".", ".."):
            raise ValueError("Use OWNER/REPO for CODEMEDIC_GITHUB_REPO.")
        self.url = f"https://api.github.com/repos/{repository}"
        self.client = httpx.Client(
            timeout=10, trust_env=False,
            headers={"Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}",
                     "X-GitHub-Api-Version": "2026-03-10"},
            transport=transport,
        )

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.client.close()

    def request(self, method: str, path: str, *, optional_404: bool = False, **options):
        try:
            url = f"{self.url}/{path}" if path else self.url
            response = self.client.request(method, url, **options)
            if optional_404 and response.status_code == 404:
                return None
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as error:
            raise PublishError(f"GitHub returned HTTP {error.response.status_code}.") from error
        except (httpx.RequestError, ValueError) as error:
            raise PublishError("GitHub could not be reached or returned an invalid response.") from error

    @staticmethod
    def blob_sha(source: str) -> str:
        content = source.encode()
        return hashlib.sha1(f"blob {len(content)}\0".encode() + content, usedforsecurity=False).hexdigest()

    def baseline_tree(self, commit_sha: str) -> str:
        commit = self.request("GET", f"git/commits/{commit_sha}")
        tree_sha = commit["tree"]["sha"]
        root = self.request("GET", f"git/trees/{tree_sha}")["tree"]
        directory = next((entry for entry in root if entry["path"] == "demo_service"), None)
        if not directory or directory["type"] != "tree":
            raise PublishError("The target repository lacks the tested demo_service directory.")
        files = self.request("GET", f"git/trees/{directory['sha']}")["tree"]
        for path, source in ((TARGET, BEFORE), (ADAPTER, ADAPTER_SOURCE)):
            expected = {self.blob_sha(source), self.blob_sha(source.replace("\n", "\r\n"))}
            filename = path.split("/")[-1]
            entry = next((item for item in files if item["path"] == filename), None)
            if not entry or entry["mode"] != "100644" or entry["sha"] not in expected:
                raise PublishError(f"{path} differs from the tested baseline.")
        return tree_sha

    def candidate_tree(self, base_tree: str) -> str:
        return self.request("POST", "git/trees", json={
            "base_tree": base_tree,
            "tree": [{"path": TARGET, "mode": "100644", "type": "blob", "content": AFTER}],
        })["sha"]

    def publish(self, incident_id: str, validation: dict) -> dict:
        branch = f"codex/codemedic-{incident_id}-{FINGERPRINT[:10]}"
        title = "Handle empty quote quantities"
        repo = self.request("GET", "")
        base = repo["default_branch"]
        owner = repo["owner"]["login"]
        ref_path = f"git/ref/heads/{quote(branch, safe='/')}"
        ref = self.request("GET", ref_path, optional_404=True)
        created_sha = None
        if ref is None:
            base_ref = self.request("GET", f"git/ref/heads/{quote(base, safe='/')}")
            parent_sha = base_ref["object"]["sha"]
            tree_sha = self.candidate_tree(self.baseline_tree(parent_sha))
            commit = self.request("POST", "git/commits", json={
                "message": title, "tree": tree_sha, "parents": [parent_sha],
            })
            try:
                ref = self.request("POST", "git/refs", json={
                    "ref": f"refs/heads/{branch}", "sha": commit["sha"],
                })
            except PublishError:
                ref = self.request("GET", ref_path, optional_404=True)
                if ref is None:
                    raise
            created_sha = commit["sha"]

        sha = ref["object"]["sha"]
        if sha != created_sha:
            candidate = self.request("GET", f"git/commits/{sha}")
            parents = candidate["parents"]
            if len(parents) != 1:
                raise PublishError("The existing CodeMedic branch has unexpected history.")
            parent_sha = parents[0]["sha"]
            if candidate["tree"]["sha"] != self.candidate_tree(self.baseline_tree(parent_sha)):
                raise PublishError("The existing CodeMedic branch differs from the tested change.")

        def existing_pull():
            pulls = self.request("GET", "pulls", params={
                "head": f"{owner}:{branch}", "base": base, "state": "all",
            })
            if pulls and pulls[0]["head"]["sha"] != sha:
                raise PublishError("The existing pull request points to a different revision.")
            return pulls[0] if pulls else None

        pull = existing_pull()
        if pull is None:
            base_ref = self.request("GET", f"git/ref/heads/{quote(base, safe='/')}")
            if base_ref["object"]["sha"] != parent_sha:
                raise PublishError("The target branch changed during publication. Review the branch before retrying.")
            body = (
                f"CodeMedic incident: `{incident_id}`\n\n"
                "A zero quantity reached integer division in the quote service. "
                "The candidate returns HTTP 422 for that input.\n\n"
                f"Validation: {len(validation['checks'])} HTTP regression checks passed "
                f"in {validation['elapsed_ms']} ms. A reviewer approved this proposal."
            )
            try:
                pull = self.request("POST", "pulls", json={
                    "title": title, "body": body, "head": branch, "base": base, "draft": True,
                })
            except PublishError:
                pull = existing_pull()
                if pull is None:
                    raise
        return {"number": pull["number"], "url": pull["html_url"], "branch": branch}
