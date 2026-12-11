"""Chạy `case-review` qua Streamable HTTP để mở UI trong một host hỗ trợ MCP Apps.

    python advanced/run_case_review.py --root . --port 8002
"""

from __future__ import annotations

import argparse
from pathlib import Path

from .server import build_server


def main() -> None:
    parser = argparse.ArgumentParser(description="case-review MCP Apps server")
    parser.add_argument("--root", default=".", help="repo root containing outputs/ and traces/")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8002)
    args = parser.parse_args()

    import uvicorn
    from starlette.middleware.cors import CORSMiddleware

    app = build_server(Path(args.root)).streamable_http_app(stateless_http=True, json_response=True)
    # Host chạy trên trình duyệt (ví dụ ext-apps basic-host ở localhost) gọi server qua fetch.
    app = CORSMiddleware(
        app,
        allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=["mcp-session-id", "mcp-protocol-version"],
    )
    root = Path(args.root).resolve()
    print(f"case-review MCP server: http://{args.host}:{args.port}/mcp (root={root})")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
