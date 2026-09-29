"""CLI entry: ``liquid-web`` or ``python -m liquidbiopsy_agent.web``."""

from __future__ import annotations


def main() -> None:
    import uvicorn

    uvicorn.run(
        "liquidbiopsy_agent.web.app:app",
        host="127.0.0.1",
        port=8765,
        reload=False,
        factory=False,
    )


if __name__ == "__main__":
    main()
