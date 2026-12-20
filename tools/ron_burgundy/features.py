# tools/ron_burgundy/features.py
from __future__ import annotations

__version__ = "1.0.0"

from dataclasses import dataclass
from importlib import import_module
from pathlib import Path


@dataclass(frozen=True)
class Feature:
    key: str
    title: str
    operation: str
    cadence: str
    implemented: bool = True
    read_only: bool = True
    needs_game_validation: bool = False


def _plugins():
    # A new modules/feature.py is discovered without editing the router.
    directory = Path(__file__).resolve().parent / "modules"
    for path in sorted(directory.glob("*.py")):
        if path.name.startswith("_"):
            continue
        module = import_module("modules." + path.stem)
        feature = getattr(module, "FEATURE", None)
        if isinstance(feature, Feature) and feature.key == path.stem:
            yield feature


FEATURES: tuple[Feature, ...] = tuple(_plugins())
FEATURE_BY_KEY = {feature.key: feature for feature in FEATURES}


def enabled_scans() -> tuple[Feature, ...]:
    priority = {"calendar": 0, "task_list": 1, "mail": 2}
    return tuple(sorted((f for f in FEATURES if f.implemented and f.key in priority),
                        key=lambda f: priority[f.key]))


def execute_capture(survey, feature_key: str) -> None:
    feature = FEATURE_BY_KEY.get(feature_key)
    if feature is None or not feature.implemented:
        raise ValueError(f"Feature unavailable: {feature_key}")
    module = import_module("modules." + feature.key)
    return module.capture(survey)


def describe_features() -> list[dict]:
    return [f.__dict__.copy() for f in FEATURES]
