"""Cho phép `pytest advanced/tests` import package `case_review` trong thư mục advanced/."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
