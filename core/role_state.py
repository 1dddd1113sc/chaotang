# -*- coding: utf-8 -*-
"""Shared availability checks for saved role rows."""
from __future__ import annotations

import math


def is_present(role: dict | None) -> bool:
    """Named role not explicitly dead and not past a numeric lifespan."""
    if not isinstance(role, dict) or not role.get("name"):
        return False
    state = role.get("state")
    if state == 1 or (isinstance(state, str) and state.strip() == "1"):
        return False
    lifespan = role.get("shouming")
    if isinstance(lifespan, bool):
        return False
    if isinstance(lifespan, (int, float)):
        return math.isfinite(lifespan) and lifespan > 0
    if isinstance(lifespan, str) and lifespan.strip():
        try:
            value = float(lifespan)
        except ValueError:
            return False
        return math.isfinite(value) and value > 0
    return True
