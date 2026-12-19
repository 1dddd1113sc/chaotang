# -*- coding: utf-8 -*-
"""Per-user save locations for Chaotang."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import tempfile

PRODUCT_DIR = "Chaotang"
LEGACY_PRODUCT_DIR = "RoyalLineage"


def _user_data_root() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata)
    return Path.home() / ".local" / "share"


def current_save_dir() -> Path:
    return _user_data_root() / PRODUCT_DIR / "saves"


def legacy_save_dirs() -> tuple[Path, ...]:
    return (_user_data_root() / LEGACY_PRODUCT_DIR / "saves",)


def migrate_legacy_save_dir() -> Path | None:
    """Copy a pre-rename save directory once without touching the old copy."""
    if os.environ.get("YZG2_SAVE_DIR"):
        return None
    current = current_save_dir()
    if current.exists():
        return None
    source = next((path for path in legacy_save_dirs() if path.is_dir()), None)
    if source is None:
        return None
    current.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix=".chaotang-migrate-", dir=current.parent))
    try:
        shutil.copytree(source, temp, dirs_exist_ok=True)
        os.replace(temp, current)
    except OSError:
        shutil.rmtree(temp, ignore_errors=True)
        return None
    return current


def save_dir() -> Path:
    override = os.environ.get("YZG2_SAVE_DIR")
    if override:
        return Path(override)
    migrate_legacy_save_dir()
    return current_save_dir()


def resolve_save_dir() -> Path:
    override = os.environ.get("YZG2_SAVE_DIR")
    if override:
        return Path(override)
    current = current_save_dir()
    if current.is_dir():
        return current
    return next((path for path in legacy_save_dirs() if path.is_dir()), current)


def resolve_save_file(slot: str = "game_100") -> Path:
    override = os.environ.get("YZG2_SAVE_DIR")
    if override:
        return Path(override) / f"{slot}.json"
    current = current_save_dir()
    candidate = current / f"{slot}.json"
    if candidate.is_file():
        return candidate
    for legacy in legacy_save_dirs():
        candidate = legacy / f"{slot}.json"
        if candidate.is_file():
            return candidate
    return current / f"{slot}.json"


def installed_save_file(slot: str = "game_100") -> Path:
    """Resolve an existing user save without honoring test-only overrides."""
    current = current_save_dir()
    candidate = current / f"{slot}.json"
    if candidate.is_file():
        return candidate
    for legacy in legacy_save_dirs():
        candidate = legacy / f"{slot}.json"
        if candidate.is_file():
            return candidate
    return current / f"{slot}.json"
