import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from inv.scenario import benchmark


class Scenario(unittest.TestCase):
    @patch("inv.scenario.play")
    def test_validate_all_intervals_before_capture(self, replay):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "test.mov"
            source.touch()
            scenario = root / "scenario.yaml"
            for bad in ("-1", ".nan", ".inf"):
                scenario.write_text(
                    f"sessions:\n- source: {source}\n- source: {source}\n  close: {bad}\n"
                )
                with self.assertRaises(ValueError):
                    benchmark({}, root, scenario)
            replay.assert_not_called()

    @patch("inv.scenario.play")
    def test_invalid_later_label_prevents_capture(self, replay):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "test.mov"
            source.touch()
            scenario = root / "scenario.yaml"
            scenario.write_text(
                f"sessions:\n- source: {source}\n- source: {source}\n  expected: {{}}\n  expected_unknown_units: -1\n"
            )
            with self.assertRaises(ValueError):
                benchmark({}, root, scenario)
            replay.assert_not_called()
