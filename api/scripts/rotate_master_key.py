"""Re-wrap every customer's data key with the current master key (DATA_MASTER_KEY).

Rotating the master key:
  1. Set the new key as DATA_MASTER_KEY with DATA_MASTER_KEY_VERSION=<n+1>, and keep the
     old one as DATA_MASTER_KEY_V<n>. Restart the API: it reads both.
  2. Run this, as the owner (it bypasses row-level security to reach every customer's
     key, and only the owner may UPDATE user_keys). From api/:

         poetry run python scripts/rotate_master_key.py

  3. Remove DATA_MASTER_KEY_V<n> and restart.

Only user_keys rows change. The data keys themselves, and every assessment, stay as
they are. Prints counts only, never ids or keys.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine  # noqa: E402

from app.core import crypto  # noqa: E402


async def rotate(conn: AsyncConnection, ring: crypto.Keyring) -> int:
    """Re-wrap every key not yet under the current version; returns how many."""
    rows = (await conn.execute(text(
        "SELECT user_id, wrapped_key, key_version FROM user_keys WHERE key_version <> :v FOR UPDATE"
    ), {"v": ring.current_version})).all()
    for user_id, wrapped, version in rows:
        rewrapped, new_version = ring.wrap(user_id, ring.unwrap(user_id, bytes(wrapped), version))
        await conn.execute(
            text("UPDATE user_keys SET wrapped_key = :w, key_version = :v WHERE user_id = :u"),
            {"w": rewrapped, "v": new_version, "u": user_id},
        )
    return len(rows)


async def main() -> None:
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    url = os.environ.get("MIGRATIONS_DATABASE_URL")
    if not url:
        raise SystemExit("Set MIGRATIONS_DATABASE_URL (the owner login) in api/.env.")
    ring = crypto.keyring_from_env()
    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            n = await rotate(conn, ring)
    finally:
        await engine.dispose()
    print(f"re-wrapped {n} data key(s) under master key version {ring.current_version}")


if __name__ == "__main__":
    asyncio.run(main())
