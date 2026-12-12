from __future__ import annotations

from pathlib import Path
import json
import unittest


ROOT = Path(".")
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
LOCAL_COMPOSE = (ROOT / "compose.yaml").read_text(encoding="utf-8")
IMAGE_COMPOSE = (ROOT / "compose.images.yaml").read_text(encoding="utf-8")
PUBLISH = (ROOT / ".github/workflows/publish-images.yml").read_text(encoding="utf-8")


class ReleaseContractTests(unittest.TestCase):
    def test_release_identity_is_consistent(self):
        self.assertRegex(VERSION, r"^[0-9]+\.[0-9]+\.[0-9]+$")
        package = json.loads((ROOT / "frontend/package.json").read_text(encoding="utf-8"))
        lockfile = json.loads((ROOT / "frontend/package-lock.json").read_text(encoding="utf-8"))
        identity = (ROOT / "frontend/app/domain/application.ts").read_text(encoding="utf-8")
        self.assertEqual(package["version"], VERSION)
        self.assertEqual(lockfile["version"], VERSION)
        self.assertEqual(lockfile["packages"][""]["version"], VERSION)
        self.assertIn(f"${{WORLDSAT_IMAGE_TAG:-{VERSION}}}", IMAGE_COMPOSE)
        self.assertIn(f'version: "{VERSION}"', identity)

    def test_local_and_pull_only_compose_paths_are_separate(self):
        self.assertIn("build:", LOCAL_COMPOSE)
        self.assertNotIn("build:", IMAGE_COMPOSE)
        self.assertIn("ghcr.io/exospacelabs/world-sat-monitor-frontend", IMAGE_COMPOSE)
        self.assertIn("ghcr.io/exospacelabs/world-sat-monitor-backend", IMAGE_COMPOSE)
        # API and all three workers must use the same release-tagged backend image.
        self.assertEqual(IMAGE_COMPOSE.count("world-sat-monitor-backend:${WORLDSAT_IMAGE_TAG"), 4)
        for compose, expected_image in (
            (LOCAL_COMPOSE, "world-sat-monitor-backend:local"),
            (IMAGE_COMPOSE, f"ghcr.io/exospacelabs/world-sat-monitor-backend:${{WORLDSAT_IMAGE_TAG:-{VERSION}}}"),
        ):
            for service in ("backend", "orbital-provider", "propagator", "contact-predictor"):
                with self.subTest(service=service, image=expected_image):
                    block = compose.split(f"\n  {service}:\n", 1)[1].split("\n  db:", 1)[0]
                    block = block.split("\n\n  ", 1)[0]
                    self.assertIn(f"    image: {expected_image}\n", block)
            predictor = compose.split("\n  contact-predictor:\n", 1)[1].split("\n  db:", 1)[0]
            self.assertIn('command: ["python", "-m", "app.contact_service"]', predictor)
            self.assertIn("settings_data:/data:ro", predictor)

    def test_image_publication_is_main_only_ci_gated_and_version_immutable(self):
        self.assertIn("workflow_run:", PUBLISH)
        self.assertIn("workflows: [CI]", PUBLISH)
        self.assertIn("branches: [main]", PUBLISH)
        self.assertIn("workflow_run.conclusion == 'success'", PUBLISH)
        self.assertIn("workflow_run.head_branch == 'main'", PUBLISH)
        self.assertNotIn("develop", PUBLISH)
        self.assertNotIn("workflow_dispatch", PUBLISH)
        self.assertIn("contents: write", PUBLISH)
        self.assertIn("packages: write", PUBLISH)
        self.assertIn("linux/amd64,linux/arm64", PUBLISH)
        self.assertIn("Detect release-impacting changes", PUBLISH)
        self.assertIn("No runtime/release inputs changed; skipping image publication and release tagging.", PUBLISH)
        self.assertIn("backend/tests/*", PUBLISH)
        self.assertIn("git ls-remote --tags origin", PUBLISH)
        self.assertIn("bump VERSION before publishing another main revision", PUBLISH)
        self.assertNotIn("legacy_v1", PUBLISH)
        self.assertNotIn("git tag -f", PUBLISH)
        self.assertNotIn("git push --force", PUBLISH)
        self.assertIn('git tag "$RELEASE_TAG" "$VALIDATED_SHA"', PUBLISH)
        self.assertIn('git push origin "refs/tags/${RELEASE_TAG}"', PUBLISH)


if __name__ == "__main__":
    unittest.main()
