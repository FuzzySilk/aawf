"""Run the guide against isolated services. No credentials or remote models needed."""
import unittest

from examples.integration_demo import exercise
from examples.integration_recovery import exercise as recover
from tests.test_service import ServiceFixture

try:
    from mcp import Client
except ImportError:
    Client = None


class GuideTests(ServiceFixture):
    def test_http_sdk_retry_after_restart(self):
        self.command("--init", "--port", str(self.port))
        self.start()
        original = exercise(self.root, "guide-request-01")
        self.stop()
        self.start()
        self.assertEqual(original, exercise(self.root, "guide-request-01"))
        self.stop()

    @unittest.skipIf(Client is None, "Install the mcp extra")
    def test_mcp_reads_same_outcome(self):
        self.command("--init", "--port", str(self.port))
        self.start()
        self.assertTrue(exercise(self.root, "guide-request-02", use_mcp=True).verified)
        self.stop()

    def test_budget_recovery(self):
        self.assertEqual(recover().cost, 0)
