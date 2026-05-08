from __future__ import annotations

from datetime import date
from decimal import Decimal

DEFAULT_CURRENCY = "CAD"
DEFAULT_STATEMENT_YEAR = 2025
MAX_MATCH_DAY_DELTA = 3
MATCH_AMOUNT_TOLERANCE = Decimal("0.01")

DATE_FORMATS = [
    "%Y-%m-%d",
    "%m/%d/%Y",
    "%d/%m/%Y",
    "%m/%d/%y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%b %d %Y",
    "%b %d - %Y",
]

MONTH_DAY_FORMATS = ["%b %d", "%B %d"]

Q1_2025_START = date(2025, 1, 1)
Q1_2025_END = date(2025, 3, 31)
