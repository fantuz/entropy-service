"""Deterministic state-machine coverage for native installer automation."""

import unittest
from unittest.mock import patch

from test_windows_gui_upgrade import Wizard


class InstallerAdvanceTests(unittest.TestCase):
    def test_long_install_queues_only_one_click_before_finish(self):
        wizard = Wizard.__new__(Wizard)
        polls = 0
        clicks = []

        def button(caption):
            if caption == "Install" and polls < 5:
                return 101
            if caption == "Finish" and polls >= 5:
                return 101
            return None

        def finished():
            nonlocal polls
            polls += 1
            return wizard.button("Finish") is not None

        wizard.button = button
        wizard.click = clicks.append
        wizard.controls = lambda: []
        with patch("test_windows_gui_upgrade.time.sleep"):
            wizard.advance(finished, timeout=1)

        self.assertEqual([101], clicks)


if __name__ == "__main__":
    unittest.main()
