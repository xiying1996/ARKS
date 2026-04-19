"""Query level definitions for search strategies."""

from enum import Enum


class QueryLevel(Enum):
    """Query complexity levels.

    L1: Fast - Vector search
    L2: Structural - Tree navigation
    L3: Deep - Multi-path search
    """

    L1 = 1
    L2 = 2
    L3 = 3
