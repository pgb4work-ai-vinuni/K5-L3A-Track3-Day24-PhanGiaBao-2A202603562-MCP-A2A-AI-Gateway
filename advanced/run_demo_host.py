"""Entry point: `python advanced/run_demo_host.py --root . --port 8003`, rồi mở http://127.0.0.1:8003."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from case_review.demo_host import main  # noqa: E402

if __name__ == "__main__":
    main()
