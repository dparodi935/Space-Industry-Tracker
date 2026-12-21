"""SQLite connection helper and schema initialization."""

from contextlib import contextmanager
from pathlib import Path
import sqlite3
import threading
from typing import Iterator

from config import (
    DB_PATH,
    DEFAULT_FEEDS,
    DEFAULT_MILESTONE_TEMPLATES,
    DEFAULT_SETTINGS,
    DEFAULT_VEHICLE_ECONOMICS,
    SCHEMA_PATH,
)


_WAL_INITIALIZED_PATHS: set[str] = set()
_THREAD_LOCAL = threading.local()


def _get_pooled_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    """Return a reusable per-thread SQLite connection configured with fast PRAGMAs."""
    key = str(db_path)
    pool: dict[str, sqlite3.Connection] | None = getattr(_THREAD_LOCAL, "conns", None)
    if pool is None:
        pool = {}
        _THREAD_LOCAL.conns = pool

    conn = pool.get(key)
    if conn is not None:
        try:
            conn.execute("SELECT 1")
            return conn
        except sqlite3.Error:
            pool.pop(key, None)

    if key not in _WAL_INITIALIZED_PATHS:
        db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(key, timeout=15.0)
    conn.row_factory = sqlite3.Row
    if key not in _WAL_INITIALIZED_PATHS:
        conn.execute("PRAGMA journal_mode = WAL;")
        _WAL_INITIALIZED_PATHS.add(key)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA temp_store = MEMORY;")
    conn.execute("PRAGMA cache_size = -16000;")
    conn.execute("PRAGMA mmap_size = 67108864;")
    pool[key] = conn
    return conn


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    """Open a fresh SQLite connection (used when caller manages lifecycle directly)."""
    key = str(db_path)
    if key not in _WAL_INITIALIZED_PATHS:
        db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(key, timeout=15.0)
    conn.row_factory = sqlite3.Row
    if key not in _WAL_INITIALIZED_PATHS:
        conn.execute("PRAGMA journal_mode = WAL;")
        _WAL_INITIALIZED_PATHS.add(key)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA temp_store = MEMORY;")
    conn.execute("PRAGMA cache_size = -16000;")
    conn.execute("PRAGMA mmap_size = 67108864;")
    return conn


@contextmanager
def db_session(db_path: Path = DB_PATH) -> Iterator[sqlite3.Connection]:
    """Context manager using a pooled thread-local connection; commits on success, rolls back on error."""
    conn = _get_pooled_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def optimize_db(db_path: Path = DB_PATH) -> None:
    """Run lightweight SQLite query-planner optimization (safe on shutdown)."""
    try:
        with db_session(db_path) as conn:
            conn.execute("PRAGMA optimize;")
    except Exception:
        pass


def vacuum_db(db_path: Path = DB_PATH) -> tuple[float, float]:
    """Reclaim free SQLite pages via VACUUM and checkpoint WAL. Returns (before_mb, after_mb)."""
    before_mb = (db_path.stat().st_size / (1024 * 1024)) if db_path.is_file() else 0.0
    conn = get_connection(db_path)
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        conn.execute("VACUUM;")
        conn.execute("PRAGMA optimize;")
    finally:
        conn.close()
    after_mb = (db_path.stat().st_size / (1024 * 1024)) if db_path.is_file() else 0.0
    return before_mb, after_mb


def init_db(db_path: Path = DB_PATH, schema_path: Path = SCHEMA_PATH) -> None:
    """Create the database, run db/schema.sql via executescript(), and seed Phase 1 defaults."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    schema_sql = schema_path.read_text(encoding="utf-8")

    with db_session(db_path) as conn:
        conn.executescript(schema_sql)

        # Idempotent schema migrations for existing SQLite databases
        for table_name in ("articles", "launches"):
            cols = {
                row[1]
                for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
            }
            if "is_starred" not in cols:
                conn.execute(
                    f"ALTER TABLE {table_name} ADD COLUMN is_starred INTEGER NOT NULL DEFAULT 0"
                )
        gcat_cols = {
            row[1]
            for row in conn.execute("PRAGMA table_info(gcat_objects)").fetchall()
        }
        for col_name in ("launch_agency", "launch_tag", "object_type"):
            if col_name not in gcat_cols:
                conn.execute(f"ALTER TABLE gcat_objects ADD COLUMN {col_name} TEXT")
        lh_cols = {
            row[1]
            for row in conn.execute("PRAGMA table_info(launch_history)").fetchall()
        }
        if "lv_state" not in lh_cols:
            conn.execute("ALTER TABLE launch_history ADD COLUMN lv_state TEXT")
        if "is_suborbital" not in lh_cols:
            conn.execute(
                "ALTER TABLE launch_history ADD COLUMN is_suborbital INTEGER NOT NULL DEFAULT 0"
            )
        feed_cols = {
            row[1]
            for row in conn.execute("PRAGMA table_info(feeds)").fetchall()
        }
        for col_name in ("etag", "last_modified"):
            if col_name not in feed_cols:
                conn.execute(f"ALTER TABLE feeds ADD COLUMN {col_name} TEXT")

        # FTS5 full-text search index across all articles (title, summary, full_text)
        fts_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='articles_fts'"
        ).fetchone()
        conn.executescript(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
                title, summary, full_text,
                content='articles', content_rowid='id'
            );
            CREATE TRIGGER IF NOT EXISTS articles_fts_ai AFTER INSERT ON articles BEGIN
                INSERT INTO articles_fts(rowid, title, summary, full_text)
                VALUES (new.id, new.title, COALESCE(new.summary, ''), COALESCE(new.full_text, ''));
            END;
            CREATE TRIGGER IF NOT EXISTS articles_fts_ad AFTER DELETE ON articles BEGIN
                INSERT INTO articles_fts(articles_fts, rowid, title, summary, full_text)
                VALUES ('delete', old.id, old.title, COALESCE(old.summary, ''), COALESCE(old.full_text, ''));
            END;
            CREATE TRIGGER IF NOT EXISTS articles_fts_au AFTER UPDATE OF title, summary, full_text ON articles BEGIN
                INSERT INTO articles_fts(articles_fts, rowid, title, summary, full_text)
                VALUES ('delete', old.id, old.title, COALESCE(old.summary, ''), COALESCE(old.full_text, ''));
                INSERT INTO articles_fts(rowid, title, summary, full_text)
                VALUES (new.id, new.title, COALESCE(new.summary, ''), COALESCE(new.full_text, ''));
            END;
            """
        )
        if not fts_exists:
            conn.execute("INSERT INTO articles_fts(articles_fts) VALUES('rebuild')")

        # Performance indexes for Statistics, News, and Launch queries
        conn.executescript(
            """
            CREATE INDEX IF NOT EXISTS idx_lh_state_year ON launch_history(lv_state, launch_year);
            CREATE INDEX IF NOT EXISTS idx_lh_type_year ON launch_history(lv_type, launch_year);
            CREATE INDEX IF NOT EXISTS idx_lh_agency_year ON launch_history(agency, launch_year);
            CREATE INDEX IF NOT EXISTS idx_lh_year_outcome ON launch_history(launch_year, outcome);
            CREATE INDEX IF NOT EXISTS idx_lh_suborbital_year ON launch_history(is_suborbital, launch_year);
            CREATE INDEX IF NOT EXISTS idx_gcat_const_status ON gcat_objects(constellation, status);
            CREATE INDEX IF NOT EXISTS idx_gcat_veh_year ON gcat_objects(launch_vehicle, launch_year);
            CREATE INDEX IF NOT EXISTS idx_gcat_launch_tag ON gcat_objects(launch_tag);
            CREATE INDEX IF NOT EXISTS idx_gcat_objtype_year ON gcat_objects(object_type, launch_year);
            CREATE INDEX IF NOT EXISTS idx_gcat_state ON gcat_objects(state);
            CREATE INDEX IF NOT EXISTS idx_gcat_owner ON gcat_objects(owner);
            CREATE INDEX IF NOT EXISTS idx_gcat_orbit ON gcat_objects(orbit_class);
            CREATE INDEX IF NOT EXISTS idx_articles_triage_pub ON articles(triage_status, published_at DESC);
            CREATE INDEX IF NOT EXISTS idx_articles_triage_sk ON articles(triage_status, source_kind);
            """
        )

        # Ensure default settings exist without overwriting user preferences
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )

        # Seed the 10 default RSS feeds once on first startup
        seeded = conn.execute(
            "SELECT value FROM settings WHERE key = 'phase1_feeds_seeded'"
        ).fetchone()
        if seeded is None:
            for feed in DEFAULT_FEEDS:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO feeds (name, url, category, is_primary_source, source_type, enabled)
                    VALUES (?, ?, ?, ?, 'rss', 1)
                    """,
                    (
                        feed["name"],
                        feed["url"],
                        feed["category"],
                        feed["is_primary_source"],
                    ),
                )
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('phase1_feeds_seeded', '1')"
            )

        # Seed Phase 2 milestone templates & cost/kg economics once
        p2_seeded = conn.execute(
            "SELECT value FROM settings WHERE key = 'phase2_seeded'"
        ).fetchone()
        if p2_seeded is None:
            for name, sort_order in DEFAULT_MILESTONE_TEMPLATES:
                conn.execute(
                    "INSERT OR IGNORE INTO milestone_templates (name, sort_order) VALUES (?, ?)",
                    (name, sort_order),
                )
            for item in DEFAULT_VEHICLE_ECONOMICS:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO vehicle_economics (
                        vehicle_name, provider, payload_leo_kg, payload_gto_kg,
                        launch_price_usd_m, reusable, notes
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item["vehicle_name"],
                        item["provider"],
                        item["payload_leo_kg"],
                        item["payload_gto_kg"],
                        item["launch_price_usd_m"],
                        item["reusable"],
                        item["notes"],
                    ),
                )
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('phase2_seeded', '1')"
            )
