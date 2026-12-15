"""Rebuildable index; readers never create or migrate a database."""

import os
import sqlite3
from pathlib import Path

SCHEMA_VERSION = 1


def default_db(*, write=False):
    """Reuse the local service index for reads when no personal cache is selected."""
    cache_home = os.environ.get("XDG_CACHE_HOME")
    base = Path(cache_home) if cache_home else Path.home() / ".cache"
    cache = base / "subactor-search" / "index.sqlite"
    if write or cache_home or cache.exists():
        return cache
    state_home = os.environ.get("XDG_STATE_HOME")
    state = Path(state_home) if state_home else Path.home() / ".local" / "state"
    service = state / "subactor-search" / "index.sqlite"
    return service if service.is_file() else cache


def connect(path, *, write=False):
    path = Path(path).expanduser().resolve()
    if not write and not path.is_file():
        raise ValueError("Brak indeksu. Uruchom: subactor-search index --root ~/github")
    if write:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Private database and journals even when invoked under a permissive umask.
        if not path.exists():
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
    db = sqlite3.connect(path.as_uri() + ("?mode=rwc" if write else "?mode=ro"),
                         uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    if write:
        db.execute("PRAGMA journal_mode=WAL")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, SCHEMA_VERSION):
            db.close()
            raise ValueError("Nieobsługiwana wersja indeksu; użyj nowej ścieżki --db.")
        db.executescript("""
        CREATE TABLE IF NOT EXISTS projects(
          id TEXT PRIMARY KEY, root TEXT NOT NULL, path TEXT NOT NULL,
          head TEXT, indexed_at TEXT NOT NULL, profile TEXT NOT NULL,
          coverage TEXT NOT NULL, fingerprint TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS documents(
          id INTEGER PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
          path TEXT NOT NULL, kind TEXT NOT NULL, digest TEXT NOT NULL,
          start_line INTEGER NOT NULL, end_line INTEGER NOT NULL, body TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS doc_project ON documents(project,kind);
        CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(
          body, path, project, content=documents, content_rowid=id,
          tokenize='unicode61 remove_diacritics 2');
        CREATE TRIGGER IF NOT EXISTS doc_insert AFTER INSERT ON documents BEGIN
          INSERT INTO search_fts(rowid,body,path,project)
          VALUES(new.id,new.body,new.path,new.project);
        END;
        CREATE TRIGGER IF NOT EXISTS doc_delete AFTER DELETE ON documents BEGIN
          INSERT INTO search_fts(search_fts,rowid,body,path,project)
          VALUES('delete',old.id,old.body,old.path,old.project);
        END;
        CREATE TABLE IF NOT EXISTS scans(
          id INTEGER PRIMARY KEY, root TEXT NOT NULL, started_at TEXT NOT NULL,
          finished_at TEXT NOT NULL, summary TEXT NOT NULL);
        PRAGMA user_version=1;
        """)
    elif db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
        db.close()
        raise ValueError("Nieobsługiwana wersja indeksu.")
    return db
