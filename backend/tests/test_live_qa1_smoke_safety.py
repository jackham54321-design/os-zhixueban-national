from __future__ import annotations

import importlib.util
import traceback
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Never


def _load_live_module() -> ModuleType | None:
    path = Path(__file__).with_name("live_qa1_qwen_smoke.py")
    spec = importlib.util.spec_from_file_location("qa1_live_smoke", path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_safe_fail() -> Callable[[str], Never] | None:
    module = _load_live_module()
    if module is None:
        return None
    candidate = getattr(module, "_safe_fail", None)
    return candidate if callable(candidate) else None


def test_live_failure_hides_active_exception_context() -> None:
    safe_fail = _load_safe_fail()
    assert safe_fail is not None

    private_marker = "PRIVATE-LIVE-ERROR-MARKER"
    try:
        raise RuntimeError(private_marker)
    except RuntimeError:
        try:
            safe_fail("safe live failure")
        except BaseException as failure:
            rendered = "".join(traceback.format_exception(failure))
        else:
            raise AssertionError("safe failure helper did not fail")

    assert "safe live failure" in rendered
    assert private_marker not in rendered


def test_live_budget_uses_approved_1024_completion_tokens() -> None:
    module = _load_live_module()
    assert module is not None
    settings_update = getattr(module, "_live_settings_update", None)
    assert callable(settings_update)

    assert settings_update() == {"model_max_completion_tokens": 1024}
