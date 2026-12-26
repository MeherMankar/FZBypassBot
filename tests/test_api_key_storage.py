import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import MagicMock, call, patch

# API/storage modules read database configuration at import time.
# Keep this suite on SQLite unless a test explicitly patches PostgreSQL.
os.environ["DATABASE_URL"] = ""
os.environ["NEON_DATABASE_URL"] = ""

from VexoraBypassBot.core import api_keys
from VexoraBypassBot.core import site_watcher
from VexoraBypassBot.core.storage import (
    _PROJECT_ROOT,
    connect_database,
    get_database_path,
    get_placeholder,
    uses_postgres,
)


class TestDatabasePath(unittest.TestCase):
    def test_corrupt_sqlite_is_backed_up_and_recreated(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            database_path = Path(temp_dir) / "corrupt.db"
            database_path.write_text("not a sqlite database", encoding="utf-8")

            with patch.dict(os.environ, {"DATABASE_URL": "", "NEON_DATABASE_URL": ""}):
                connection = connect_database(database_path)
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS recovery_test (id INTEGER)"
                )
                connection.commit()
                connection.close()

            backups = list(database_path.parent.glob("corrupt.db.corrupt-*.bak"))
            self.assertEqual(len(backups), 1)
            self.assertTrue(database_path.exists())
            with closing(sqlite3.connect(database_path)) as connection:
                result = connection.execute(
                    "SELECT name FROM sqlite_master WHERE name='recovery_test'"
                ).fetchone()
            self.assertIsNotNone(result)

    def test_default_path_does_not_depend_on_working_directory(self):
        with tempfile.TemporaryDirectory() as working_directory:
            original_directory = Path.cwd()
            try:
                os.chdir(working_directory)
                with patch.dict(os.environ, {"VEXORABYPASSBOT_DB_PATH": ""}):
                    self.assertEqual(
                        get_database_path(),
                        _PROJECT_ROOT / "api_keys.db",
                    )
            finally:
                os.chdir(original_directory)

    def test_configured_path_is_used(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            database_path = Path(temp_dir) / "runtime" / "api_keys.db"
            with patch.dict(
                os.environ,
                {"VEXORABYPASSBOT_DB_PATH": str(database_path)},
            ):
                self.assertEqual(get_database_path(), database_path)
            self.assertTrue(database_path.parent.is_dir())

    def test_neon_url_selects_postgres_connection(self):
        database_url = "postgresql://user:password@ep.example.neon.tech/app"
        with (
            patch.dict(
                os.environ,
                {"DATABASE_URL": database_url, "NEON_DATABASE_URL": ""},
            ),
            patch("psycopg.connect") as connect,
        ):
            connection = connect_database()
            self.assertEqual(get_placeholder(), "%s")
            self.assertTrue(uses_postgres())

        self.assertIs(connection, connect.return_value)
        connect.assert_called_once()
        self.assertEqual(connect.call_args.args, (database_url,))
        self.assertEqual(
            connect.call_args.kwargs["row_factory"].__name__,
            "dict_row",
        )

    def test_postgres_tables_and_placeholders_are_supported(self):
        database_url = "postgresql://user:password@ep.example.neon.tech/app"
        connection = MagicMock()
        connection.execute.return_value.fetchone.return_value = None
        with (
            patch.dict(
                os.environ,
                {"DATABASE_URL": database_url, "NEON_DATABASE_URL": ""},
            ),
            patch("psycopg.connect", return_value=connection),
            patch.object(api_keys, "_DB_PATH", None),
            patch.object(api_keys, "_PLACEHOLDER", "%s"),
            patch.object(site_watcher, "_DB_PATH", None),
            patch.object(site_watcher, "_PLACEHOLDER", "%s"),
        ):
            api_keys._init_db()
            api_keys.create_key("postgres-test")
            site_watcher._init_db()
            site_watcher.add_watcher("https://example.com", -1001234567890)
            sql = [
                call.args[0]
                for call in connection.execute.call_args_list
            ]

        self.assertIn("created_at BIGINT NOT NULL", sql[0])
        self.assertIn("VALUES (%s, %s, %s, %s)", sql[1])
        self.assertIn("id           BIGSERIAL PRIMARY KEY", sql[2])
        self.assertIn("VALUES (%s, %s, %s, %s)", sql[-1])

    def test_created_key_remains_in_database_after_reopening(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            database_path = Path(temp_dir) / "api_keys.db"
            with patch.object(api_keys, "_DB_PATH", database_path):
                api_keys._init_db()
                key = api_keys.create_key("restart-test")
                listed_keys = api_keys.list_keys()

            self.assertTrue(key.startswith("vex_"))
            self.assertEqual([item["key"] for item in listed_keys], [key])
            with closing(sqlite3.connect(database_path)) as connection:
                stored_key = connection.execute(
                    "SELECT key FROM api_keys WHERE label = ?",
                    ("restart-test",),
                ).fetchone()
            self.assertEqual(stored_key[0], key)

    def test_site_watcher_data_survives_database_reopening(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            database_path = Path(temp_dir) / "api_keys.db"
            with patch.object(site_watcher, "_DB_PATH", database_path):
                site_watcher._init_db()
                self.assertTrue(
                    site_watcher.add_watcher("https://example.com", -1001234567890)
                )
                watcher_id = site_watcher.list_watchers()[0]["id"]
                site_watcher._mark_seen(watcher_id, "https://example.com/post")
                self.assertTrue(site_watcher._is_seen("https://example.com/post"))
