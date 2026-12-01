"""Spaced-review steps shared by fixes and words (docs/detours-v1.md, docs/practice-v1.md)."""

from datetime import timedelta
from typing import Literal

# Wait after «right» at step 0, 1, 2; «right» at the last step masters (fixes) or knows (words) the item.
RIGHT_WAITS = (timedelta(days=3), timedelta(days=7), timedelta(days=21))
LAST_STEP = len(RIGHT_WAITS)
AGAIN_WAIT = timedelta(days=1)
Result = Literal["right", "again"]
