"""Entry point: `python advanced/run_case_review.py --root . --port 8002` (từ thư mục gốc repo)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from case_review.__main__ import main  # noqa: E402

if __name__ == "__main__":
    main()
