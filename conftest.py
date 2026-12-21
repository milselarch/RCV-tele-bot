"""Bootstrap the test environment before pytest collects any test module.

The bot reads its config (notably ``telegram.sudo_id``) at import time. This
conftest points the config loader at a generated test config under
``.test_run/`` before any project module is imported. No real config file is
touched.
"""

from __future__ import annotations

from test_telegram_server.runtime import bootstrap_test_environment

bootstrap_test_environment()
