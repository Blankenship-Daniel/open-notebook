"""
Async migration system for SurrealDB using the official Python client.
Based on patterns from sblpy migration system.

Migrations are discovered from ``open_notebook/database/migrations`` (next to
this file, so the working directory doesn't matter): ``N.surrealql`` is the
up migration and ``N_down.surrealql`` its rollback. Numbering must be
contiguous from 1 and every up file needs a matching down file.
"""

import re
from pathlib import Path
from typing import List, Tuple, Union

from loguru import logger

from .repository import db_connection, repo_query

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
_UP_RE = re.compile(r"^(\d+)\.surrealql$")
_DOWN_RE = re.compile(r"^(\d+)_down\.surrealql$")


def _strip_sql_comments(raw: str) -> str:
    """Drop full-line ``--`` comments and blank lines, keeping newlines.

    Only whole comment lines are removed. Joining lines with spaces (the old
    behaviour) would let a trailing ``stmt; -- note`` comment out everything
    that followed it in the file.
    """
    kept = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        kept.append(line.rstrip())
    return "\n".join(kept)


def discover_migrations(
    migrations_dir: Union[str, Path] = MIGRATIONS_DIR,
) -> Tuple[List[Path], List[Path]]:
    """Return ``(up_files, down_files)`` sorted by migration number.

    Raises ``RuntimeError`` if the numbering has gaps or an up/down pair is
    incomplete, so a half-added migration fails at startup instead of
    silently shifting version numbers.
    """
    directory = Path(migrations_dir)
    ups: dict = {}
    downs: dict = {}
    for path in directory.iterdir():
        if not path.is_file():
            continue
        if m := _UP_RE.match(path.name):
            ups[int(m.group(1))] = path
        elif m := _DOWN_RE.match(path.name):
            downs[int(m.group(1))] = path

    if not ups:
        raise RuntimeError(f"No migrations found in {directory}")

    expected = set(range(1, max(ups) + 1))
    missing_up = sorted(expected - set(ups))
    missing_down = sorted(set(ups) - set(downs))
    extra_down = sorted(set(downs) - set(ups))
    problems = []
    if missing_up:
        problems.append(f"missing up migration(s): {missing_up}")
    if missing_down:
        problems.append(f"missing down migration(s): {missing_down}")
    if extra_down:
        problems.append(f"down migration(s) without an up file: {extra_down}")
    if problems:
        raise RuntimeError(
            f"Inconsistent migrations in {directory}: " + "; ".join(problems)
        )

    numbers = sorted(ups)
    return [ups[n] for n in numbers], [downs[n] for n in numbers]


class AsyncMigration:
    """
    Handles individual migration operations with async support.
    """

    def __init__(self, sql: str) -> None:
        """Initialize migration with SQL content."""
        self.sql = sql

    @classmethod
    def from_file(cls, file_path: Union[str, Path]) -> "AsyncMigration":
        """Create migration from SQL file."""
        raw_content = Path(file_path).read_text(encoding="utf-8")
        return cls(_strip_sql_comments(raw_content))

    async def run(self, bump: bool = True) -> None:
        """Run the migration."""
        try:
            async with db_connection() as connection:
                await connection.query(self.sql)

            if bump:
                await bump_version()
            else:
                await lower_version()

        except Exception as e:
            logger.error(f"Migration failed: {str(e)}")
            raise


class AsyncMigrationRunner:
    """
    Handles running multiple migrations in sequence.
    """

    def __init__(
        self,
        up_migrations: List[AsyncMigration],
        down_migrations: List[AsyncMigration],
    ) -> None:
        """Initialize runner with migration lists."""
        self.up_migrations = up_migrations
        self.down_migrations = down_migrations

    async def run_all(self) -> None:
        """Run all pending up migrations."""
        current_version = await get_latest_version()

        for i in range(current_version, len(self.up_migrations)):
            logger.info(f"Running migration {i + 1}")
            await self.up_migrations[i].run(bump=True)

    async def run_one_up(self) -> None:
        """Run one up migration."""
        current_version = await get_latest_version()

        if current_version < len(self.up_migrations):
            logger.info(f"Running migration {current_version + 1}")
            await self.up_migrations[current_version].run(bump=True)

    async def run_one_down(self) -> None:
        """Run one down migration."""
        current_version = await get_latest_version()

        if current_version > 0:
            logger.info(f"Rolling back migration {current_version}")
            await self.down_migrations[current_version - 1].run(bump=False)


class AsyncMigrationManager:
    """
    Main migration manager with async support.
    """

    def __init__(self, migrations_dir: Union[str, Path] = MIGRATIONS_DIR):
        """Initialize migration manager from the migration files on disk."""
        up_files, down_files = discover_migrations(migrations_dir)
        self.up_migrations = [AsyncMigration.from_file(f) for f in up_files]
        self.down_migrations = [AsyncMigration.from_file(f) for f in down_files]
        self.runner = AsyncMigrationRunner(
            up_migrations=self.up_migrations,
            down_migrations=self.down_migrations,
        )

    async def get_current_version(self) -> int:
        """Get current database version."""
        return await get_latest_version()

    async def ping(self) -> None:
        """Check whether SurrealDB is reachable for migration startup."""
        async with db_connection() as connection:
            await connection.query("RETURN true;")

        # Also exercise the migration version path. get_current_version() already
        # treats a missing migrations table as version 0 for fresh databases.
        await self.get_current_version()

    async def needs_migration(self) -> bool:
        """Check if migration is needed."""
        current_version = await self.get_current_version()
        return current_version < len(self.up_migrations)

    async def run_migration_up(self):
        """Run all pending migrations."""
        current_version = await self.get_current_version()
        logger.info(f"Current version before migration: {current_version}")

        if await self.needs_migration():
            try:
                await self.runner.run_all()
                new_version = await self.get_current_version()
                logger.info(f"Migration successful. New version: {new_version}")
            except Exception as e:
                logger.error(f"Migration failed: {str(e)}")
                raise
        else:
            logger.info("Database is already at the latest version")


# Database version management functions
async def get_latest_version() -> int:
    """Get the latest version from the migrations table."""
    try:
        versions = await get_all_versions()
        if not versions:
            return 0
        return max(version["version"] for version in versions)
    except Exception:
        # If migrations table doesn't exist, we're at version 0
        return 0


async def get_all_versions() -> List[dict]:
    """Get all versions from the migrations table."""
    try:
        result = await repo_query("SELECT * FROM _sbl_migrations ORDER BY version;")
        return result
    except Exception:
        # If table doesn't exist, return empty list
        return []


async def bump_version() -> None:
    """Bump the version by adding a new entry to migrations table."""
    current_version = await get_latest_version()
    new_version = current_version + 1

    await repo_query(
        "CREATE type::thing('_sbl_migrations', $version) SET version = $version, applied_at = time::now();",
        {"version": new_version},
    )


async def lower_version() -> None:
    """Lower the version by removing the latest entry from migrations table."""
    current_version = await get_latest_version()
    if current_version > 0:
        await repo_query(
            "DELETE type::thing('_sbl_migrations', $version);",
            {"version": current_version},
        )
