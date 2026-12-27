from app.store import Store, _to_postgres, open_store


def test_no_database_url_means_sqlite(tmp_path):
    assert open_store("", str(tmp_path / "a.db")).backend == "sqlite"


def test_unreachable_postgres_falls_back_to_sqlite_without_logging_the_password(tmp_path, caplog):
    store = open_store("postgresql://u:s3cretpw@127.0.0.1:1/db", str(tmp_path / "a.db"))
    assert isinstance(store, Store) and store.backend == "sqlite"
    assert store.mark_seen("t", "n1") is True
    assert "using SQLite" in caplog.text and "s3cretpw" not in caplog.text


def test_sql_is_translated_for_postgres():
    assert _to_postgres("INSERT OR IGNORE INTO optouts (key) VALUES (?)") == \
        "INSERT INTO optouts (key) VALUES (%s) ON CONFLICT DO NOTHING"
    assert _to_postgres("SELECT v FROM kv WHERE k=?") == "SELECT v FROM kv WHERE k=%s"
