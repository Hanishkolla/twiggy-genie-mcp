"""Unit checks for fail-closed publication verification, using mocked HTTP."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from scripts import submission_gate as G


class SubmissionGateTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.root_patch = patch.object(G, "ROOT", self.root)
        self.root_patch.start()
        self.blobs = []
        lines = []
        for name in sorted(G.REQUIRED):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            body = name.encode()
            path.write_bytes(body)
            lines.append(hashlib.sha256(body).hexdigest() + "  " + name)
            self.blobs.append(
                {
                    "path": name,
                    "type": "blob",
                    "sha": hashlib.sha1(
                        f"blob {len(body)}\0".encode() + body
                    ).hexdigest(),
                }
            )
        self.manifest = ("\n".join(lines) + "\n").encode()
        (self.root / "release.sha256").write_bytes(self.manifest)
        self.blobs.append({"path": "release.sha256", "type": "blob", "sha": "unused"})
        self.repo = {
            "private": False,
            "created_at": "2026-12-26T10:00:00Z",
            "default_branch": "main",
            "full_name": "test/demo",
        }

    def tearDown(self):
        self.root_patch.stop()
        self.directory.cleanup()

    def mock(self):
        def route(request):
            if request.url.path.endswith("/contents/release.sha256"):
                return httpx.Response(200, content=self.manifest)
            if "/git/trees/" in request.url.path:
                return httpx.Response(
                    200, json={"tree": self.blobs, "truncated": False}
                )
            return httpx.Response(200, json=self.repo)

        return patch.object(
            G.httpx,
            "Client",
            return_value=httpx.Client(transport=httpx.MockTransport(route)),
        )

    def test_manifest_tampering_rejected(self):
        self.assertIn("match", G.verify_manifest())
        (self.root / "README.md").write_text("edited")
        with self.assertRaisesRegex(ValueError, "Manifest mismatch"):
            G.verify_manifest()

    def test_timestamp_requires_timezone(self):
        with self.assertRaises(ValueError):
            G.timestamp("2026-12-26T10:00:00")

    def test_public_source_and_timestamp(self):
        with self.mock():
            self.assertIn(
                "source matches",
                G.verify_repo("test/demo", G.timestamp("2026-12-26T09:00:00Z")),
            )

    def test_private_repo_rejected(self):
        self.repo["private"] = True
        with self.mock(), self.assertRaisesRegex(ValueError, "not public"):
            G.verify_repo("test/demo", G.timestamp("2026-12-26T09:00:00Z"))

    def test_repository_created_too_early_rejected(self):
        with self.mock(), self.assertRaisesRegex(ValueError, "after"):
            G.verify_repo("test/demo", G.timestamp("2026-12-26T10:00:00Z"))

    def test_public_source_drift_rejected(self):
        self.blobs[0]["sha"] = "0" * 40
        with (
            self.mock(),
            self.assertRaisesRegex(ValueError, "Published source differs"),
        ):
            G.verify_repo("test/demo", G.timestamp("2026-12-26T09:00:00Z"))
