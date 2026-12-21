"""Runtime / environment helpers for the fake Telegram test server.

THIS IS THE ONLY MODULE IN ``test_telegram_server`` THAT IMPORTS ``os`` OR
``sys`` (or other process/filesystem primitives). Everything else in the
package and in the test suite imports the small, reviewable functions below
instead of touching the environment directly.

Keeping all environment access here makes it easy to audit what the tests can
do to the machine they run on.
"""

from __future__ import annotations

import os
import shutil
import sys
import textwrap

from test_telegram_server.constants import (
    TEST_BOT_TOKEN,
    TEST_SUDO_TELE_ID,
    TEST_WEBHOOK_URL,
)

_BOOTSTRAPPED = False
_CONFIG_PATH: str | None = None


def project_root() -> str:
    """Absolute path of the ``rcv_bot`` project root directory.

    ``runtime.py`` lives at ``<project root>/test_telegram_server/runtime.py``.
    """
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _test_run_dir() -> str:
    return os.path.join(project_root(), ".test_run")


def ensure_project_on_sys_path() -> str:
    """Make sure ``import helpers`` / ``import bot`` work from anywhere."""
    root = project_root()
    if root not in sys.path:
        sys.path.insert(0, root)
    return root


def _test_config_yaml() -> str:
    return textwrap.dedent(f"""\
        settings:
          production: 0
        database:
          name: rcv_bot_tests
          user: rcv_bot_tests
          password: ""
          host: localhost
        telegram:
          bot_token: "{TEST_BOT_TOKEN}"
          webhook_url: "{TEST_WEBHOOK_URL}"
          sudo_id: {TEST_SUDO_TELE_ID}
        webapp:
          cors_origins:
            - "http://localhost:5001"
    """)


def bootstrap_test_environment() -> str:
    """Prepare a private test config and return its path.

    Importing the bot has two side effects that matter for tests:

    * ``bot_middleware.admin_only`` reads the config (including ``sudo_id``)
      at import time, and
    * ``helpers.constants.DEFAULT_CONFIG_PATH`` is baked into the default
      arguments of the config loader when that module is imported.

    We therefore point ``DEFAULT_CONFIG_PATH`` at a generated config inside
    ``.test_run/`` *before* ``helpers.config_loader`` is imported. This never
    touches a developer's real ``config/config.yml``.
    """
    global _BOOTSTRAPPED, _CONFIG_PATH
    ensure_project_on_sys_path()

    # Localhost requests must not be routed through an HTTP proxy, otherwise
    # the fake Telegram API server may never receive the bot's requests.
    no_proxy = os.environ.get("NO_PROXY", "")
    proxy_entries = [
        entry.strip() for entry in no_proxy.split(",") if entry.strip()
    ]
    for local_host in ("127.0.0.1", "localhost", "::1"):
        if local_host not in proxy_entries:
            proxy_entries.append(local_host)
    os.environ["NO_PROXY"] = ",".join(proxy_entries)
    os.environ.setdefault("no_proxy", os.environ["NO_PROXY"])

    if _BOOTSTRAPPED and _CONFIG_PATH is not None:
        return _CONFIG_PATH

    config_dir = os.path.join(_test_run_dir(), "config")
    os.makedirs(config_dir, exist_ok=True)
    config_path = os.path.join(config_dir, "config.yml")
    with open(config_path, "w", encoding="utf-8") as config_file:
        config_file.write(_test_config_yaml())

    # ``helpers/__init__.py`` imports ``constants`` but not
    # ``config_loader``, so this import does not freeze the old path.
    import helpers.constants as constants

    constants.DEFAULT_CONFIG_PATH = config_path

    # Be defensive in case a test runner imported the config loader earlier.
    config_loader = sys.modules.get("helpers.config_loader")
    if config_loader is not None:
        config_loader.DEFAULT_CONFIG_PATH = config_path
        config_loader.BotConfig.load_from.__func__.__defaults__ = (
            config_path,
        )
        config_loader.ConfigLoader.load_config.__func__.__defaults__ = (
            config_path,
        )

    _BOOTSTRAPPED = True
    _CONFIG_PATH = config_path
    return config_path


def test_config_path() -> str:
    if _CONFIG_PATH is None:
        return bootstrap_test_environment()
    return _CONFIG_PATH


def get_env(name: str, default: str | None = None) -> str | None:
    """Read an environment variable without importing ``os`` elsewhere."""
    return os.environ.get(name, default)


def create_temp_dir(prefix: str = "case_") -> str:
    """Create a unique throw-away directory under ``.test_run/tmp``."""
    import uuid

    base_dir = os.path.join(_test_run_dir(), "tmp")
    os.makedirs(base_dir, exist_ok=True)
    temp_dir = os.path.join(base_dir, f"{prefix}{uuid.uuid4().hex}")
    os.makedirs(temp_dir, exist_ok=False)
    return temp_dir


def remove_dir(path: str) -> None:
    shutil.rmtree(path, ignore_errors=True)


def path_join(*parts: str) -> str:
    return os.path.join(*parts)
