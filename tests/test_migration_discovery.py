"""
ON-22: migrations are discovered from the package directory (not a hard-coded,
cwd-relative list) and SQL comments are stripped per line without collapsing
newlines.
"""

from pathlib import Path

import pytest

from open_notebook.database import async_migrate as am


def test_discovers_paired_migrations_in_numeric_order():
    ups, downs = am.discover_migrations()
    assert len(ups) == len(downs) == 24
    assert [p.name for p in ups[:3]] == ["1.surrealql", "2.surrealql", "3.surrealql"]
    assert ups[9].name == "10.surrealql"  # numeric, not lexicographic
    assert all(d.name == f"{i}_down.surrealql" for i, d in enumerate(downs, 1))


def test_manager_loads_all_migrations_regardless_of_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    manager = am.AsyncMigrationManager()
    assert len(manager.up_migrations) == 24
    assert len(manager.down_migrations) == 24
    assert all(m.sql.strip() for m in manager.up_migrations)


def test_missing_down_file_is_rejected(tmp_path):
    (tmp_path / "1.surrealql").write_text("DEFINE TABLE a;")
    (tmp_path / "1_down.surrealql").write_text("REMOVE TABLE a;")
    (tmp_path / "2.surrealql").write_text("DEFINE TABLE b;")
    with pytest.raises(RuntimeError, match="missing down migration"):
        am.discover_migrations(tmp_path)


def test_gap_in_numbering_is_rejected(tmp_path):
    for n in (1, 3):
        (tmp_path / f"{n}.surrealql").write_text("DEFINE TABLE a;")
        (tmp_path / f"{n}_down.surrealql").write_text("REMOVE TABLE a;")
    with pytest.raises(RuntimeError, match="missing up migration"):
        am.discover_migrations(tmp_path)


def test_comment_stripping_keeps_newlines(tmp_path):
    f: Path = tmp_path / "1.surrealql"
    f.write_text(
        "-- header comment\n"
        "DEFINE TABLE a; -- trailing note\n"
        "\n"
        "   -- indented comment\n"
        "DEFINE TABLE b;\n"
    )
    sql = am.AsyncMigration.from_file(f).sql
    assert sql == "DEFINE TABLE a; -- trailing note\nDEFINE TABLE b;"
    # The statement after a trailing comment survives on its own line
    assert "\nDEFINE TABLE b;" in sql
