# Copyright 2026 Google LLC.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# PM-Labs fork: default FastMCP's `subscriptions/listen` handler to off. Our
# tool catalog is static and never publishes change notifications, so idle
# listen streams are pure overhead. This is our port of upstream f49039f (whose
# coordinator.py wrapper targets GoogleProvider/audit code we don't ship).
# fastmcp reads its settings from the environment once, at import time, so if
# fastmcp was already imported (e.g. `fastmcp run`), set the live setting too.
# An explicit FASTMCP_ENABLE_SUBSCRIPTIONS_LISTEN always wins. Guarded by
# tests/pm_listen_default_test.py, which runs inside `docker build`.
import os as _os
import sys as _sys

if "FASTMCP_ENABLE_SUBSCRIPTIONS_LISTEN" not in _os.environ:
    _os.environ["FASTMCP_ENABLE_SUBSCRIPTIONS_LISTEN"] = "false"
    if "fastmcp" in _sys.modules:
        try:
            _sys.modules["fastmcp"].settings.enable_subscriptions_listen = False
        except AttributeError:
            pass
