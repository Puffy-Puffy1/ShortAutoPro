import unittest
from pathlib import Path


class RemoteControlBridgeTests(unittest.TestCase):
    def setUp(self):
        self.workflow = Path(".github/workflows/shortautopro-remote.yml")
        self.text = self.workflow.read_text(encoding="utf-8")

    def test_remote_control_workflow_exists(self):
        self.assertTrue(self.workflow.is_file())

    def test_runner_targets_self_hosted_windows_x64(self):
        self.assertIn("runs-on: [self-hosted, Windows, X64]", self.text)

    def test_workflow_keeps_repository_contents_read_only(self):
        self.assertIn("permissions:\n  contents: read", self.text)

    def test_push_changes_trigger_remote_validation(self):
        self.assertIn("push:", self.text)
        self.assertIn('      - "**.py"', self.text)
        self.assertIn('      - "**.sh"', self.text)
        self.assertIn('      - ".github/workflows/**"', self.text)

    def test_windows_health_delegates_inventory_to_canonical_repo_audit(self):
        self.assertIn("python tools/repo_audit.py", self.text)
        self.assertIn("if errorlevel 1 exit /b 1", self.text)
        self.assertIn("Git Bash ausente", self.text)
        self.assertIn("where ffmpeg", self.text)
        self.assertIn("where ffprobe", self.text)
        self.assertIn("config.sh local nao versionado - esperado", self.text)
        # Do not maintain a second, stale list of required or legacy files here.
        self.assertNotIn("media_runtime_adapter_v1.py", self.text)
        self.assertNotIn("video_professional.py", self.text)
        self.assertNotIn("wrapper legado presente", self.text)

    def test_remote_checkout_uses_current_node24_action_generation(self):
        self.assertIn("uses: actions/checkout@v7", self.text)
        self.assertNotIn("uses: actions/checkout@v4", self.text)


if __name__ == "__main__":
    unittest.main()
