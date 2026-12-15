"""Convenience entrypoint so `python main.py` works from the project root."""

from __future__ import annotations

import uvicorn

from app.main import app


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
