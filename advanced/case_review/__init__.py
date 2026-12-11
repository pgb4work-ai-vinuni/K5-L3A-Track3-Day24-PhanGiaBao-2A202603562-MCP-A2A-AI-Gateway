"""Bonus 1 · MCP Apps: `case-review` server (read-only review of outputs/ and traces/)."""

from .server import REVIEW_URI, build_server

__all__ = ["REVIEW_URI", "build_server"]
