"""Run local source tests without inheriting real database or credential settings."""
from __future__ import annotations

import importlib
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for key in tuple(os.environ):
    if (
        key.startswith(("OS_AGENT_", "PG", "LEARNING_PRODUCT_", "VITE_"))
        or key in {"DATABASE_URL", "PYTHONPATH"}
        or re.search(r"SECRET|TOKEN|PASSWORD|API_KEY|ACCESS_KEY", key, re.IGNORECASE)
    ):
        os.environ.pop(key)
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
os.environ["PYTHONPATH"] = os.pathsep.join(map(str, [ROOT / "backend/src", ROOT]))
sys.path[:0] = [str(ROOT / "backend/src"), str(ROOT)]

config = importlib.import_module("os_agent_system.core.config")
config.Settings.model_config["env_file"] = None
real_env_file = config.DEFAULT_ENV_FILE.resolve()


def block_real_env(event: str, args: tuple) -> None:
    if (
        event == "open"
        and isinstance(args[0], (str, bytes, os.PathLike))
        and Path(os.fsdecode(args[0])).resolve() == real_env_file
    ):
        raise PermissionError("The real backend .env is outside this test scope")


sys.addaudithook(block_real_env)

if __name__ == "__main__":
    import pytest

    raise SystemExit(pytest.main(sys.argv[1:] or [str(ROOT / "backend/tests")]))
