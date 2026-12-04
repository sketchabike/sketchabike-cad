# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Numeric search shared by the geometry modules. Pure."""

import math

ANGLE_TOLERANCE = 1e-12  # rad: a search over an angle stops at this bracket width
_INVERSE_GOLDEN = (math.sqrt(5) - 1) / 2


def golden_argmax(f, low: float, high: float, tolerance: float = ANGLE_TOLERANCE) -> float:
    """Where `f` is largest on [low, high], by golden-section search to a bracket of
    `tolerance`."""
    left = high - (high - low) * _INVERSE_GOLDEN
    right = low + (high - low) * _INVERSE_GOLDEN
    f_left, f_right = f(left), f(right)
    while high - low > tolerance:
        if f_left >= f_right:
            high, right, f_right = right, left, f_left
            left = high - (high - low) * _INVERSE_GOLDEN
            f_left = f(left)
        else:
            low, left, f_left = left, right, f_right
            right = low + (high - low) * _INVERSE_GOLDEN
            f_right = f(right)
    return left if f_left >= f_right else right
