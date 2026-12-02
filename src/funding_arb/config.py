"""Load versioned YAML config."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = REPO_ROOT / "config" / "default.yaml"


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    cfg_path = Path(path) if path else DEFAULT_CONFIG_PATH
    with cfg_path.open() as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Config must be a mapping: {cfg_path}")
    data["_config_path"] = str(cfg_path.resolve())
    return data


def fee_schedule(cfg: dict[str, Any], venue: str) -> tuple[float, float]:
    fees = cfg["venues"][venue]["fees"]
    return float(fees["maker_bps"]), float(fees["taker_bps"])
