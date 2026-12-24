"""Kubernetes resource quantities."""

from __future__ import annotations

import re
from decimal import Decimal

_DECIMAL = {"n": -9, "u": -6, "m": -3, "": 0, "k": 3, "M": 6, "G": 9, "T": 12, "P": 15, "E": 18}
_SCALE = {suffix: Decimal(10) ** power for suffix, power in _DECIMAL.items()}
_SCALE |= {f"{prefix}i": Decimal(1024) ** (i + 1) for i, prefix in enumerate("KMGTPE")}
_QUANTITY = re.compile(r"([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)([A-Za-z]*)")


def parse_quantity(value: str | float | None) -> Decimal:
    """Convert a quantity to cores or bytes. Unset counts as zero."""
    if value is None:
        return Decimal(0)
    match = _QUANTITY.fullmatch(str(value).strip())
    if not match or match[2] not in _SCALE:
        raise ValueError(f"invalid Kubernetes quantity: {value!r}")
    return Decimal(match[1]) * _SCALE[match[2]]
