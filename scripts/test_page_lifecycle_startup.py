"""Deterministic coverage for Chromium's DevTools endpoint startup race."""

import unittest

from test_page_lifecycle_browser import wait_devtools_port


class FakeEndpoint:
    def __init__(self, values):
        self.values = iter(values)

    def read_text(self):
        value = next(self.values)
        if isinstance(value, Exception):
            raise value
        return value


class FakeProcess:
    def __init__(self, status=None):
        self.status = status

    def poll(self):
        return self.status


class DevToolsEndpointStartupTests(unittest.TestCase):
    def test_waits_for_a_complete_valid_port(self):
        endpoint = FakeEndpoint((FileNotFoundError(), "", "\n", "not-a-port\n", "9222\n/devtools/browser/id\n"))
        self.assertEqual(9222, wait_devtools_port(endpoint, FakeProcess(), timeout=1, pause=0))

    def test_rejects_a_browser_that_exits_before_readiness(self):
        with self.assertRaisesRegex(AssertionError, "exited before"):
            wait_devtools_port(FakeEndpoint(("",)), FakeProcess(7), timeout=1, pause=0)

    def test_empty_endpoint_remains_bounded(self):
        with self.assertRaisesRegex(AssertionError, "startup timed out"):
            wait_devtools_port(FakeEndpoint(("",)), FakeProcess(), timeout=-1, pause=0)


if __name__ == "__main__":
    unittest.main()
