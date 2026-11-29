from __future__ import annotations

import time
from typing import Callable

Clock = Callable[[], int]


def utc_now() -> int:
    return int(time.time())
