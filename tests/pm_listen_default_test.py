"""PM-Labs fork guard: FastMCP's `subscriptions/listen` handler is off by default.

This file is PM-Labs-only (no upstream counterpart) so upstream test edits never
conflict with it. The Dockerfile runs it at build time, like pm_static_auth_test.

Why: fastmcp >=4.2 registers the MCP 2026 `subscriptions/listen` handler by
default. Our tool catalog is static and never publishes change notifications,
so idle listen streams are pure overhead. ads_mcp/__init__.py defaults
FASTMCP_ENABLE_SUBSCRIPTIONS_LISTEN to "false" (our port of upstream f49039f,
whose coordinator.py wrapper targets GoogleProvider/audit code we don't ship).
If a sync or conflict resolution drops that block, this test fails the build.

The primary assertion is on the public `fastmcp.settings` value. The handler
check reads FastMCP internals, so it is skipped (not failed) if a future 4.x
release renames them -- that must not fail every build and roll back syncs.

Each check runs in a fresh interpreter: fastmcp reads its settings from the
environment once, at import time, so an in-process check would depend on which
test module happened to import fastmcp first.
"""

import json
import os
import subprocess
import sys
import unittest

_ENV_VAR = "FASTMCP_ENABLE_SUBSCRIPTIONS_LISTEN"

_PROBE = """
import json, sys
if sys.argv[1] == "fastmcp-first":
    import fastmcp  # noqa: F401  -- simulates `fastmcp run` importing it first
from ads_mcp.coordinator import mcp
import fastmcp
try:
    handler = "subscriptions/listen" in mcp._mcp_server._request_handlers
except AttributeError:
    handler = None
print(json.dumps({
    "setting": fastmcp.settings.enable_subscriptions_listen,
    "handler": handler,
}))
"""


def _probe(env_value=None, order="ads-first"):
    env = {k: v for k, v in os.environ.items() if k != _ENV_VAR}
    if env_value is not None:
        env[_ENV_VAR] = env_value
    result = subprocess.run(
        [sys.executable, "-c", _PROBE, order],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if result.returncode != 0:
        raise AssertionError(
            f"probe failed (exit {result.returncode}):\n{result.stderr}"
        )
    return json.loads(result.stdout.strip().splitlines()[-1])


class TestSubscriptionsListenDefault(unittest.TestCase):

    def _assert_listen(self, state, expected, msg):
        self.assertIs(state["setting"], expected, msg)
        if state["handler"] is not None:
            self.assertIs(state["handler"], expected, msg)

    def test_listen_disabled_by_default(self):
        self._assert_listen(
            _probe(),
            False,
            "subscriptions/listen is enabled with no env override -- the "
            "PM-Labs default in ads_mcp/__init__.py was dropped",
        )

    def test_listen_disabled_when_fastmcp_imported_first(self):
        self._assert_listen(
            _probe(order="fastmcp-first"),
            False,
            "subscriptions/listen is enabled when fastmcp is imported before "
            "ads_mcp -- the live-settings fallback in ads_mcp/__init__.py "
            "was dropped",
        )

    def test_listen_can_be_enabled_explicitly(self):
        self._assert_listen(
            _probe("true"),
            True,
            f"{_ENV_VAR}=true no longer enables subscriptions/listen -- check "
            "fastmcp's setting name before relying on the opt-in",
        )


if __name__ == "__main__":
    unittest.main()
