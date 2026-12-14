"""Create or update LangGraph checkpoint tables."""

from __future__ import annotations

from migration_agent.agent.checkpointer import setup_postgres_checkpointer


def main() -> int:
    setup_postgres_checkpointer()
    print("LangGraph checkpointer tables are ready.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
