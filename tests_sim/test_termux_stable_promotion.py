import unittest
from pathlib import Path


class TermuxStablePromotionTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[1]
        workflows = root / ".github" / "workflows"
        self.workflow = (workflows / "promote-termux-stable.yml").read_text(encoding="utf-8")
        self.portable = (workflows / "shortautopro-portable.yml").read_text(encoding="utf-8")

    def test_promotion_requires_explicit_manual_confirmation(self):
        self.assertIn("workflow_dispatch:", self.workflow)
        self.assertIn("confirm:", self.workflow)
        self.assertIn("required: true", self.workflow)
        self.assertIn("type: string", self.workflow)
        self.assertIn("inputs.confirm == 'PROMOTE'", self.workflow)
        self.assertIn('test "$CONFIRMATION" = "PROMOTE"', self.workflow)
        self.assertNotIn("workflow_run:", self.workflow)
        self.assertNotIn("github.event.workflow_run", self.workflow)

    def test_portable_validator_is_github_hosted_and_read_only(self):
        self.assertIn("runs-on: ubuntu-24.04", self.portable)
        self.assertIn("contents: read", self.portable)
        self.assertNotIn("contents: write", self.portable)
        self.assertNotIn("runs-on: [self-hosted", self.portable)

    def test_write_token_stays_off_self_hosted_runner(self):
        self.assertIn("contents: write", self.workflow)
        self.assertIn("runs-on: ubuntu-latest", self.workflow)
        self.assertNotIn("runs-on: [self-hosted", self.workflow)

    def test_manual_promotion_uses_current_main(self):
        self.assertIn("ref: main", self.workflow)
        self.assertIn('actual="$(git rev-parse HEAD)"', self.workflow)
        self.assertIn('echo "PROMOTION_MODE=MANUAL"', self.workflow)

    def test_promotion_is_fast_forward_only(self):
        self.assertIn("git merge-base --is-ancestor origin/termux-stable HEAD", self.workflow)
        self.assertIn("PROMOTION_BLOCKED=termux_stable_diverged", self.workflow)
        self.assertNotIn("--force", self.workflow)


if __name__ == "__main__":
    unittest.main()
