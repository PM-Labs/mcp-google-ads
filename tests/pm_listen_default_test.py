"""PM-Labs fork guard: FastMCP's `subscriptions/listen` handler is off by default.

This file is PM-Labs-only (no upstream counterpart) so upstream test edits never
conflict with it. The Dockerfile runs it at build time, like pm_static_auth_test.

Why: fastmcp >=4.2 registers the MCP 2026 `subscriptions/listen` handler by
default. Our tool catalog is static and never publishes change notifications,
so idle listen streams are pure overhead. ads_mcp/__init__.py defaults
FASTMCP_ENABLE_SUBSCRIPTIONS_LISTEN to "false" (our port of upstream f49039f,
whose coordinator.py wrapper targets GoogleProvider/audit code we don't ship).
If a sync or conflict resolution drops that line, this test fails the build.

Each check runs in a fresh interpreter: fastmcp reads its settings from the
environment once, at import time, so an in-process check would depend on which
test module happened to import fastmcp first.
"""

import os
import subprocess
import sys
import unittest

_ENV_VAR = "FASTMCP_ENABLE_SUBSCRIPTIONS_LISTEN"

_PROBE = (
    "from ads_mcp.coordinator import mcp\n"
    "print('subscriptions/listen' in mcp._mcp_server._request_handlers)\n"
)


def _listen_registered(env_value=None):
    env = {k: v for k, v in os.environ.items() if k != _ENV_VAR}
    if env_value is not None:
        env[_ENV_VAR] = env_value
    result = subprocess.run(
        [sys.executable, "-c", _PROBE],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if result.returncode != 0:
        raise AssertionError(
            f"probe failed (exit {result.returncode}):\n{result.stderr}"
        )
    return result.stdout.strip().splitlines()[-1] == "True"


class TestSubscriptionsListenDefault(unittest.TestCase):

    def test_listen_disabled_by_default(self):
        self.assertFalse(
            _listen_registered(),
            "subscriptions/listen is registered with no env override -- the "
            "PM-Labs default in ads_mcp/__init__.py was dropped",
        )

    def test_listen_can_be_enabled_explicitly(self):
        self.assertTrue(
            _listen_registered("true"),
            f"{_ENV_VAR}=true no longer enables subscriptions/listen -- check "
            "fastmcp's setting name before relying on the opt-in",
        )


if __name__ == "__main__":
    unittest.main()
