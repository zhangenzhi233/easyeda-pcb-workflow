"""Regression checks for local-only mode and the Harness dispatch boundary."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/easyeda-pcb-workflow/scripts"))
import choose_team_mode as routing


class TeamModes(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = Path(temp.name) / "config.toml"

    def configure(self, value):
        self.config.write_text(f"[mcp_servers.dsh-crew]\nenabled = {value}\n", encoding="utf-8")

    def test_local_work_never_consults_harness(self):
        with patch.object(routing, "harness_enabled", side_effect=AssertionError("accessed Harness")):
            for mode, scoped in (("codex-only", True), ("auto", False), ("with-deepseek", False)):
                result = routing.choose(mode, scoped, self.config, "off_peak", True, True)
                self.assertEqual(result["route"], "codex-only")

    def test_missing_disabled_malformed_or_non_boolean_switch(self):
        for value in (None, "false", '"true"', "broken TOML"):
            if value is not None:
                self.configure(value)
            for phase in ("peak", "off_peak"):
                result = routing.choose("with-deepseek", True, self.config, phase, True, True)
                self.assertEqual((result["route"], result["allow_peak_pricing"]), ("codex-only", False))

    def test_phase_channel_and_single_task_override(self):
        self.configure("true")
        cases = [
            (None, True, True, "check-pricing", False),
            ("unknown", True, True, "codex-only", False),
            ("unavailable", True, True, "codex-only", False),
            ("off_peak", False, False, "codex-only", False),
            ("peak", True, False, "codex-only", False),
            ("peak", False, True, "codex-only", False),
            ("peak", True, True, "with-deepseek", True),
            ("off_peak", False, True, "with-deepseek", False),
            ("off_peak", True, True, "with-deepseek", False),
            ("peak", False, True, "codex-only", False),
        ]
        for phase, authorized, available, route, allow_peak in cases:
            for mode in ("with-deepseek", "auto"):
                with self.subTest(phase=phase, mode=mode, authorized=authorized, available=available):
                    result = routing.choose(mode, True, self.config, phase, authorized, available)
                    self.assertEqual((result["route"], result["allow_peak_pricing"]), (route, allow_peak))

    def test_missing_or_invalid_package_profile_is_local(self):
        profile = self.config.with_name("profile.json")
        self.assertEqual(routing.installed_mode(profile), "codex-only")
        for content in ("not-json", '{"default_mode":"unknown"}', '["with-deepseek"]'):
            profile.write_text(content, encoding="utf-8")
            self.assertEqual(routing.installed_mode(profile), "codex-only")


if __name__ == "__main__":
    unittest.main()
