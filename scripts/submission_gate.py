"""Final, fail-closed submission checklist. No credentials or LLM calls.

With no arguments it checks the source release and records public checks as
BLOCKED, never READY. After publication use the exact unlock timestamp,
public GitHub repository and HTTPS origin. Network/browser tests create
disposable simulated orders.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = {
    "README.md",
    "ARCHITECTURE.md",
    ".env.example",
    "WALKTHROUGH.md",
    "SUBMISSION.md",
    "requirements.txt",
    "Dockerfile",
    "eval_results.json",
    "order_trials.json",
    "twiggy/main.py",
    "twiggy/commerce.py",
    "twiggy/mcp_server.py",
    "twiggy/agent.py",
    "scripts/evaluate.py",
    "scripts/smoke_mcp.py",
    "scripts/submission_gate.py",
    "data/twiggy_genie_v1/restaurants.json",
    "data/twiggy_genie_v1/dishes.json",
    "data/twiggy_genie_v1/intents.json",
}


def timestamp(value):
    date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if date.tzinfo is None:
        raise ValueError("Use an explicit timezone (e.g. +05:30 for India).")
    return date.astimezone(timezone.utc)


def verify_manifest():
    # Manifest exists in the downloadable release and in the published repo.
    manifest = ROOT / "release.sha256"
    if not manifest.exists():
        raise ValueError("Run from the extracted release with release.sha256.")
    paths = set()
    for line in manifest.read_text(encoding="utf-8").splitlines():
        expected, name = line.split("  ", 1)
        path = (ROOT / name).resolve()
        if not path.is_relative_to(ROOT) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise ValueError("Invalid manifest entry.")
        if name in paths or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Manifest mismatch: {name}")
        paths.add(name)
    if not REQUIRED <= paths:
        raise ValueError("Required source files missing from manifest.")
    return f"{len(paths)} source files match release manifest"


def verify_repo(repository, unlocked_at):
    if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("Repository must be OWNER/REPO.")
    with httpx.Client(timeout=25, follow_redirects=False, trust_env=False) as client:
        base = "https://api.github.com/repos/" + repository
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "twiggy-submission-check",
        }
        # Anonymous request: public access, independent of the owner's sign-in.
        response = client.get(base, headers=headers)
        response.raise_for_status()
        repo = response.json()
        if repo.get("private") is not False:
            raise ValueError("Repository is not public.")
        if timestamp(repo["created_at"]) <= unlocked_at:
            raise ValueError("Repository was not created after the brief unlock.")
        ref = quote(repo["default_branch"], safe="")
        tree = client.get(
            f"{base}/git/trees/{ref}", headers=headers, params={"recursive": "1"}
        )
        tree.raise_for_status()
        data = tree.json()
        blobs = {
            x["path"]: x.get("sha") for x in data["tree"] if x.get("type") == "blob"
        }
        if data.get("truncated") or not (REQUIRED | {"release.sha256"}) <= blobs.keys():
            raise ValueError("Public repository is missing required source files.")
        remote_manifest = client.get(
            f"{base}/contents/release.sha256",
            headers={**headers, "Accept": "application/vnd.github.raw+json"},
        )
        remote_manifest.raise_for_status()
        if remote_manifest.content != (ROOT / "release.sha256").read_bytes():
            raise ValueError(
                "Public repository release manifest differs from local release."
            )
        # Compare each manifest file to its public Git blob, not merely
        # the manifest text: the latter can be stale after source edits.
        for line in (ROOT / "release.sha256").read_text(encoding="utf-8").splitlines():
            _, name = line.split("  ", 1)
            content = (ROOT / name).read_bytes()
            blob_sha = hashlib.sha1(
                f"blob {len(content)}\0".encode() + content
            ).hexdigest()
            if blobs.get(name) != blob_sha:
                raise ValueError(f"Published source differs from release: {name}")
        return f"{repo['full_name']} is public; created {repo['created_at']}; source matches"


def verify_public(origin):
    url = urlsplit(origin)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.path not in ("", "/")
        or url.query
        or url.fragment
        or url.username
        or url.password
    ):
        raise ValueError("Use an HTTPS origin, e.g. https://your-app.onrender.com.")
    with httpx.Client(base_url=origin, timeout=120, trust_env=False) as client:
        page = client.get("/")
        page.raise_for_status()
        if "twiggy" not in page.text.lower():
            raise ValueError("Public homepage is not Genie.")
        health = client.get("/healthz")
        health.raise_for_status()
        if not all(
            health.json().get(k) == v
            for k, v in {"status": "ok", "restaurants": 120, "dishes": 3000}.items()
        ):
            raise ValueError("Live catalogue is incomplete.")
        if client.post("/mcp", json={}).status_code != 401:
            raise ValueError("MCP endpoint did not challenge an anonymous request.")
        return "Unauthenticated homepage, 120/3000 catalogue, bearer challenge"


def run_script(name, *arguments, env=None):
    subprocess.run(
        [sys.executable, str(ROOT / "scripts" / name), *arguments],
        cwd=ROOT,
        check=True,
        timeout=300,
        env=env,
    )
    return name + " passed"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", help="GitHub OWNER/REPO")
    p.add_argument("--unlocked-at", help="Official unlock ISO timestamp with timezone")
    p.add_argument("--url", help="Public HTTPS origin (no /mcp)")
    p.add_argument("--output", default="submission_report.json")
    a = p.parse_args()
    results = []

    def check(name, fn=None, reason="Not supplied"):
        if fn is None:
            status, detail = "BLOCKED", reason
        else:
            try:
                detail = fn()
                status = "PASS"
            except Exception as exc:
                status, detail = "FAIL", str(exc)
        print(f"{status}: {name}: {detail}", flush=True)
        results.append({"check": name, "status": status, "detail": detail})

    check("release integrity", verify_manifest)
    check(
        "public repository and unlock date",
        (lambda: verify_repo(a.repo, timestamp(a.unlocked_at)))
        if a.repo and a.unlocked_at
        else None,
        "Need public repository and actual brief unlock timestamp",
    )
    check(
        "public HTTPS and bearer auth",
        (lambda: verify_public(a.url)) if a.url else None,
        "Need deployed HTTPS origin",
    )
    # Never run potentially mutating external demo checks if the public origin
    # check failed or if no origin was supplied.
    if results[-1]["status"] == "PASS":
        base = a.url.rstrip("/")
        check("live SDK tools", lambda: run_script("smoke_mcp.py", "--base", base))
        check(
            "live guardrail contract",
            lambda: run_script("check_contract.py", "--base", base),
        )
        check(
            "clean browser checkout",
            lambda: run_script(
                "browser_check.py", env={**os.environ, "TWIGGY_URL": base}
            ),
        )
    else:
        for name in (
            "live SDK tools",
            "live guardrail contract",
            "clean browser checkout",
        ):
            check(name, reason="Public HTTPS check not passed")
    # Do not label a repo ready on the strength of automatic checks alone.
    ready = all(x["status"] == "PASS" for x in results)
    report = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "automated_gate": "PASS" if ready else "NOT_READY",
        "manual_checks": [
            "Confirm no secrets in full published history",
            "Confirm host plan/storage and availability through 2 Feb 2027",
            "Rehearse and submit the two exact public links",
        ],
        "checks": results,
    }
    Path(a.output).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        "Automated gate:", report["automated_gate"], "| Manual checks still required."
    )
    return 0 if ready else 1


if __name__ == "__main__":
    sys.exit(main())
