"""DB invariants (INV-DB-001 through INV-DB-004).

Tests verify the single canonical DB path, WAL/pragma settings on every
connection-open path, idempotent migration runner (with 0007 gap), and
test isolation (real storage/stoxy.db is never touched by the suite).
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest

pytestmark = [pytest.mark.invariant, pytest.mark.db]

_REPO_ROOT = Path(__file__).parent.parent.parent
_CANONICAL_DB = _REPO_ROOT / "storage" / "stoxy.db"


# ---------------------------------------------------------------------------
# INV-DB-001: All app DB access resolves to storage/stoxy.db
# ---------------------------------------------------------------------------


class TestINVDB001_CanonicalDBPath:
    """INV-DB-001: Every _DB_PATH in services/ resolves to storage/stoxy.db."""

    def test_all_service_db_paths_point_to_canonical(self):
        """Grep _DB_PATH assignments in services/; each must resolve to storage/stoxy.db."""
        import ast
        import re

        services_root = _REPO_ROOT / "services"
        # Patterns used in source: relative string literal OR Path(...) / "storage" / "stoxy.db"
        _STRING_PAT = re.compile(r'storage[/\\]stoxy\.db')

        mismatches: list[str] = []

        for py_file in services_root.rglob("*.py"):
            source = py_file.read_text(encoding="utf-8", errors="replace")
            # Only check files that define _DB_PATH
            if "_DB_PATH" not in source:
                continue
            # Every _DB_PATH definition line should reference storage/stoxy.db
            for lineno, line in enumerate(source.splitlines(), start=1):
                if "_DB_PATH" in line and "=" in line and "_DB_PATH" not in line.split("=")[0].strip().replace(" ", ""):
                    # It's an assignment line — check it mentions stoxy.db
                    if "_DB_PATH" in line and "=" in line:
                        rhs = line.split("=", 1)[-1]
                        if "stoxy.db" not in rhs and "DB_PATH" not in rhs.split("=")[0]:
                            mismatches.append(f"{py_file.relative_to(_REPO_ROOT)}:{lineno}: {line.strip()}")

        # A simpler, more reliable approach: collect resolved paths at module import
        # We verify the pattern in source is always 'stoxy.db'
        db_path_lines: list[tuple[str, int, str]] = []
        for py_file in services_root.rglob("*.py"):
            source = py_file.read_text(encoding="utf-8", errors="replace")
            for lineno, line in enumerate(source.splitlines(), start=1):
                stripped = line.strip()
                if stripped.startswith("_DB_PATH") and "=" in stripped:
                    db_path_lines.append((str(py_file.relative_to(_REPO_ROOT)), lineno, stripped))

        assert len(db_path_lines) > 0, "INV-DB-001: no _DB_PATH definitions found in services/"

        for filepath, lineno, line in db_path_lines:
            assert "stoxy.db" in line, (
                f"INV-DB-001: _DB_PATH at {filepath}:{lineno} does not reference stoxy.db: {line!r}"
            )

    def test_runner_default_path_is_canonical(self):
        """Migration runner _DEFAULT_DB resolves to storage/stoxy.db."""
        from storage.migrations.runner import _DEFAULT_DB

        assert _DEFAULT_DB.resolve() == _CANONICAL_DB.resolve(), (
            f"INV-DB-001: runner _DEFAULT_DB={_DEFAULT_DB} != canonical {_CANONICAL_DB}"
        )


# ---------------------------------------------------------------------------
# INV-DB-002: WAL + synchronous=NORMAL + foreign_keys=ON on every open
# ---------------------------------------------------------------------------


class TestINVDB002_PragmaSettings:
    """INV-DB-002: runner _open() applies WAL, synchronous=NORMAL, foreign_keys=ON."""

    def test_runner_open_sets_wal(self, tmp_path):
        """A DB opened by run_migrations has journal_mode=WAL."""
        from storage.migrations.runner import run_migrations

        db_path = tmp_path / "test_wal.db"
        run_migrations(db_path)

        conn = sqlite3.connect(str(db_path))
        row = conn.execute("PRAGMA journal_mode;").fetchone()
        conn.close()
        assert row[0] == "wal", (
            f"INV-DB-002: expected journal_mode=wal, got {row[0]!r}"
        )

    def test_runner_open_sets_foreign_keys(self, tmp_path):
        """A DB opened by run_migrations has foreign_keys=ON."""
        from storage.migrations import runner as runner_mod

        db_path = tmp_path / "test_fk.db"
        conn = runner_mod._open(Path(db_path))
        row = conn.execute("PRAGMA foreign_keys;").fetchone()
        conn.close()
        assert row[0] == 1, (
            f"INV-DB-002: expected foreign_keys=1, got {row[0]!r}"
        )

    def test_runner_open_sets_synchronous_normal(self, tmp_path):
        """A DB opened by _open() has synchronous=NORMAL (1)."""
        from storage.migrations import runner as runner_mod

        db_path = tmp_path / "test_sync.db"
        conn = runner_mod._open(Path(db_path))
        row = conn.execute("PRAGMA synchronous;").fetchone()
        conn.close()
        # NORMAL = 1
        assert row[0] == 1, (
            f"INV-DB-002: expected synchronous=1 (NORMAL), got {row[0]!r}"
        )

    def test_pragma_source_contains_all_three(self):
        """runner.py source sets all three required PRAGMAs."""
        runner_source = (_REPO_ROOT / "storage" / "migrations" / "runner.py").read_text()
        assert "PRAGMA journal_mode=WAL" in runner_source, (
            "INV-DB-002: PRAGMA journal_mode=WAL not found in runner.py"
        )
        assert "PRAGMA synchronous=NORMAL" in runner_source, (
            "INV-DB-002: PRAGMA synchronous=NORMAL not found in runner.py"
        )
        assert "PRAGMA foreign_keys=ON" in runner_source, (
            "INV-DB-002: PRAGMA foreign_keys=ON not found in runner.py"
        )


# ---------------------------------------------------------------------------
# INV-DB-003: Migration runner idempotent; tolerates 0007 gap
# ---------------------------------------------------------------------------


class TestINVDB003_MigrationIdempotent:
    """INV-DB-003: run_migrations is idempotent and skips the intentional 0007 gap."""

    def test_idempotent_double_run(self, tmp_path):
        """Calling run_migrations twice on the same DB does not raise or duplicate rows."""
        from storage.migrations.runner import run_migrations

        db_path = tmp_path / "idempotent.db"
        run_migrations(db_path)
        run_migrations(db_path)  # second call must not raise

        conn = sqlite3.connect(str(db_path))
        rows = conn.execute("SELECT filename FROM _migration_history ORDER BY filename;").fetchall()
        conn.close()

        filenames = [r[0] for r in rows]
        # Each migration appears exactly once
        assert len(filenames) == len(set(filenames)), (
            f"INV-DB-003: duplicate migration entries after double-run: {filenames}"
        )

    def test_0007_gap_not_in_history(self, tmp_path):
        """Migration 0007 intentionally missing; runner must not fail because of the gap."""
        from storage.migrations.runner import run_migrations

        db_path = tmp_path / "gap.db"
        run_migrations(db_path)

        conn = sqlite3.connect(str(db_path))
        rows = conn.execute("SELECT filename FROM _migration_history;").fetchall()
        conn.close()

        filenames = [r[0] for r in rows]
        # 0007 must not be present
        assert not any("0007" in f for f in filenames), (
            f"INV-DB-003: 0007 migration unexpectedly applied: {filenames}"
        )
        # 0006 and 0008 must both be present
        assert any("0006" in f for f in filenames), (
            "INV-DB-003: 0006 migration missing from history"
        )
        assert any("0008" in f for f in filenames), (
            "INV-DB-003: 0008 migration missing from history (gap not bridged)"
        )

    def test_migration_file_list_has_no_0007(self):
        """The migrations directory has no 0007 file (gap is intentional, not accidental)."""
        from storage.migrations.runner import _list_migration_files

        files = _list_migration_files()
        names = [f.name for f in files]
        assert not any(n.startswith("0007") for n in names), (
            f"INV-DB-003: 0007 migration file found in migrations dir: {names}"
        )

    def test_migrations_cover_expected_range(self):
        """Migrations 0001-0006 and 0008-0016 are all present."""
        from storage.migrations.runner import _list_migration_files

        files = _list_migration_files()
        numbers = set()
        import re
        for f in files:
            m = re.match(r"^(\d+)_", f.name)
            if m:
                numbers.add(int(m.group(1)))

        expected = set(range(1, 7)) | set(range(8, 17))
        missing = expected - numbers
        assert not missing, (
            f"INV-DB-003: missing migration(s): {sorted(missing)}"
        )


# ---------------------------------------------------------------------------
# INV-DB-004: Real storage/stoxy.db mtime unchanged across the suite
# ---------------------------------------------------------------------------


class TestINVDB004_TestIsolation:
    """INV-DB-004: Tests use isolated temp DBs; storage/stoxy.db is never touched."""

    def test_real_db_mtime_unchanged(self, temp_db):
        """The mtime of storage/stoxy.db is not modified by using a temp_db fixture."""
        if not _CANONICAL_DB.exists():
            pytest.skip("storage/stoxy.db does not exist in this environment")

        mtime_before = _CANONICAL_DB.stat().st_mtime

        # The temp_db fixture has already been set up (creating an isolated DB).
        # Write to the temp DB to confirm we're writing to the right place.
        conn = sqlite3.connect(str(temp_db))
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("CREATE TABLE IF NOT EXISTS _isolation_test (x INTEGER);")
        conn.execute("INSERT INTO _isolation_test VALUES (42);")
        conn.commit()
        conn.close()

        mtime_after = _CANONICAL_DB.stat().st_mtime
        assert mtime_after == mtime_before, (
            f"INV-DB-004: storage/stoxy.db was modified during test! "
            f"mtime before={mtime_before}, after={mtime_after}"
        )

    def test_temp_db_is_not_canonical(self, temp_db):
        """temp_db fixture returns a path that is NOT storage/stoxy.db."""
        assert temp_db.resolve() != _CANONICAL_DB.resolve(), (
            f"INV-DB-004: temp_db resolved to canonical DB path: {temp_db}"
        )
        assert "stoxy.db" not in temp_db.name or "test_" in temp_db.name, (
            f"INV-DB-004: temp_db name suspicious: {temp_db.name}"
        )

    def test_temp_db_has_migrations_applied(self, temp_db):
        """temp_db has _migration_history table and at least 15 migrations."""
        conn = sqlite3.connect(str(temp_db))
        rows = conn.execute("SELECT count(*) FROM _migration_history;").fetchone()
        conn.close()
        assert rows[0] >= 15, (
            f"INV-DB-004: temp_db has only {rows[0]} migrations, expected >= 15"
        )
