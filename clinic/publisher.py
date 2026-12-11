import hashlib
import re
from urllib.parse import quote

import httpx

from clinic.rules.base import Rule, read_source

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

    def entry(self, tree_sha: str, path: str, listings: dict) -> dict | None:
        """Walk the tree one directory at a time and return the entry at path."""
        *directories, filename = path.split("/")
        for name in directories:
            if tree_sha not in listings:
                listings[tree_sha] = self.request("GET", f"git/trees/{tree_sha}")["tree"]
            folder = next((item for item in listings[tree_sha] if item["path"] == name), None)
            if not folder or folder["type"] != "tree":
                return None
            tree_sha = folder["sha"]
        if tree_sha not in listings:
            listings[tree_sha] = self.request("GET", f"git/trees/{tree_sha}")["tree"]
        return next((item for item in listings[tree_sha] if item["path"] == filename), None)

    def baseline_tree(self, commit_sha: str, rule: Rule) -> str:
        commit = self.request("GET", f"git/commits/{commit_sha}")
        tree_sha = commit["tree"]["sha"]
        repair = rule.repair
        listings = {}
        for path in (repair.target, *repair.context):
            source = repair.before if path == repair.target else read_source(path)
            expected = {self.blob_sha(source), self.blob_sha(source.replace("\n", "\r\n"))}
            entry = self.entry(tree_sha, path, listings)
            if not entry or entry.get("mode") != "100644" or entry["sha"] not in expected:
                raise PublishError(f"{path} differs from the tested baseline.")
        return tree_sha

    def candidate_tree(self, base_tree: str, rule: Rule) -> str:
        return self.request("POST", "git/trees", json={
            "base_tree": base_tree,
            "tree": [{"path": rule.repair.target, "mode": "100644", "type": "blob",
                      "content": rule.repair.after}],
        })["sha"]

    def publish(self, incident_id: str, validation: dict, rule: Rule) -> dict:
        branch = f"codex/codemedic-{incident_id}-{rule.fingerprint[:10]}"
        title = rule.repair.pr_title
        repo = self.request("GET", "")
        base = repo["default_branch"]
        owner = repo["owner"]["login"]
        ref_path = f"git/ref/heads/{quote(branch, safe='/')}"
        ref = self.request("GET", ref_path, optional_404=True)
        created_sha = None
        if ref is None:
            base_ref = self.request("GET", f"git/ref/heads/{quote(base, safe='/')}")
            parent_sha = base_ref["object"]["sha"]
            tree_sha = self.candidate_tree(self.baseline_tree(parent_sha, rule), rule)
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
            if candidate["tree"]["sha"] != self.candidate_tree(self.baseline_tree(parent_sha, rule), rule):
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
                f"{rule.repair.pr_body.en}\n\n"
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
