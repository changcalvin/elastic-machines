"""Test helpers: load the real gateway modules even on Python 3.9, where their `X | None` hints don't parse
at runtime, by compiling them with postponed annotations. The scripts themselves run on 3.12 as documented."""
from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parents[1]
BACKEND = EVAL_DIR.parent / "backend"
sys.path.insert(0, str(EVAL_DIR))


def gateway_module(name: str) -> types.ModuleType:
    full = f"gateway.{name}"
    if full in sys.modules:
        return sys.modules[full]
    if sys.version_info >= (3, 10):
        sys.path.insert(0, str(BACKEND))
        return importlib.import_module(full)
    if "gateway" not in sys.modules:
        package = types.ModuleType("gateway")
        package.__path__ = [str(BACKEND / "gateway")]
        sys.modules["gateway"] = package
    path = BACKEND / "gateway" / f"{name}.py"
    module = types.ModuleType(full)
    module.__file__ = str(path)
    sys.modules[full] = module
    exec(compile("from __future__ import annotations\n" + path.read_text(), str(path), "exec"), module.__dict__)
    return module
