"""CRUD, FTS5 search, and CSV export queries for Space Monitor."""

import csv
import io
from pathlib import Path
import re
from typing import Any, Optional

from config import DB_PATH
from db.connection import db_session


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _rows_to_dicts(rows) -> list[dict[str, Any]]:
    return [dict(row) for row in rows]


def build_fts_query(raw_query: str) -> str:
    """Convert arbitrary user input into a safe FTS5 MATCH expression."""
    tokens = re.findall(r"[\w]+", raw_query.strip(), flags=re.UNICODE)
    if not tokens:
        return ""
    return " ".join(f'"{token}"*' for token in tokens)


# ---------------------------------------------------------------------------
# Settings (with lightweight in-memory cache invalidated on writes)
# ---------------------------------------------------------------------------

_SETTINGS_CACHE: dict[tuple[str, str], Optional[str]] = {}
_GCAT_FILTER_OPTIONS_CACHE: dict[str, dict[str, list[str]]] = {}
_COUNTRY_ENTITIES_CACHE: dict[str, dict[str, dict[str, list[str]]]] = {}


def get_setting(key: str, default: Optional[str] = None, db_path: Path = DB_PATH) -> Optional[str]:
    ck = (str(db_path), key)
    if ck in _SETTINGS_CACHE:
        val = _SETTINGS_CACHE[ck]
        return val if val is not None else default
    with db_session(db_path) as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        val = row["value"] if row else None
        _SETTINGS_CACHE[ck] = val
        return val if val is not None else default


def set_setting(key: str, value: str, db_path: Path = DB_PATH) -> None:
    sval = str(value)
    with db_session(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (key, sval),
        )
    _SETTINGS_CACHE[(str(db_path), key)] = sval


def get_all_settings(db_path: Path = DB_PATH) -> dict[str, str]:
    with db_session(db_path) as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        res = {row["key"]: row["value"] for row in rows}
    db_k = str(db_path)
    for k, v in res.items():
        _SETTINGS_CACHE[(db_k, k)] = v
    return res


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------

def list_entities(
    status: Optional[str] = "active",
    entity_type: Optional[str] = None,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if entity_type:
        clauses.append("entity_type = ?")
        params.append(entity_type)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db_session(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM entities {where} ORDER BY name COLLATE NOCASE ASC",
            params,
        ).fetchall()
        return _rows_to_dicts(rows)


def create_entity(
    name: str,
    entity_type: str = "company",
    country: Optional[str] = None,
    website: Optional[str] = None,
    x_handle: Optional[str] = None,
    status: str = "active",
    db_path: Path = DB_PATH,
) -> int:
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Entity name is required.")
    with db_session(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO entities (name, entity_type, country, website, x_handle, status)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                clean_name,
                entity_type,
                (country or "").strip() or None,
                (website or "").strip() or None,
                (x_handle or "").strip() or None,
                status,
            ),
        )
        return int(cur.lastrowid)


def update_entity(
    entity_id: int,
    name: str,
    entity_type: str,
    country: Optional[str] = None,
    website: Optional[str] = None,
    x_handle: Optional[str] = None,
    status: str = "active",
    db_path: Path = DB_PATH,
) -> None:
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Entity name is required.")
    with db_session(db_path) as conn:
        conn.execute(
            """
            UPDATE entities
            SET name = ?, entity_type = ?, country = ?, website = ?, x_handle = ?, status = ?
            WHERE id = ?
            """,
            (
                clean_name,
                entity_type,
                (country or "").strip() or None,
                (website or "").strip() or None,
                (x_handle or "").strip() or None,
                status,
                entity_id,
            ),
        )


def delete_entity(entity_id: int, db_path: Path = DB_PATH) -> None:
    with db_session(db_path) as conn:
        conn.execute("DELETE FROM entities WHERE id = ?", (entity_id,))


# ---------------------------------------------------------------------------
# Feeds
# ---------------------------------------------------------------------------

def list_feeds(enabled_only: bool = False, db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    where = "WHERE enabled = 1" if enabled_only else ""
    with db_session(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM feeds {where} ORDER BY is_primary_source DESC, name COLLATE NOCASE ASC"
        ).fetchall()
        return _rows_to_dicts(rows)


def create_feed(
    name: str,
    url: str,
    category: str,
    is_primary_source: int = 0,
    enabled: int = 1,
    db_path: Path = DB_PATH,
) -> int:
    clean_name = name.strip()
    clean_url = url.strip()
    clean_cat = category.strip() or "General"
    if not clean_name or not clean_url:
        raise ValueError("Feed name and URL are required.")
    with db_session(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO feeds (name, url, category, is_primary_source, source_type, enabled)
            VALUES (?, ?, ?, ?, 'rss', ?)
            """,
            (clean_name, clean_url, clean_cat, 1 if is_primary_source else 0, 1 if enabled else 0),
        )
        return int(cur.lastrowid)


def update_feed(
    feed_id: int,
    name: str,
    url: str,
    category: str,
    is_primary_source: int,
    enabled: int,
    db_path: Path = DB_PATH,
) -> None:
    clean_name = name.strip()
    clean_url = url.strip()
    clean_cat = category.strip() or "General"
    if not clean_name or not clean_url:
        raise ValueError("Feed name and URL are required.")
    with db_session(db_path) as conn:
        conn.execute(
            """
            UPDATE feeds
            SET name = ?, url = ?, category = ?, is_primary_source = ?, enabled = ?
            WHERE id = ?
            """,
            (clean_name, clean_url, clean_cat, 1 if is_primary_source else 0, 1 if enabled else 0, feed_id),
        )


def toggle_feed(feed_id: int, enabled: bool, db_path: Path = DB_PATH) -> None:
    with db_session(db_path) as conn:
        conn.execute(
            "UPDATE feeds SET enabled = ? WHERE id = ?",
            (1 if enabled else 0, feed_id),
        )


def delete_feed(feed_id: int, db_path: Path = DB_PATH) -> None:
    with db_session(db_path) as conn:
        conn.execute("DELETE FROM feeds WHERE id = ?", (feed_id,))


def mark_feed_fetched(
    feed_id: int,
    fetched_at_iso: str,
    etag: Optional[str] = None,
    last_modified: Optional[str] = None,
    db_path: Path = DB_PATH,
) -> None:
    with db_session(db_path) as conn:
        if etag is not None or last_modified is not None:
            conn.execute(
                "UPDATE feeds SET last_fetched_at = ?, etag = COALESCE(?, etag), last_modified = COALESCE(?, last_modified) WHERE id = ?",
                (fetched_at_iso, etag, last_modified, feed_id),
            )
        else:
            conn.execute(
                "UPDATE feeds SET last_fetched_at = ? WHERE id = ?",
                (fetched_at_iso, feed_id),
            )


# ---------------------------------------------------------------------------
# Articles
# ---------------------------------------------------------------------------

def get_existing_article_external_ids(
    external_ids: list[str], db_path: Path = DB_PATH
) -> set[str]:
    """Return the subset of external_ids that already exist in the articles table."""
    clean = [eid for eid in external_ids if eid]
    if not clean:
        return set()
    placeholders = ",".join("?" for _ in clean)
    with db_session(db_path) as conn:
        rows = conn.execute(
            f"SELECT external_id FROM articles WHERE external_id IN ({placeholders})",
            clean,
        ).fetchall()
        return {str(r[0]) for r in rows}


def insert_article_if_new(
    feed_id: Optional[int],
    external_id: str,
    title: str,
    url: str,
    author: Optional[str],
    summary: Optional[str],
    full_text: Optional[str],
    published_at: str,
    source_kind: str = "rss",
    is_primary_source: int = 0,
    db_path: Path = DB_PATH,
) -> bool:
    """Insert an article deduplicated by external_id; upgrades legacy flat full_text if richer Markdown arrives."""
    with db_session(db_path) as conn:
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO articles (
                feed_id, external_id, title, url, author, summary, full_text,
                published_at, source_kind, is_primary_source
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                feed_id,
                external_id,
                title,
                url,
                author,
                summary,
                full_text,
                published_at,
                source_kind,
                1 if is_primary_source else 0,
            ),
        )
        if cur.rowcount > 0:
            _invalidate_badge_cache(db_path)
            return True

        # Upgrade previously cached flat text when richer formatted Markdown / images are available
        if full_text and ("\n\n" in full_text or "![" in full_text):
            existing = conn.execute(
                "SELECT id, full_text FROM articles WHERE external_id = ?",
                (external_id,),
            ).fetchone()
            if existing:
                old_text = existing["full_text"] or ""
                if ("\n\n" not in old_text and "![" not in old_text) or (
                    "![" in full_text and "![" not in old_text
                ):
                    conn.execute(
                        "UPDATE articles SET full_text = ?, summary = COALESCE(?, summary) WHERE id = ?",
                        (full_text, summary, existing["id"]),
                    )
        return False


_SIDEBAR_BADGE_CACHE: dict[str, dict[str, int]] = {}
_STATS_DATA_VERSION: int = 0


def get_stats_data_version() -> int:
    """Monotonic counter bumped whenever GCAT or launch_history data changes (for chart caching)."""
    return _STATS_DATA_VERSION


def _bump_stats_data_version() -> None:
    global _STATS_DATA_VERSION
    _STATS_DATA_VERSION += 1


def _invalidate_badge_cache(db_path: Path = DB_PATH) -> None:
    _SIDEBAR_BADGE_CACHE.pop(str(db_path), None)


def _build_article_fts_match(raw_query: str) -> Optional[str]:
    """Convert user search text into a safe FTS5 prefix MATCH expression."""
    import re as _re

    tokens = _re.findall(r"[A-Za-z0-9]+", raw_query.strip())
    if not tokens:
        return None
    return " ".join(f'"{t}"*' for t in tokens[:8])


def list_articles(
    triage_status: Optional[str] = "inbox",
    feed_id: Optional[int] = None,
    primary_only: bool = False,
    is_primary_source: Optional[int] = None,
    query: Optional[str] = None,
    starred_only: bool = False,
    source_kind: Optional[str] = None,
    exclude_source_kind: Optional[str] = "x_post",
    author: Optional[str] = None,
    include_full_text: bool = True,
    limit: int = 100,
    offset: int = 0,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if triage_status:
        clauses.append("a.triage_status = ?")
        params.append(triage_status)
    if feed_id is not None:
        clauses.append("a.feed_id = ?")
        params.append(feed_id)
    if is_primary_source is not None:
        clauses.append("a.is_primary_source = ?")
        params.append(1 if is_primary_source else 0)
    elif primary_only:
        clauses.append("a.is_primary_source = 1")
    if source_kind is not None:
        clauses.append("a.source_kind = ?")
        params.append(source_kind)
    elif exclude_source_kind:
        clauses.append("COALESCE(a.source_kind, 'rss') != ?")
        params.append(exclude_source_kind)
    if author and author.strip():
        clauses.append("lower(COALESCE(a.author, '')) = ?")
        params.append(author.strip().lower())
    if starred_only:
        clauses.append("COALESCE(a.is_starred, 0) = 1")
    if query and query.strip():
        fts_expr = _build_article_fts_match(query)
        like = f"%{query.strip().lower()}%"
        if fts_expr:
            clauses.append(
                "(a.id IN (SELECT rowid FROM articles_fts WHERE articles_fts MATCH ?) "
                "OR lower(COALESCE(f.name, '')) LIKE ? OR lower(COALESCE(a.author, '')) LIKE ?)"
            )
            params.extend([fts_expr, like, like])
        else:
            clauses.append(
                "(lower(a.title) LIKE ? OR lower(COALESCE(f.name, '')) LIKE ? "
                "OR lower(COALESCE(a.author, '')) LIKE ? OR lower(COALESCE(a.summary, '')) LIKE ?)"
            )
            params.extend([like, like, like, like])

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.extend([limit, max(0, int(offset))])
    art_cols = (
        "a.*"
        if include_full_text
        else (
            "a.id, a.feed_id, a.external_id, a.title, a.url, a.author, a.summary, "
            "NULL AS full_text, a.published_at, a.fetched_at, a.triage_status, "
            "a.source_kind, a.is_primary_source, a.is_starred"
        )
    )
    with db_session(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT {art_cols}, COALESCE(f.name, CASE WHEN a.source_kind = 'x_post' THEN COALESCE(a.author, 'X') ELSE 'Unknown Outlet' END) AS feed_name,
                   COALESCE(f.category, '') AS feed_category
            FROM articles a
            LEFT JOIN feeds f ON f.id = a.feed_id
            {where}
            ORDER BY a.published_at DESC, a.id DESC
            LIMIT ? OFFSET ?
            """,
            params,
        ).fetchall()
        return _rows_to_dicts(rows)


def count_articles(
    triage_status: Optional[str] = "inbox",
    feed_id: Optional[int] = None,
    is_primary_source: Optional[int] = None,
    query: Optional[str] = None,
    starred_only: bool = False,
    source_kind: Optional[str] = None,
    exclude_source_kind: Optional[str] = "x_post",
    author: Optional[str] = None,
    db_path: Path = DB_PATH,
) -> int:
    clauses: list[str] = []
    params: list[Any] = []
    if triage_status:
        clauses.append("a.triage_status = ?")
        params.append(triage_status)
    if feed_id is not None:
        clauses.append("a.feed_id = ?")
        params.append(feed_id)
    if is_primary_source is not None:
        clauses.append("a.is_primary_source = ?")
        params.append(1 if is_primary_source else 0)
    if source_kind is not None:
        clauses.append("a.source_kind = ?")
        params.append(source_kind)
    elif exclude_source_kind:
        clauses.append("COALESCE(a.source_kind, 'rss') != ?")
        params.append(exclude_source_kind)
    if author and author.strip():
        clauses.append("lower(COALESCE(a.author, '')) = ?")
        params.append(author.strip().lower())
    if starred_only:
        clauses.append("COALESCE(a.is_starred, 0) = 1")
    if query and query.strip():
        fts_expr = _build_article_fts_match(query)
        like = f"%{query.strip().lower()}%"
        if fts_expr:
            clauses.append(
                "(a.id IN (SELECT rowid FROM articles_fts WHERE articles_fts MATCH ?) "
                "OR lower(COALESCE(f.name, '')) LIKE ? OR lower(COALESCE(a.author, '')) LIKE ?)"
            )
            params.extend([fts_expr, like, like])
        else:
            clauses.append(
                "(lower(a.title) LIKE ? OR lower(COALESCE(f.name, '')) LIKE ? "
                "OR lower(COALESCE(a.author, '')) LIKE ? OR lower(COALESCE(a.summary, '')) LIKE ?)"
            )
            params.extend([like, like, like, like])

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db_session(db_path) as conn:
        row = conn.execute(
            f"""
            SELECT COUNT(*) AS cnt
            FROM articles a
            LEFT JOIN feeds f ON f.id = a.feed_id
            {where}
            """,
            params,
        ).fetchone()
        return int(row["cnt"]) if row else 0


def list_x_post_authors(db_path: Path = DB_PATH) -> list[str]:
    """Return distinct @handle authors present in stored X posts."""
    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT author FROM articles
            WHERE source_kind = 'x_post' AND author IS NOT NULL AND author != ''
            GROUP BY lower(author)
            ORDER BY COUNT(*) DESC, author ASC
            """
        ).fetchall()
        return [str(r[0]) for r in rows]


def get_article(article_id: int, db_path: Path = DB_PATH) -> Optional[dict[str, Any]]:
    """Fetch a single article with its feed metadata."""
    with db_session(db_path) as conn:
        row = conn.execute(
            """
            SELECT a.*, COALESCE(f.name, 'Unknown Outlet') AS feed_name,
                   COALESCE(f.category, '') AS feed_category
            FROM articles a
            LEFT JOIN feeds f ON f.id = a.feed_id
            WHERE a.id = ?
            """,
            (int(article_id),),
        ).fetchone()
        return dict(row) if row else None


def get_article_by_url(url: str, db_path: Path = DB_PATH) -> Optional[dict[str, Any]]:
    """Look up a stored article by URL (normalizing trailing slash & http/https)."""
    raw = (url or "").strip()
    if not raw:
        return None
    stripped = raw.rstrip("/")
    variants = {raw, stripped, stripped + "/"}
    if stripped.startswith("https://"):
        http_v = "http://" + stripped[8:]
        variants.update({http_v, http_v + "/"})
    elif stripped.startswith("http://"):
        https_v = "https://" + stripped[7:]
        variants.update({https_v, https_v + "/"})
    placeholders = ",".join("?" for _ in variants)
    with db_session(db_path) as conn:
        row = conn.execute(
            f"SELECT id, title, url FROM articles WHERE url IN ({placeholders}) OR external_id IN ({placeholders}) LIMIT 1",
            [*variants, *variants],
        ).fetchone()
        return dict(row) if row else None


def update_article_triage(article_id: int, triage_status: str, db_path: Path = DB_PATH) -> None:
    with db_session(db_path) as conn:
        conn.execute(
            "UPDATE articles SET triage_status = ? WHERE id = ?",
            (triage_status, article_id),
        )
    _invalidate_badge_cache(db_path)


def update_article_full_text(article_id: int, full_text: str, db_path: Path = DB_PATH) -> None:
    with db_session(db_path) as conn:
        conn.execute(
            "UPDATE articles SET full_text = ? WHERE id = ?",
            (full_text, int(article_id)),
        )


def bulk_update_article_triage(
    article_ids: list[int], triage_status: str, db_path: Path = DB_PATH
) -> int:
    """Update triage_status for a list of article IDs. Returns number of updated rows."""
    if not article_ids:
        return 0
    placeholders = ",".join("?" for _ in article_ids)
    with db_session(db_path) as conn:
        cur = conn.execute(
            f"UPDATE articles SET triage_status = ? WHERE id IN ({placeholders})",
            [triage_status, *[int(aid) for aid in article_ids]],
        )
        _invalidate_badge_cache(db_path)
        return int(cur.rowcount)


def get_articles_triage_snapshot(
    article_ids: list[int], db_path: Path = DB_PATH
) -> list[tuple[int, str]]:
    """Capture (article_id, current_triage_status) for undo support."""
    if not article_ids:
        return []
    placeholders = ",".join("?" for _ in article_ids)
    with db_session(db_path) as conn:
        rows = conn.execute(
            f"SELECT id, triage_status FROM articles WHERE id IN ({placeholders})",
            [int(aid) for aid in article_ids],
        ).fetchall()
        return [(int(r["id"]), str(r["triage_status"])) for r in rows]


def restore_articles_triage(
    snapshot: list[tuple[int, str]], db_path: Path = DB_PATH
) -> int:
    """Restore articles to their previous triage_status values from a snapshot."""
    if not snapshot:
        return 0
    with db_session(db_path) as conn:
        for aid, status in snapshot:
            conn.execute(
                "UPDATE articles SET triage_status = ? WHERE id = ?",
                (status, int(aid)),
            )
    _invalidate_badge_cache(db_path)
    return len(snapshot)


def mark_all_articles_triage(
    from_status: str,
    to_status: str,
    is_primary_source: Optional[int] = None,
    feed_id: Optional[int] = None,
    db_path: Path = DB_PATH,
) -> int:
    """Move all matching articles from one triage status to another."""
    snapshot = mark_all_articles_triage_with_snapshot(
        from_status=from_status,
        to_status=to_status,
        is_primary_source=is_primary_source,
        feed_id=feed_id,
        db_path=db_path,
    )
    return len(snapshot)


def mark_all_articles_triage_with_snapshot(
    from_status: str,
    to_status: str,
    is_primary_source: Optional[int] = None,
    feed_id: Optional[int] = None,
    source_kind: Optional[str] = None,
    exclude_source_kind: Optional[str] = "x_post",
    author: Optional[str] = None,
    db_path: Path = DB_PATH,
) -> list[tuple[int, str]]:
    """Move all matching articles from one triage status to another and return undo snapshot."""
    clauses = ["triage_status = ?"]
    select_params: list[Any] = [from_status]
    if is_primary_source is not None:
        clauses.append("is_primary_source = ?")
        select_params.append(1 if is_primary_source else 0)
    if feed_id is not None:
        clauses.append("feed_id = ?")
        select_params.append(int(feed_id))
    if source_kind is not None:
        clauses.append("source_kind = ?")
        select_params.append(source_kind)
    elif exclude_source_kind:
        clauses.append("COALESCE(source_kind, 'rss') != ?")
        select_params.append(exclude_source_kind)
    if author and author.strip():
        clauses.append("lower(COALESCE(author, '')) = ?")
        select_params.append(author.strip().lower())
    where = " AND ".join(clauses)
    with db_session(db_path) as conn:
        rows = conn.execute(
            f"SELECT id, triage_status FROM articles WHERE {where}", select_params
        ).fetchall()
        snapshot = [(int(r["id"]), str(r["triage_status"])) for r in rows]
        if snapshot:
            conn.execute(
                f"UPDATE articles SET triage_status = ? WHERE {where}",
                [to_status, *select_params],
            )
            _invalidate_badge_cache(db_path)
        return snapshot


def get_article_counts_by_triage(
    is_primary_source: Optional[int] = None,
    source_kind: Optional[str] = None,
    exclude_source_kind: Optional[str] = "x_post",
    db_path: Path = DB_PATH,
) -> dict[str, int]:
    counts = {"inbox": 0, "to_read": 0, "done": 0, "archived": 0}
    clauses: list[str] = []
    params: list[Any] = []
    if is_primary_source is not None:
        clauses.append("is_primary_source = ?")
        params.append(1 if is_primary_source else 0)
    if source_kind is not None:
        clauses.append("source_kind = ?")
        params.append(source_kind)
    elif exclude_source_kind:
        clauses.append("COALESCE(source_kind, 'rss') != ?")
        params.append(exclude_source_kind)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db_session(db_path) as conn:
        rows = conn.execute(
            f"SELECT triage_status, COUNT(*) AS cnt FROM articles {where} GROUP BY triage_status",
            params,
        ).fetchall()
        for row in rows:
            counts[row["triage_status"]] = int(row["cnt"])
    return counts


def get_sidebar_badge_counts(db_path: Path = DB_PATH) -> dict[str, int]:
    """Fast single-query unread & to_read counts for sidebar & dashboard indicators (cached in memory)."""
    cache_key = str(db_path)
    cached = _SIDEBAR_BADGE_CACHE.get(cache_key)
    if cached is not None:
        return dict(cached)
    res = {
        "news_unread": 0,
        "news_to_read": 0,
        "x_unread": 0,
        "x_to_read": 0,
        "total_unread": 0,
        "total_to_read": 0,
    }
    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT COALESCE(source_kind, 'rss') AS sk, triage_status, COUNT(*) AS cnt
            FROM articles
            WHERE triage_status IN ('inbox', 'to_read')
            GROUP BY sk, triage_status
            """
        ).fetchall()
    for r in rows:
        sk = str(r["sk"])
        st = str(r["triage_status"])
        cnt = int(r["cnt"])
        if sk == "x_post":
            if st == "inbox":
                res["x_unread"] += cnt
            elif st == "to_read":
                res["x_to_read"] += cnt
        else:
            if st == "inbox":
                res["news_unread"] += cnt
            elif st == "to_read":
                res["news_to_read"] += cnt
    res["total_unread"] = res["news_unread"] + res["x_unread"]
    res["total_to_read"] = res["news_to_read"] + res["x_to_read"]
    _SIDEBAR_BADGE_CACHE[cache_key] = dict(res)
    return res


# ---------------------------------------------------------------------------
# Notes
# ---------------------------------------------------------------------------

def create_note(
    title: str,
    body: str,
    event_date: str,
    category: str,
    source_url: Optional[str] = None,
    access_tier: str = "Public",
    linked_article_id: Optional[int] = None,
    entity_ids: Optional[list[int]] = None,
    db_path: Path = DB_PATH,
) -> int:
    clean_title = title.strip()
    clean_body = body.strip()
    if not clean_title or not clean_body:
        raise ValueError("Note title and body are required.")

    with db_session(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO notes (
                title, body, event_date, category, source_url, access_tier, linked_article_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_title,
                clean_body,
                event_date.strip(),
                category,
                (source_url or "").strip() or None,
                access_tier,
                linked_article_id,
            ),
        )
        note_id = int(cur.lastrowid)
        for eid in entity_ids or []:
            conn.execute(
                "INSERT OR IGNORE INTO note_entities (note_id, entity_id) VALUES (?, ?)",
                (note_id, int(eid)),
            )
        return note_id


def update_note(
    note_id: int,
    title: str,
    body: str,
    event_date: str,
    category: str,
    source_url: Optional[str] = None,
    access_tier: str = "Public",
    entity_ids: Optional[list[int]] = None,
    db_path: Path = DB_PATH,
) -> None:
    clean_title = title.strip()
    clean_body = body.strip()
    if not clean_title or not clean_body:
        raise ValueError("Note title and body are required.")

    with db_session(db_path) as conn:
        conn.execute(
            """
            UPDATE notes
            SET title = ?, body = ?, event_date = ?, category = ?, source_url = ?, access_tier = ?
            WHERE id = ?
            """,
            (
                clean_title,
                clean_body,
                event_date.strip(),
                category,
                (source_url or "").strip() or None,
                access_tier,
                note_id,
            ),
        )
        if entity_ids is not None:
            conn.execute("DELETE FROM note_entities WHERE note_id = ?", (note_id,))
            for eid in entity_ids:
                conn.execute(
                    "INSERT OR IGNORE INTO note_entities (note_id, entity_id) VALUES (?, ?)",
                    (note_id, int(eid)),
                )


def delete_note(note_id: int, db_path: Path = DB_PATH) -> None:
    with db_session(db_path) as conn:
        conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))


def get_note(note_id: int, db_path: Path = DB_PATH) -> Optional[dict[str, Any]]:
    with db_session(db_path) as conn:
        row = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
        if not row:
            return None
        note = dict(row)
        ent_rows = conn.execute(
            """
            SELECT e.id, e.name, e.entity_type
            FROM entities e
            JOIN note_entities ne ON ne.entity_id = e.id
            WHERE ne.note_id = ?
            ORDER BY e.name COLLATE NOCASE ASC
            """,
            (note_id,),
        ).fetchall()
        note["entities"] = _rows_to_dicts(ent_rows)
        return note


def list_note_files(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    """Return all Intel Files (id, title, event_date, entity_ids) sorted alphabetically by title."""
    with db_session(db_path) as conn:
        rows = conn.execute(
            "SELECT id, title, event_date, category FROM notes ORDER BY title COLLATE NOCASE ASC"
        ).fetchall()
        links = conn.execute("SELECT note_id, entity_id FROM note_entities").fetchall()
    tags_by_note: dict[int, list[int]] = {}
    for link in links:
        tags_by_note.setdefault(int(link["note_id"]), []).append(int(link["entity_id"]))
    result = []
    for r in rows:
        d = dict(r)
        d["entity_ids"] = tags_by_note.get(int(r["id"]), [])
        result.append(d)
    return result


def find_default_file_for_tags(
    tag_ids: list[int], db_path: Path = DB_PATH
) -> Optional[int]:
    """Pick the best matching existing Intel File for a list of tag IDs (preferring company/program/vehicle matches)."""
    if not tag_ids:
        return None
    files = list_note_files(db_path=db_path)
    if not files:
        return None

    with db_session(db_path) as conn:
        placeholders = ",".join("?" for _ in tag_ids)
        ent_rows = conn.execute(
            f"SELECT id, name, entity_type FROM entities WHERE id IN ({placeholders})",
            [int(tid) for tid in tag_ids],
        ).fetchall()

    # Weight specific tags (company/program/vehicle/agency) higher than broad region tags ('other')
    tag_info = {int(r["id"]): (str(r["name"]).lower(), str(r["entity_type"])) for r in ent_rows}

    best_id: Optional[int] = None
    best_score = 0
    for f in files:
        title_low = f["title"].lower()
        file_tags = set(f["entity_ids"])
        score = 0
        for tid, (tname, etype) in tag_info.items():
            if etype == "other":
                continue  # Ignore broad region tags like USA/Europe/China when picking a specific file
            if title_low.startswith(tname):
                score += 10
            elif tname in title_low:
                score += 6
            if tid in file_tags:
                score += 3
        if score > best_score:
            best_score = score
            best_id = int(f["id"])

    return best_id if best_score >= 3 else None


def append_to_note_file(
    note_id: int,
    entry_title: str,
    entry_body: str,
    event_date: str,
    source_url: Optional[str] = None,
    extra_entity_ids: Optional[list[int]] = None,
    db_path: Path = DB_PATH,
) -> None:
    """Append a dated Markdown entry to an existing Intel File and merge any new tags."""
    clean_body = entry_body.strip()
    if not clean_body:
        raise ValueError("Note text is required.")
    clean_title = (entry_title or "").strip()
    clean_date = (event_date or "").strip()

    header = f"### {clean_date} — {clean_title}" if clean_title else f"### {clean_date}"
    parts = [header, clean_body]
    if source_url and source_url.strip():
        url_str = source_url.strip()
        parts.append(f"*Source: [{url_str}]({url_str})*" if url_str.startswith(("http://", "https://")) else f"*Source: {url_str}*")
    addition = "\n\n".join(parts)

    with db_session(db_path) as conn:
        row = conn.execute("SELECT body, event_date FROM notes WHERE id = ?", (int(note_id),)).fetchone()
        if not row:
            raise ValueError("Target Intel File not found.")
        existing_body = (row["body"] or "").rstrip()
        merged_body = f"{existing_body}\n\n---\n\n{addition}" if existing_body else addition
        new_date = max(str(row["event_date"] or ""), clean_date) if clean_date else row["event_date"]
        conn.execute(
            "UPDATE notes SET body = ?, event_date = ? WHERE id = ?",
            (merged_body, new_date, int(note_id)),
        )
        for eid in extra_entity_ids or []:
            conn.execute(
                "INSERT OR IGNORE INTO note_entities (note_id, entity_id) VALUES (?, ?)",
                (int(note_id), int(eid)),
            )


# ---------------------------------------------------------------------------
# Combined Intel Log FTS5 Search & Timeline
# ---------------------------------------------------------------------------

def search_intel_log(
    query: str = "",
    item_type: str = "all",
    entity_id: Optional[int] = None,
    entity_ids: Optional[list[int]] = None,
    category: Optional[str] = None,
    access_tier: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    limit: int = 120,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    """Search across notes (notes_fts) and articles (articles_fts) and return a chronological timeline."""
    fts_expr = build_fts_query(query)
    items: list[dict[str, Any]] = []

    selected_tag_ids: list[int] = []
    if entity_ids:
        selected_tag_ids = [int(eid) for eid in entity_ids]
    elif entity_id is not None:
        selected_tag_ids = [int(entity_id)]

    with db_session(db_path) as conn:
        # 1. Notes
        if item_type in ("all", "notes"):
            note_joins: list[str] = []
            note_where: list[str] = []
            note_params: list[Any] = []

            if fts_expr:
                note_joins.append("JOIN notes_fts ON notes_fts.rowid = n.id")
                note_where.append("notes_fts MATCH ?")
                note_params.append(fts_expr)
            for idx, tid in enumerate(selected_tag_ids):
                alias = f"ne_f{idx}"
                note_joins.append(f"JOIN note_entities {alias} ON {alias}.note_id = n.id")
                note_where.append(f"{alias}.entity_id = ?")
                note_params.append(tid)
            if category:
                note_where.append("n.category = ?")
                note_params.append(category)
            if access_tier:
                note_where.append("n.access_tier = ?")
                note_params.append(access_tier)
            if date_from:
                note_where.append("n.event_date >= ?")
                note_params.append(date_from)
            if date_to:
                note_where.append("n.event_date <= ?")
                note_params.append(date_to)

            where_sql = f"WHERE {' AND '.join(note_where)}" if note_where else ""
            join_sql = " ".join(note_joins)
            note_params.append(limit)
            rows = conn.execute(
                f"""
                SELECT n.*
                FROM notes n
                {join_sql}
                {where_sql}
                ORDER BY n.event_date DESC, n.recorded_at DESC
                LIMIT ?
                """,
                note_params,
            ).fetchall()

            note_ids = [r["id"] for r in rows]
            entities_by_note: dict[int, list[dict[str, Any]]] = {nid: [] for nid in note_ids}
            if note_ids:
                placeholders = ",".join("?" for _ in note_ids)
                ent_rows = conn.execute(
                    f"""
                    SELECT ne.note_id, e.id, e.name, e.entity_type
                    FROM note_entities ne
                    JOIN entities e ON e.id = ne.entity_id
                    WHERE ne.note_id IN ({placeholders})
                    ORDER BY e.name COLLATE NOCASE ASC
                    """,
                    note_ids,
                ).fetchall()
                for er in ent_rows:
                    entities_by_note[er["note_id"]].append(
                        {"id": er["id"], "name": er["name"], "entity_type": er["entity_type"]}
                    )

            for r in rows:
                d = dict(r)
                d["item_type"] = "note"
                d["entities"] = entities_by_note.get(r["id"], [])
                d["sort_date"] = f"{d['event_date']}T23:59:59"
                items.append(d)

        # 2. Articles (skipped when note-only filters like category or access_tier are active)
        include_articles = item_type in ("all", "articles") and not category and not access_tier
        if include_articles:
            art_joins: list[str] = ["LEFT JOIN feeds f ON f.id = a.feed_id"]
            art_where: list[str] = []
            art_params: list[Any] = []

            if fts_expr:
                art_joins.append("JOIN articles_fts ON articles_fts.rowid = a.id")
                art_where.append("articles_fts MATCH ?")
                art_params.append(fts_expr)
            if entity_id is not None:
                art_joins.append("JOIN article_entities ae_filter ON ae_filter.article_id = a.id")
                art_where.append("ae_filter.entity_id = ?")
                art_params.append(int(entity_id))
            if date_from:
                art_where.append("substr(a.published_at, 1, 10) >= ?")
                art_params.append(date_from)
            if date_to:
                art_where.append("substr(a.published_at, 1, 10) <= ?")
                art_params.append(date_to)

            where_sql = f"WHERE {' AND '.join(art_where)}" if art_where else ""
            join_sql = " ".join(art_joins)
            art_params.append(limit)
            rows = conn.execute(
                f"""
                SELECT a.*, COALESCE(f.name, 'Unknown Outlet') AS feed_name,
                       COALESCE(f.category, '') AS feed_category
                FROM articles a
                {join_sql}
                {where_sql}
                ORDER BY a.published_at DESC, a.id DESC
                LIMIT ?
                """,
                art_params,
            ).fetchall()

            for r in rows:
                d = dict(r)
                d["item_type"] = "article"
                d["entities"] = []
                d["sort_date"] = d["published_at"] or ""
                items.append(d)

    items.sort(key=lambda item: item["sort_date"], reverse=True)
    return items[:limit]


# ---------------------------------------------------------------------------
# Launches (Launch Library 2 cache)
# ---------------------------------------------------------------------------

def upsert_launches(launches: list[dict[str, Any]], db_path: Path = DB_PATH) -> int:
    """Upsert launch records fetched from LL2 v2.3.0."""
    if not launches:
        return 0
    with db_session(db_path) as conn:
        for launch in launches:
            conn.execute(
                """
                INSERT INTO launches (
                    ll2_id, name, net, status_name, provider_name, vehicle_name,
                    pad_name, location_name, mission_description, webcast_url, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                ON CONFLICT(ll2_id) DO UPDATE SET
                    name = excluded.name,
                    net = excluded.net,
                    status_name = excluded.status_name,
                    provider_name = excluded.provider_name,
                    vehicle_name = excluded.vehicle_name,
                    pad_name = excluded.pad_name,
                    location_name = excluded.location_name,
                    mission_description = excluded.mission_description,
                    webcast_url = excluded.webcast_url,
                    updated_at = datetime('now')
                """,
                (
                    launch["ll2_id"],
                    launch["name"],
                    launch["net"],
                    launch.get("status_name"),
                    launch.get("provider_name"),
                    launch.get("vehicle_name"),
                    launch.get("pad_name"),
                    launch.get("location_name"),
                    launch.get("mission_description"),
                    launch.get("webcast_url"),
                ),
            )
    return len(launches)


def list_upcoming_launches(limit: int = 20, db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM launches
            WHERE net >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-12 hours')
            ORDER BY net ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return _rows_to_dicts(rows)


def list_past_launches(limit: int = 100, db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    """Return cached recent past launches (LL2 previous + elapsed upcoming), newest first."""
    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM launches
            WHERE net < strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
            ORDER BY net DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return _rows_to_dicts(rows)


def toggle_article_star(article_id: int, db_path: Path = DB_PATH) -> bool:
    """Toggle is_starred on an article and return the new boolean state."""
    with db_session(db_path) as conn:
        row = conn.execute(
            "SELECT COALESCE(is_starred, 0) AS s FROM articles WHERE id = ?",
            (int(article_id),),
        ).fetchone()
        if not row:
            return False
        new_val = 0 if int(row["s"]) else 1
        conn.execute(
            "UPDATE articles SET is_starred = ? WHERE id = ?",
            (new_val, int(article_id)),
        )
        return bool(new_val)


def toggle_launch_star(ll2_id: str, db_path: Path = DB_PATH) -> bool:
    """Toggle is_starred on a launch and return the new boolean state."""
    with db_session(db_path) as conn:
        row = conn.execute(
            "SELECT COALESCE(is_starred, 0) AS s FROM launches WHERE ll2_id = ?",
            (str(ll2_id),),
        ).fetchone()
        if not row:
            return False
        new_val = 0 if int(row["s"]) else 1
        conn.execute(
            "UPDATE launches SET is_starred = ? WHERE ll2_id = ?",
            (new_val, str(ll2_id)),
        )
        return bool(new_val)


# ---------------------------------------------------------------------------
# CSV Export
# ---------------------------------------------------------------------------

def export_notes_csv_bytes(db_path: Path = DB_PATH) -> bytes:
    """Export all notes (with linked entity names) as UTF-8 CSV bytes."""
    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT n.id, n.event_date, n.recorded_at, n.title, n.category,
                   n.access_tier, n.source_url, n.linked_article_id, n.body,
                   COALESCE(GROUP_CONCAT(e.name, '; '), '') AS entities
            FROM notes n
            LEFT JOIN note_entities ne ON ne.note_id = n.id
            LEFT JOIN entities e ON e.id = ne.entity_id
            GROUP BY n.id
            ORDER BY n.event_date DESC, n.id DESC
            """
        ).fetchall()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "id", "event_date", "recorded_at", "title", "category",
        "access_tier", "entities", "source_url", "linked_article_id", "body",
    ])
    for r in rows:
        writer.writerow([
            r["id"], r["event_date"], r["recorded_at"], r["title"], r["category"],
            r["access_tier"], r["entities"], r["source_url"] or "",
            r["linked_article_id"] or "", r["body"],
        ])
    return buf.getvalue().encode("utf-8-sig")


def export_articles_csv_bytes(db_path: Path = DB_PATH) -> bytes:
    """Export all articles as UTF-8 CSV bytes."""
    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT a.id, a.published_at, a.fetched_at, COALESCE(f.name, '') AS feed_name,
                   a.title, a.url, a.author, a.source_kind, a.is_primary_source,
                   a.triage_status, a.summary
            FROM articles a
            LEFT JOIN feeds f ON f.id = a.feed_id
            ORDER BY a.published_at DESC, a.id DESC
            """
        ).fetchall()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "id", "published_at", "fetched_at", "feed_name", "title", "url",
        "author", "source_kind", "is_primary_source", "triage_status", "summary",
    ])
    for r in rows:
        writer.writerow([
            r["id"], r["published_at"], r["fetched_at"], r["feed_name"],
            r["title"], r["url"], r["author"] or "", r["source_kind"],
            r["is_primary_source"], r["triage_status"], r["summary"] or "",
        ])
    return buf.getvalue().encode("utf-8-sig")


# ---------------------------------------------------------------------------
# Phase 2: Numeric Setting Counters (e.g., X API calls & credits)
# ---------------------------------------------------------------------------

def increment_setting_int(key: str, delta: int = 1, db_path: Path = DB_PATH) -> int:
    with db_session(db_path) as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        current = int(row["value"]) if (row and str(row["value"]).lstrip("-").isdigit()) else 0
        new_val = current + int(delta)
        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (key, str(new_val)),
        )
        _SETTINGS_CACHE[(str(db_path), key)] = str(new_val)
        return new_val


# ---------------------------------------------------------------------------
# Phase 2: Rocket Development Milestones
# ---------------------------------------------------------------------------

def list_milestone_templates(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with db_session(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM milestone_templates ORDER BY sort_order ASC, id ASC"
        ).fetchall()
        return _rows_to_dicts(rows)


def get_vehicle_milestones_map(
    entity_ids: Optional[list[int]] = None, db_path: Path = DB_PATH
) -> dict[tuple[int, int], dict[str, Any]]:
    """Return {(entity_id, template_id): milestone_dict}."""
    clauses: list[str] = []
    params: list[Any] = []
    if entity_ids:
        placeholders = ",".join("?" for _ in entity_ids)
        clauses.append(f"entity_id IN ({placeholders})")
        params.extend(int(eid) for eid in entity_ids)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db_session(db_path) as conn:
        rows = conn.execute(f"SELECT * FROM vehicle_milestones {where}", params).fetchall()
        return {(int(r["entity_id"]), int(r["template_id"])): dict(r) for r in rows}


def upsert_vehicle_milestone(
    entity_id: int,
    template_id: int,
    status: str = "pending",
    achieved_date: Optional[str] = None,
    proof_url: Optional[str] = None,
    notes: Optional[str] = None,
    db_path: Path = DB_PATH,
) -> None:
    with db_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO vehicle_milestones (entity_id, template_id, status, achieved_date, proof_url, notes)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(entity_id, template_id) DO UPDATE SET
                status = excluded.status,
                achieved_date = excluded.achieved_date,
                proof_url = excluded.proof_url,
                notes = excluded.notes
            """,
            (
                int(entity_id),
                int(template_id),
                status,
                (achieved_date or "").strip() or None,
                (proof_url or "").strip() or None,
                (notes or "").strip() or None,
            ),
        )


# ---------------------------------------------------------------------------
# Phase 2: Cost/kg Launch Economics Database
# ---------------------------------------------------------------------------

def list_vehicle_economics(
    provider: Optional[str] = None,
    reusable: Optional[str] = None,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if provider:
        clauses.append("provider = ?")
        params.append(provider)
    if reusable:
        clauses.append("reusable = ?")
        params.append(reusable)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db_session(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM vehicle_economics
            {where}
            ORDER BY CASE WHEN cost_per_kg_leo IS NULL THEN 1 ELSE 0 END, cost_per_kg_leo ASC
            """,
            params,
        ).fetchall()
        return _rows_to_dicts(rows)


def create_vehicle_economics(
    vehicle_name: str,
    provider: str,
    payload_leo_kg: Optional[float] = None,
    payload_gto_kg: Optional[float] = None,
    launch_price_usd_m: Optional[float] = None,
    reusable: Optional[str] = None,
    notes: Optional[str] = None,
    entity_id: Optional[int] = None,
    db_path: Path = DB_PATH,
) -> int:
    clean_v = vehicle_name.strip()
    clean_p = provider.strip()
    if not clean_v or not clean_p:
        raise ValueError("Vehicle name and provider are required.")
    with db_session(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO vehicle_economics (
                entity_id, vehicle_name, provider, payload_leo_kg, payload_gto_kg,
                launch_price_usd_m, reusable, notes, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
            """,
            (
                entity_id,
                clean_v,
                clean_p,
                payload_leo_kg,
                payload_gto_kg,
                launch_price_usd_m,
                (reusable or "").strip() or None,
                (notes or "").strip() or None,
            ),
        )
        return int(cur.lastrowid)


def update_vehicle_economics(
    econ_id: int,
    vehicle_name: str,
    provider: str,
    payload_leo_kg: Optional[float] = None,
    payload_gto_kg: Optional[float] = None,
    launch_price_usd_m: Optional[float] = None,
    reusable: Optional[str] = None,
    notes: Optional[str] = None,
    db_path: Path = DB_PATH,
) -> None:
    clean_v = vehicle_name.strip()
    clean_p = provider.strip()
    if not clean_v or not clean_p:
        raise ValueError("Vehicle name and provider are required.")
    with db_session(db_path) as conn:
        conn.execute(
            """
            UPDATE vehicle_economics
            SET vehicle_name = ?, provider = ?, payload_leo_kg = ?, payload_gto_kg = ?,
                launch_price_usd_m = ?, reusable = ?, notes = ?, updated_at = datetime('now')
            WHERE id = ?
            """,
            (
                clean_v,
                clean_p,
                payload_leo_kg,
                payload_gto_kg,
                launch_price_usd_m,
                (reusable or "").strip() or None,
                (notes or "").strip() or None,
                int(econ_id),
            ),
        )


def delete_vehicle_economics(econ_id: int, db_path: Path = DB_PATH) -> None:
    with db_session(db_path) as conn:
        conn.execute("DELETE FROM vehicle_economics WHERE id = ?", (int(econ_id),))


# ---------------------------------------------------------------------------
# Phase 2: GCAT Historical Catalog & Megaconstellations
# ---------------------------------------------------------------------------

def replace_gcat_objects(records: list[tuple], db_path: Path = DB_PATH) -> int:
    """Bulk replace gcat_objects from parsed TSV tuples."""
    if not records:
        return 0
    with db_session(db_path) as conn:
        conn.execute("DELETE FROM gcat_objects")
        conn.executemany(
            """
            INSERT OR REPLACE INTO gcat_objects (
                jcat, launch_tag, launch_date, launch_year, name, owner, state,
                launch_vehicle, object_type, orbit_class, status, mass_kg, constellation
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            records,
        )
    _GCAT_FILTER_OPTIONS_CACHE.pop(str(db_path), None)
    _bump_stats_data_version()
    return len(records)


def count_gcat_objects(db_path: Path = DB_PATH) -> int:
    with db_session(db_path) as conn:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM gcat_objects").fetchone()
        return int(row["cnt"]) if row else 0


def get_gcat_analytics(
    year_from: int = 2000,
    year_to: int = 2030,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Compute aggregated GCAT statistics for offline ECharts views."""
    with db_session(db_path) as conn:
        total = int(conn.execute("SELECT COUNT(*) FROM gcat_objects").fetchone()[0])

        by_year = _rows_to_dicts(
            conn.execute(
                """
                SELECT launch_year AS year, COUNT(*) AS objects,
                       ROUND(COALESCE(SUM(mass_kg), 0) / 1000.0, 2) AS mass_tonnes
                FROM gcat_objects
                WHERE launch_year BETWEEN ? AND ?
                GROUP BY launch_year
                ORDER BY launch_year ASC
                """,
                (year_from, year_to),
            ).fetchall()
        )

        by_state = _rows_to_dicts(
            conn.execute(
                """
                SELECT COALESCE(NULLIF(state, ''), 'Unknown') AS state, COUNT(*) AS objects
                FROM gcat_objects
                WHERE launch_year BETWEEN ? AND ?
                GROUP BY state
                ORDER BY objects DESC
                LIMIT 12
                """,
                (year_from, year_to),
            ).fetchall()
        )

        by_owner = _rows_to_dicts(
            conn.execute(
                """
                SELECT COALESCE(NULLIF(owner, ''), 'Unknown') AS owner, COUNT(*) AS objects
                FROM gcat_objects
                WHERE launch_year BETWEEN ? AND ?
                GROUP BY owner
                ORDER BY objects DESC
                LIMIT 12
                """,
                (year_from, year_to),
            ).fetchall()
        )

        constellations = _rows_to_dicts(
            conn.execute(
                """
                SELECT constellation,
                       COUNT(*) AS total_launched,
                       SUM(CASE WHEN status IN ('O', 'AO', 'AR', 'R') OR status LIKE 'O%' THEN 1 ELSE 0 END) AS active_count
                FROM gcat_objects
                WHERE constellation IS NOT NULL AND constellation != ''
                GROUP BY constellation
                ORDER BY active_count DESC, total_launched DESC
                """
            ).fetchall()
        )

        constellation_trend = _rows_to_dicts(
            conn.execute(
                """
                SELECT launch_year AS year, constellation, COUNT(*) AS count
                FROM gcat_objects
                WHERE constellation IN ('Starlink', 'Kuiper', 'Qianfan', 'Guowang', 'OneWeb')
                  AND launch_year >= 2018
                GROUP BY launch_year, constellation
                ORDER BY launch_year ASC
                """
            ).fetchall()
        )

    return {
        "total": total,
        "by_year": by_year,
        "by_state": by_state,
        "by_owner": by_owner,
        "constellations": constellations,
        "constellation_trend": constellation_trend,
    }


AGENCY_GROUPS: dict[str, tuple[str, ...]] = {
    "NASA": (
        "NASA Goddard",
        "NASA Space Shuttle",
        "NASA Glenn",
        "NASA Marshall",
        "NASA Langley",
    ),
    "US Military": (
        "US Air Force",
        "US Space Force",
        "10ADS",
        "3SLS/AFSMC",
        "RSLP",
        "ABMA",
        "NRL",
        "2SLS/AFSMC",
        "AFSC",
        "AFSSD2",
        "S4300",
        "AFSPC",
        "MSC/AFSSD",
        "4SLS/AFSMC",
        "NOTS",
        "AFORS/SAND",
        "MICOM/WRE",
        "S394I",
    ),
    "China Aerospace (CASC)": (
        "China Aerospace (CALT)",
        "China Aerospace (SAST)",
        "CGWIC/CALT",
        "CGWIC/SAST",
        "China Rocket",
    ),
    "Northrop Grumman (All)": (
        "Northrop Grumman",
        "Orbital Sciences",
        "OATKC",
        "NGISD",
        "NGISC",
    ),
    "United Launch Alliance (All)": (
        "United Launch Alliance",
        "ULAD",
    ),
    "JAXA (All)": (
        "Japan Aerospace Exploration Agency",
        "Japan Space Agency (NASDA)",
        "Japan Space Science (ISAS)",
    ),
    "Russian Military Space Forces": (
        "Russian Aerospace Forces",
        "Russian Space Forces",
        "Russian Aerospace Defence Forces",
        "Russian Strategic Rocket Forces",
        "KTRAS/RVSNR",
        "VMFR",
    ),
}

AGENCY_TO_GROUP: dict[str, str] = {
    member: group_name
    for group_name, members in AGENCY_GROUPS.items()
    for member in members
}


def expand_agency_filter(name: str) -> list[str]:
    """Expand a grouped agency name (e.g. 'NASA', 'US Military') into its constituent DB agency values."""
    if name in AGENCY_GROUPS:
        return list(AGENCY_GROUPS[name])
    return [name]


def _sql_agency_group_case(col: str, only_groups: Optional[list[str]] = None) -> str:
    """Build a SQL CASE expression collapsing agency members into their parent group."""
    groups_to_use = (
        {g: AGENCY_GROUPS[g] for g in only_groups if g in AGENCY_GROUPS}
        if only_groups is not None
        else AGENCY_GROUPS
    )
    if not groups_to_use:
        return f"COALESCE(NULLIF({col}, ''), 'Unknown')"
    when_parts: list[str] = []
    for grp, members in groups_to_use.items():
        escaped_members = ", ".join("'" + m.replace("'", "''") + "'" for m in members)
        escaped_grp = grp.replace("'", "''")
        when_parts.append(f"WHEN {col} IN ({escaped_members}) THEN '{escaped_grp}'")
    return f"CASE {' '.join(when_parts)} ELSE COALESCE(NULLIF({col}, ''), 'Unknown') END"


def get_gcat_filter_options(db_path: Path = DB_PATH) -> dict[str, list[str]]:
    """Return distinct filter options across cached GCAT objects and launch_history (cached in memory)."""
    cache_key = str(db_path)
    cached = _GCAT_FILTER_OPTIONS_CACHE.get(cache_key)
    if cached is not None:
        return {k: list(v) for k, v in cached.items()}

    with db_session(db_path) as conn:
        lh_states = [
            r[0]
            for r in conn.execute(
                "SELECT lv_state FROM launch_history WHERE lv_state IS NOT NULL AND lv_state != '' "
                "GROUP BY lv_state ORDER BY COUNT(*) DESC"
            ).fetchall()
        ]
        gcat_states = [
            r[0]
            for r in conn.execute(
                "SELECT state FROM gcat_objects WHERE state IS NOT NULL AND state != '' "
                "GROUP BY state ORDER BY COUNT(*) DESC"
            ).fetchall()
        ]
        states = list(dict.fromkeys(lh_states + gcat_states))
        owners = [
            r[0]
            for r in conn.execute(
                "SELECT owner FROM gcat_objects WHERE owner IS NOT NULL AND owner != '' "
                "GROUP BY owner ORDER BY COUNT(*) DESC LIMIT 120"
            ).fetchall()
        ]
        constellations = [
            r[0]
            for r in conn.execute(
                "SELECT constellation FROM gcat_objects WHERE constellation IS NOT NULL AND constellation != '' "
                "GROUP BY constellation ORDER BY COUNT(*) DESC"
            ).fetchall()
        ]
        orbits = [
            r[0]
            for r in conn.execute(
                "SELECT orbit_class FROM gcat_objects WHERE orbit_class IS NOT NULL AND orbit_class != '' "
                "GROUP BY orbit_class ORDER BY COUNT(*) DESC LIMIT 40"
            ).fetchall()
        ]
        vehicles = [
            r[0]
            for r in conn.execute(
                "SELECT lv_type FROM launch_history WHERE lv_type IS NOT NULL AND lv_type != '' "
                "GROUP BY lv_type ORDER BY COUNT(*) DESC"
            ).fetchall()
        ]
        raw_agencies = [
            r[0]
            for r in conn.execute(
                "SELECT agency FROM launch_history WHERE agency IS NOT NULL AND agency != '' "
                "GROUP BY agency ORDER BY COUNT(*) DESC"
            ).fetchall()
        ]
    # Place grouped buckets (NASA, US Military, CASC, etc.) at the top for quick selection
    agencies = list(AGENCY_GROUPS.keys()) + [a for a in raw_agencies if a not in AGENCY_GROUPS]
    result = {
        "states": states,
        "owners": owners,
        "constellations": constellations,
        "orbits": orbits,
        "vehicles": vehicles,
        "agencies": agencies,
    }
    _GCAT_FILTER_OPTIONS_CACHE[cache_key] = result
    return {k: list(v) for k, v in result.items()}


def get_launch_entities_by_country(
    db_path: Path = DB_PATH,
) -> dict[str, dict[str, list[str]]]:
    """Return {'agencies': {country: [agencies...]}, 'vehicles': {country: [vehicles...]}} sorted by launch count."""
    cache_key = str(db_path)
    cached = _COUNTRY_ENTITIES_CACHE.get(cache_key)
    if cached is not None:
        return cached

    agencies_by_c: dict[str, list[str]] = {}
    vehicles_by_c: dict[str, list[str]] = {}
    with db_session(db_path) as conn:
        for state, agency in conn.execute(
            """
            SELECT lv_state, agency
            FROM launch_history
            WHERE lv_state IS NOT NULL AND lv_state != ''
              AND agency IS NOT NULL AND agency != ''
            GROUP BY lv_state, agency
            ORDER BY lv_state ASC, COUNT(*) DESC
            """
        ).fetchall():
            st_key = str(state)
            ag_name = AGENCY_TO_GROUP.get(str(agency), str(agency))
            bucket = agencies_by_c.setdefault(st_key, [])
            if ag_name not in bucket:
                bucket.append(ag_name)

        for state, lv in conn.execute(
            """
            SELECT lv_state, lv_type
            FROM launch_history
            WHERE lv_state IS NOT NULL AND lv_state != ''
              AND lv_type IS NOT NULL AND lv_type != ''
              AND lv_type != 'HASTE'
            GROUP BY lv_state, lv_type
            ORDER BY lv_state ASC, COUNT(*) DESC
            """
        ).fetchall():
            vehicles_by_c.setdefault(str(state), []).append(str(lv))

    res = {"agencies": agencies_by_c, "vehicles": vehicles_by_c}
    _COUNTRY_ENTITIES_CACHE[cache_key] = res
    return res


def _apply_cumulative(values: list[Optional[float | int]]) -> list[Optional[float | int]]:
    running: float = 0
    out: list[Optional[float | int]] = []
    non_none = [v for v in values if v is not None]
    all_int = all(isinstance(v, int) for v in non_none)
    for v in values:
        if v is None:
            out.append(None)
            continue
        running += v
        out.append(int(running) if all_int else round(running, 2))
    return out


def _uses_launch_history(cfg: dict[str, Any], db_path: Path) -> bool:
    """Decide whether a Statistics query should run against exact launch_history or gcat_objects."""
    met = cfg.get("metric") or "distinct_launches"
    dim = cfg.get("dimension") or "year"
    cmp_by = cfg.get("compare_by") or "none"

    if met not in ("distinct_launches", "launch_failures"):
        return False
    # For rocket launches, year/vehicle/agency/owner/state all run on exact launch_history
    if dim in ("constellation", "orbit_class", "status"):
        return False
    if cmp_by in ("constellation", "orbit_class"):
        return False
    if (cfg.get("filter_constellation") or "all") != "all":
        return False
    if (cfg.get("filter_orbit") or "all") != "all":
        return False

    return get_launch_history_count(db_path=db_path) > 0


def _normalize_filter_vehicles(fv: Any) -> list[str]:
    """Normalize filter_vehicle ('all', 'Falcon 9', or ['CZ-2C', 'CZ-2D']) into a list of vehicle names."""
    if not fv or fv == "all":
        return []
    if isinstance(fv, (list, tuple, set)):
        return [str(v).strip() for v in fv if str(v).strip() and str(v).strip() != "all"]
    s = str(fv).strip()
    return [] if (not s or s == "all") else [s]


def query_statistics_series(cfg: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    """Unified single-series & multi-series Statistics query engine (launch_history + gcat_objects)."""
    raw_dim_key = cfg.get("dimension") or "year"
    is_relative_time = raw_dim_key == "years_since_first"
    dim_key = "year" if is_relative_time else raw_dim_key
    met_key = cfg.get("metric") or "distinct_launches"
    cmp_by = cfg.get("compare_by") or "none"
    cmp_vals = [str(v) for v in (cfg.get("compare_values") or []) if str(v).strip()]
    # Rocket launches are always counted under the rocket operator, never the payload owner
    if met_key in ("distinct_launches", "launch_failures"):
        if dim_key == "owner":
            dim_key = "agency"
        if cmp_by == "owner":
            cmp_by = "agency"
    # Cumulative sum only makes sense on time axes (year / years_since_first)
    cumulative = bool(cfg.get("cumulative")) and (dim_key == "year")
    use_lh = _uses_launch_history(cfg, db_path)

    if use_lh:
        table = "launch_history"
        dim_map = {
            "year": "CAST(launch_year AS TEXT)",
            "launch_vehicle": "COALESCE(NULLIF(lv_type, ''), 'Unknown')",
            "agency": _sql_agency_group_case("agency"),
            "state": "COALESCE(NULLIF(lv_state, ''), 'Unknown')",
            "launch_site": "COALESCE(NULLIF(launch_site, ''), 'Unknown')",
            "outcome": "COALESCE(NULLIF(outcome, ''), 'Unknown')",
        }
        cmp_col_map = {
            "launch_vehicle": "lv_type",
            "agency": "agency",
            "state": "lv_state",
            "launch_site": "launch_site",
            "outcome": "outcome",
        }
        met_expr = (
            "SUM(CASE WHEN outcome = 'Failure' THEN 1 ELSE 0 END)"
            if met_key == "launch_failures"
            else "COUNT(*)"
        )
    else:
        table = "gcat_objects"
        dim_map = {
            "year": "CAST(launch_year AS TEXT)",
            "state": "COALESCE(NULLIF(state, ''), 'Unknown')",
            "owner": "COALESCE(NULLIF(owner, ''), 'Unknown')",
            "launch_vehicle": "COALESCE(NULLIF(launch_vehicle, ''), 'Unknown')",
            "agency": _sql_agency_group_case("launch_agency"),
            "orbit_class": "COALESCE(NULLIF(orbit_class, ''), 'Unknown')",
            "constellation": "constellation",
            "status": "COALESCE(NULLIF(status, ''), 'Unknown')",
        }
        cmp_col_map = {
            "launch_vehicle": "launch_vehicle",
            "agency": "launch_agency",
            "state": "state",
            "owner": "owner",
            "constellation": "constellation",
            "orbit_class": "orbit_class",
        }
        metric_map = {
            "distinct_launches": "COUNT(DISTINCT NULLIF(launch_tag, ''))",
            "launch_failures": "0",
            "object_count": "COUNT(*)",
            "active_count": "SUM(CASE WHEN status IN ('O', 'AO', 'DSO') THEN 1 ELSE 0 END)",
            "total_mass_tonnes": "ROUND(COALESCE(SUM(mass_kg), 0) / 1000.0, 2)",
            "avg_mass_kg": "ROUND(COALESCE(AVG(mass_kg), 0), 1)",
        }
        met_expr = metric_map.get(met_key, metric_map["distinct_launches"])

    dim_expr = dim_map.get(dim_key, "CAST(launch_year AS TEXT)")
    clauses: list[str] = []
    params: list[Any] = []

    y_from = cfg.get("year_from")
    y_to = cfg.get("year_to")
    # For relative time ("Years Since First Launch"), query full history unless user explicitly narrowed it
    if not is_relative_time:
        if y_from is not None and y_to is not None:
            clauses.append("launch_year BETWEEN ? AND ?")
            params.extend([int(min(y_from, y_to)), int(max(y_from, y_to))])
        elif y_from is not None:
            clauses.append("launch_year >= ?")
            params.append(int(y_from))
        elif y_to is not None:
            clauses.append("launch_year <= ?")
            params.append(int(y_to))

    if dim_key == "year":
        clauses.append("launch_year IS NOT NULL")

    if use_lh:
        fv_list = _normalize_filter_vehicles(cfg.get("filter_vehicle"))
        inc_haste = bool(cfg.get("include_haste"))
        explicit_haste = ("HASTE" in fv_list) or (
            cmp_by == "launch_vehicle" and "HASTE" in cmp_vals
        )
        if not inc_haste and not explicit_haste:
            clauses.append("lv_type != 'HASTE'")
        inc_starship_sub = bool(cfg.get("include_starship_suborbital"))
        if not inc_starship_sub:
            clauses.append("NOT (LOWER(lv_type) LIKE 'starship%' AND COALESCE(is_suborbital, 0) = 1)")

        if fv_list:
            q_vehs = list(fv_list)
            if "Electron" in q_vehs and inc_haste and "HASTE" not in q_vehs:
                q_vehs.append("HASTE")
            ph = ",".join("?" for _ in q_vehs)
            clauses.append(f"lv_type IN ({ph})")
            params.extend(q_vehs)
        fa = cfg.get("filter_agency") or cfg.get("filter_owner")
        if fa and fa != "all":
            fa_vals = expand_agency_filter(str(fa))
            if len(fa_vals) == 1:
                clauses.append("agency = ?")
                params.append(fa_vals[0])
            else:
                ph_fa = ",".join("?" for _ in fa_vals)
                clauses.append(f"agency IN ({ph_fa})")
                params.extend(fa_vals)
        fs = cfg.get("filter_state")
        if fs and fs != "all":
            clauses.append("lv_state = ?")
            params.append(fs)
        fo = cfg.get("filter_outcome")
        if fo and fo != "all":
            clauses.append("outcome = ?")
            params.append(fo)
    else:
        # Exclude spent rocket bodies & debris from satellite/payload counts and payload mass
        if met_key in ("object_count", "active_count", "total_mass_tonnes", "avg_mass_kg"):
            clauses.append("(object_type = 'Payload' OR object_type IS NULL)")
        if dim_key == "constellation":
            clauses.append("constellation IS NOT NULL AND constellation != ''")
        if dim_key == "launch_vehicle":
            clauses.append("launch_vehicle IS NOT NULL AND launch_vehicle != ''")
        if dim_key == "agency":
            clauses.append("launch_agency IS NOT NULL AND launch_agency != ''")
        fv_list = _normalize_filter_vehicles(cfg.get("filter_vehicle"))
        if fv_list:
            ph = ",".join("?" for _ in fv_list)
            clauses.append(f"launch_vehicle IN ({ph})")
            params.extend(fv_list)
        fa = cfg.get("filter_agency")
        if fa and fa != "all":
            fa_vals = expand_agency_filter(str(fa))
            if len(fa_vals) == 1:
                clauses.append("launch_agency = ?")
                params.append(fa_vals[0])
            else:
                ph_fa = ",".join("?" for _ in fa_vals)
                clauses.append(f"launch_agency IN ({ph_fa})")
                params.extend(fa_vals)
        f_state = cfg.get("filter_state")
        if f_state and f_state != "all":
            clauses.append("state = ?")
            params.append(f_state)
        f_owner = cfg.get("filter_owner")
        if f_owner and f_owner != "all":
            clauses.append("owner = ?")
            params.append(f_owner)
        f_const = cfg.get("filter_constellation")
        if f_const and f_const != "all":
            if f_const == "any_mega":
                clauses.append("constellation IS NOT NULL AND constellation != ''")
            else:
                clauses.append("constellation = ?")
                params.append(f_const)
        f_orbit = cfg.get("filter_orbit")
        if f_orbit and f_orbit != "all":
            clauses.append("UPPER(orbit_class) LIKE ?")
            params.append(f"%{f_orbit.upper()}%")
        # Active-only only applies to satellite/object metrics, never rocket launches
        if cfg.get("active_only") and met_key not in ("distinct_launches", "launch_failures"):
            clauses.append("status IN ('O', 'AO', 'DSO')")

    # Multi-series comparison mode
    if cmp_by != "none" and cmp_by in cmp_col_map and cmp_vals:
        cmp_col = cmp_col_map[cmp_by]
        series_expr = cmp_col
        query_cmp_vals = list(cmp_vals)
        if cmp_by == "agency":
            selected_groups = [v for v in cmp_vals if v in AGENCY_GROUPS]
            if selected_groups:
                series_expr = _sql_agency_group_case(cmp_col, only_groups=selected_groups)
                expanded_vals: list[str] = []
                for v in cmp_vals:
                    for mv in expand_agency_filter(v):
                        if mv not in expanded_vals:
                            expanded_vals.append(mv)
                query_cmp_vals = expanded_vals
        elif (
            use_lh
            and cmp_by == "launch_vehicle"
            and bool(cfg.get("include_haste"))
            and "Electron" in cmp_vals
            and "HASTE" not in cmp_vals
        ):
            series_expr = "CASE WHEN lv_type = 'HASTE' THEN 'Electron' ELSE lv_type END"
            query_cmp_vals.append("HASTE")
        placeholders = ",".join("?" for _ in query_cmp_vals)
        clauses.append(f"{cmp_col} IN ({placeholders})")
        params.extend(query_cmp_vals)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        order_sql = "ORDER BY launch_year ASC" if dim_key == "year" else "ORDER BY val DESC"
        sql = f"""
            SELECT {dim_expr} AS label, {series_expr} AS series_name, {met_expr} AS val
            FROM {table}
            {where}
            GROUP BY {dim_expr}, {series_expr}
            {order_sql}
        """
        with db_session(db_path) as conn:
            rows = conn.execute(sql, params).fetchall()

        if is_relative_time:
            # Align each series independently so its own first year with data is Yr 0
            per_series_years: dict[str, dict[int, float | int]] = {sv: {} for sv in cmp_vals}
            for r in rows:
                sn = str(r["series_name"])
                lbl = str(r["label"])
                if lbl.isdigit() and sn in per_series_years:
                    per_series_years[sn][int(lbl)] = r["val"] or 0

            max_span = 0
            shifted: dict[str, dict[int, float | int]] = {}
            max_offset_per_series: dict[str, int] = {}
            for sv in cmp_vals:
                ymap = {y: v for y, v in per_series_years[sv].items() if (v or 0) > 0}
                if not ymap:
                    shifted[sv] = {}
                    max_offset_per_series[sv] = -1
                    continue
                first_y = min(ymap.keys())
                last_y = max(ymap.keys())
                span = last_y - first_y
                max_span = max(max_span, span)
                max_offset_per_series[sv] = span
                shifted[sv] = {y - first_y: v for y, v in ymap.items()}

            if max_span == 0 and not any(shifted.values()):
                return {"labels": [], "series": []}

            rel_labels = [f"Yr {i}" for i in range(max_span + 1)]
            series_list = []
            for sv in cmp_vals:
                span_sv = max_offset_per_series[sv]
                vals: list[Optional[float | int]] = []
                for i in range(max_span + 1):
                    if i > span_sv:
                        vals.append(None)
                    else:
                        vals.append(shifted[sv].get(i, 0))
                if cumulative:
                    vals = _apply_cumulative(vals)
                series_list.append({"name": sv, "values": vals})
            return {"labels": rel_labels, "series": series_list}

        lookup: dict[tuple[str, str], float | int] = {
            (str(r["series_name"]), str(r["label"])): (r["val"] or 0) for r in rows
        }

        if dim_key == "year":
            raw_labels = sorted({str(r["label"]) for r in rows})
            if raw_labels:
                yr_ints = [int(x) for x in raw_labels if x.isdigit()]
                if yr_ints:
                    lo = max(min(yr_ints), int(y_from)) if y_from is not None else min(yr_ints)
                    hi = min(max(yr_ints), int(y_to)) if y_to is not None else max(yr_ints)
                    if hi - lo <= 80:
                        raw_labels = [str(y) for y in range(lo, hi + 1)]
        else:
            # Categorical X-axis: sort labels by combined total descending and apply top_n
            totals_by_lbl: dict[str, float] = {}
            for r in rows:
                lbl = str(r["label"])
                totals_by_lbl[lbl] = totals_by_lbl.get(lbl, 0.0) + float(r["val"] or 0)
            raw_labels = sorted(totals_by_lbl.keys(), key=lambda k: totals_by_lbl[k], reverse=True)
            top_n = cfg.get("top_n")
            if top_n and str(top_n) != "all":
                raw_labels = raw_labels[: int(top_n)]

        series_list = []
        for sv in cmp_vals:
            vals = [lookup.get((sv, lbl), 0) for lbl in raw_labels]
            if cumulative:
                vals = _apply_cumulative(vals)
            series_list.append({"name": sv, "values": vals})
        return {"labels": raw_labels, "series": series_list}

    # Stacked Success / Failure breakdown mode (single-series orbital launches)
    if bool(cfg.get("split_outcome")) and use_lh and met_key == "distinct_launches":
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        order_sql = "ORDER BY launch_year ASC" if dim_key == "year" else "ORDER BY val DESC"
        sql = f"""
            SELECT {dim_expr} AS label,
                   CASE WHEN outcome = 'Failure' THEN 'Failure' ELSE 'Success' END AS out_bucket,
                   COUNT(*) AS val
            FROM {table}
            {where}
            GROUP BY {dim_expr}, out_bucket
            {order_sql}
        """
        with db_session(db_path) as conn:
            rows = conn.execute(sql, params).fetchall()

        if not rows:
            return {"labels": [], "series": []}

        lookup_o: dict[tuple[str, str], int] = {
            (str(r["out_bucket"]), str(r["label"])): int(r["val"] or 0) for r in rows
        }
        if dim_key == "year":
            yr_ints = sorted({int(str(r["label"])) for r in rows if str(r["label"]).isdigit()})
            if yr_ints and (max(yr_ints) - min(yr_ints)) <= 80:
                lo, hi = min(yr_ints), max(yr_ints)
                raw_labels = [str(y) for y in range(lo, hi + 1)]
                out_labels = [f"Yr {int(y) - lo}" for y in raw_labels] if is_relative_time else raw_labels
            else:
                raw_labels = sorted({str(r["label"]) for r in rows})
                out_labels = raw_labels
        else:
            totals_o: dict[str, int] = {}
            for r in rows:
                lbl = str(r["label"])
                totals_o[lbl] = totals_o.get(lbl, 0) + int(r["val"] or 0)
            raw_labels = sorted(totals_o.keys(), key=lambda k: totals_o[k], reverse=True)
            top_n = cfg.get("top_n")
            if top_n and str(top_n) != "all":
                raw_labels = raw_labels[: int(top_n)]
            out_labels = raw_labels

        succ_vals = [lookup_o.get(("Success", lbl), 0) for lbl in raw_labels]
        fail_vals = [lookup_o.get(("Failure", lbl), 0) for lbl in raw_labels]
        if cumulative:
            succ_vals = _apply_cumulative(succ_vals)
            fail_vals = _apply_cumulative(fail_vals)
        return {
            "labels": out_labels,
            "series": [
                {"name": "Success", "values": succ_vals, "color": "#22c55e"},
                {"name": "Failure", "values": fail_vals, "color": "#ef4444"},
            ],
            "stacked_outcome": True,
        }

    # Single-series mode
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    order_sql = "ORDER BY launch_year ASC" if dim_key == "year" else "ORDER BY val DESC"
    top_n = cfg.get("top_n")
    limit_sql = ""
    if dim_key != "year" and top_n and str(top_n) != "all":
        limit_sql = "LIMIT ?"
        params.append(int(top_n))

    sql = f"""
        SELECT {dim_expr} AS label, {met_expr} AS val
        FROM {table}
        {where}
        GROUP BY {dim_expr}
        {order_sql}
        {limit_sql}
    """
    with db_session(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()

    labels = [str(r["label"]) for r in rows]
    values = [r["val"] or 0 for r in rows]

    if dim_key == "year" and labels:
        yr_ints = [int(x) for x in labels if x.isdigit()]
        if yr_ints and (max(yr_ints) - min(yr_ints)) <= 80:
            val_map = dict(zip(labels, values))
            lo, hi = min(yr_ints), max(yr_ints)
            labels = [str(y) for y in range(lo, hi + 1)]
            values = [val_map.get(lbl, 0) for lbl in labels]
            if is_relative_time:
                labels = [f"Yr {int(y) - lo}" for y in labels]

    if cumulative:
        values = _apply_cumulative(values)

    return {
        "labels": labels,
        "series": [{"name": cfg.get("title") or met_key, "values": values}],
    }


def query_gcat_module(cfg: dict[str, Any], db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    """Backwards-compatible single-series Statistics query wrapper."""
    res = query_statistics_series(cfg, db_path=db_path)
    labels = res["labels"]
    vals = res["series"][0]["values"] if res["series"] else []
    return [{"label": l, "value": v} for l, v in zip(labels, vals)]


def query_launch_drilldown(
    cfg: dict[str, Any],
    clicked_label: str,
    clicked_series: Optional[str] = None,
    limit: int = 500,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    """Return the exact list of launches backing a clicked Statistics datapoint."""
    met_key = cfg.get("metric") or "distinct_launches"
    if met_key not in ("distinct_launches", "launch_failures"):
        return []

    raw_dim_key = cfg.get("dimension") or "year"
    is_relative = raw_dim_key == "years_since_first"
    dim_key = "year" if is_relative else raw_dim_key
    cmp_by = cfg.get("compare_by") or "none"
    cmp_vals = [str(v) for v in (cfg.get("compare_values") or []) if str(v).strip()]
    if dim_key == "owner":
        dim_key = "agency"
    if cmp_by == "owner":
        cmp_by = "agency"
    cumulative = bool(cfg.get("cumulative")) and (dim_key == "year")
    use_lh = _uses_launch_history(cfg, db_path)

    # Resolve clicked_label for relative time ("Yr 7" -> actual calendar year for this series)
    resolved_year: Optional[int] = None
    if is_relative and clicked_label.startswith("Yr "):
        try:
            offset = int(clicked_label.replace("Yr ", "").strip())
        except ValueError:
            return []
        # Find first year for this series/filter
        sub_cfg = dict(cfg)
        sub_cfg["dimension"] = "year"
        sub_cfg["cumulative"] = False
        sub_cfg["year_from"] = None
        sub_cfg["year_to"] = None
        if cmp_by != "none" and clicked_series:
            sub_cfg["compare_values"] = [clicked_series]
        sub_res = query_statistics_series(sub_cfg, db_path=db_path)
        yr_vals = [
            int(lbl)
            for lbl, v in zip(
                sub_res["labels"],
                sub_res["series"][0]["values"] if sub_res["series"] else [],
            )
            if lbl.isdigit() and (v or 0) > 0
        ]
        if not yr_vals:
            return []
        resolved_year = min(yr_vals) + offset
    elif dim_key == "year" and clicked_label.isdigit():
        resolved_year = int(clicked_label)

    # Constellation/orbit-based launch queries resolve via gcat_objects.launch_tag -> launch_history
    if not use_lh:
        g_clauses: list[str] = ["launch_tag IS NOT NULL AND launch_tag != ''"]
        g_params: list[Any] = []
        if resolved_year is not None:
            if cumulative:
                y_from = cfg.get("year_from")
                if y_from is not None and not is_relative:
                    g_clauses.append("launch_year BETWEEN ? AND ?")
                    g_params.extend([int(y_from), resolved_year])
                else:
                    g_clauses.append("launch_year <= ?")
                    g_params.append(resolved_year)
            else:
                g_clauses.append("launch_year = ?")
                g_params.append(resolved_year)
        else:
            y_from, y_to = cfg.get("year_from"), cfg.get("year_to")
            if y_from is not None and y_to is not None:
                g_clauses.append("launch_year BETWEEN ? AND ?")
                g_params.extend([int(min(y_from, y_to)), int(max(y_from, y_to))])
            col_dim = {
                "launch_vehicle": "launch_vehicle",
                "agency": "launch_agency",
                "state": "state",
                "constellation": "constellation",
                "orbit_class": "orbit_class",
                "status": "status",
            }.get(dim_key)
            if col_dim:
                g_clauses.append(f"{col_dim} = ?")
                g_params.append(clicked_label)

        if cmp_by != "none" and clicked_series:
            col_cmp = {
                "launch_vehicle": "launch_vehicle",
                "agency": "launch_agency",
                "state": "state",
                "constellation": "constellation",
                "orbit_class": "orbit_class",
            }.get(cmp_by)
            if col_cmp:
                g_clauses.append(f"{col_cmp} = ?")
                g_params.append(clicked_series)
        else:
            if (cfg.get("filter_constellation") or "all") not in ("all", "any_mega"):
                g_clauses.append("constellation = ?")
                g_params.append(cfg["filter_constellation"])
            elif cfg.get("filter_constellation") == "any_mega":
                g_clauses.append("constellation IS NOT NULL AND constellation != ''")
            if (cfg.get("filter_orbit") or "all") != "all":
                g_clauses.append("UPPER(orbit_class) LIKE ?")
                g_params.append(f"%{str(cfg['filter_orbit']).upper()}%")
            fv_list_g = _normalize_filter_vehicles(cfg.get("filter_vehicle"))
            if fv_list_g:
                ph_v = ",".join("?" for _ in fv_list_g)
                g_clauses.append(f"launch_vehicle IN ({ph_v})")
                g_params.extend(fv_list_g)
            if (cfg.get("filter_state") or "all") != "all":
                g_clauses.append("state = ?")
                g_params.append(cfg["filter_state"])

        where_g = f"WHERE {' AND '.join(g_clauses)}"
        with db_session(db_path) as conn:
            tags = [
                r[0]
                for r in conn.execute(
                    f"SELECT DISTINCT launch_tag FROM gcat_objects {where_g}", g_params
                ).fetchall()
            ]
            if not tags:
                return []
            ph = ",".join("?" for _ in tags)
            rows = conn.execute(
                f"""
                SELECT * FROM launch_history
                WHERE launch_tag IN ({ph})
                ORDER BY launch_date DESC, launch_tag DESC
                LIMIT ?
                """,
                [*tags, int(limit)],
            ).fetchall()
            return _rows_to_dicts(rows)

    # Direct launch_history drill-down
    clauses: list[str] = []
    params: list[Any] = []
    fv_list_d = _normalize_filter_vehicles(cfg.get("filter_vehicle"))
    inc_haste = bool(cfg.get("include_haste"))
    explicit_haste = (
        ("HASTE" in fv_list_d)
        or (cmp_by == "launch_vehicle" and ("HASTE" in cmp_vals or clicked_series == "HASTE"))
        or (dim_key == "launch_vehicle" and clicked_label == "HASTE")
    )
    if not inc_haste and not explicit_haste:
        clauses.append("lv_type != 'HASTE'")
    if not bool(cfg.get("include_starship_suborbital")):
        clauses.append("NOT (LOWER(lv_type) LIKE 'starship%' AND COALESCE(is_suborbital, 0) = 1)")

    if met_key == "launch_failures":
        clauses.append("outcome = 'Failure'")
    elif bool(cfg.get("split_outcome")) and clicked_series in ("Success", "Failure"):
        if clicked_series == "Failure":
            clauses.append("outcome = 'Failure'")
        else:
            clauses.append("outcome != 'Failure'")

    if resolved_year is not None:
        if cumulative:
            y_from = cfg.get("year_from")
            if y_from is not None and not is_relative:
                clauses.append("launch_year BETWEEN ? AND ?")
                params.extend([int(y_from), resolved_year])
            else:
                clauses.append("launch_year <= ?")
                params.append(resolved_year)
        else:
            clauses.append("launch_year = ?")
            params.append(resolved_year)
    else:
        y_from, y_to = cfg.get("year_from"), cfg.get("year_to")
        if y_from is not None and y_to is not None:
            clauses.append("launch_year BETWEEN ? AND ?")
            params.extend([int(min(y_from, y_to)), int(max(y_from, y_to))])
        dim_col = {
            "launch_vehicle": "lv_type",
            "agency": "agency",
            "state": "lv_state",
            "launch_site": "launch_site",
            "outcome": "outcome",
        }.get(dim_key)
        if dim_col:
            if dim_col == "lv_type" and clicked_label == "Electron" and inc_haste:
                clauses.append("lv_type IN ('Electron', 'HASTE')")
            elif dim_col == "agency" and clicked_label in AGENCY_GROUPS:
                grp_members = expand_agency_filter(clicked_label)
                ph_g = ",".join("?" for _ in grp_members)
                clauses.append(f"agency IN ({ph_g})")
                params.extend(grp_members)
            else:
                clauses.append(f"{dim_col} = ?")
                params.append(clicked_label)

    if cmp_by != "none" and clicked_series:
        cmp_col = {
            "launch_vehicle": "lv_type",
            "agency": "agency",
            "state": "lv_state",
            "launch_site": "launch_site",
            "outcome": "outcome",
        }.get(cmp_by)
        if cmp_col:
            if cmp_col == "lv_type" and clicked_series == "Electron" and inc_haste:
                clauses.append("lv_type IN ('Electron', 'HASTE')")
            elif cmp_col == "agency" and clicked_series in AGENCY_GROUPS:
                grp_members = expand_agency_filter(clicked_series)
                ph_g = ",".join("?" for _ in grp_members)
                clauses.append(f"agency IN ({ph_g})")
                params.extend(grp_members)
            else:
                clauses.append(f"{cmp_col} = ?")
                params.append(clicked_series)
    else:
        if fv_list_d:
            q_vehs_d = list(fv_list_d)
            if "Electron" in q_vehs_d and inc_haste and "HASTE" not in q_vehs_d:
                q_vehs_d.append("HASTE")
            ph_vd = ",".join("?" for _ in q_vehs_d)
            clauses.append(f"lv_type IN ({ph_vd})")
            params.extend(q_vehs_d)
        fa = cfg.get("filter_agency") or cfg.get("filter_owner")
        if fa and fa != "all":
            fa_vals = expand_agency_filter(str(fa))
            if len(fa_vals) == 1:
                clauses.append("agency = ?")
                params.append(fa_vals[0])
            else:
                ph_fa = ",".join("?" for _ in fa_vals)
                clauses.append(f"agency IN ({ph_fa})")
                params.extend(fa_vals)
        fs = cfg.get("filter_state")
        if fs and fs != "all":
            clauses.append("lv_state = ?")
            params.append(fs)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(int(limit))
    with db_session(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM launch_history
            {where}
            ORDER BY launch_date DESC, launch_tag DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
        return _rows_to_dicts(rows)


# ---------------------------------------------------------------------------
# Phase 2: Historical Orbital Launch Log (launchlog.tsv, 1957-present)
# ---------------------------------------------------------------------------

def _pad_lh_record(r: tuple) -> tuple:
    """Ensure every launch_history tuple has 13 fields (including is_suborbital)."""
    if len(r) >= 13:
        return r[:13]
    return (*r, 0)


def replace_launch_history(records: list[tuple], db_path: Path = DB_PATH) -> int:
    """Bulk replace launch_history from parsed launchlog.tsv records."""
    padded = [_pad_lh_record(r) for r in records]
    with db_session(db_path) as conn:
        conn.execute("DELETE FROM launch_history")
        conn.executemany(
            """
            INSERT OR REPLACE INTO launch_history (
                launch_tag, launch_date, launch_year, lv_type, variant,
                flight_id, mission, agency, lv_state, launch_site, launch_pad, outcome, is_suborbital
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            padded,
        )
    _GCAT_FILTER_OPTIONS_CACHE.pop(str(db_path), None)
    _COUNTRY_ENTITIES_CACHE.pop(str(db_path), None)
    _bump_stats_data_version()
    return len(records)


def upsert_launch_history(records: list[tuple], db_path: Path = DB_PATH) -> int:
    """Upsert additional launch_history records (e.g., HASTE & Starship flights from launch.tsv)."""
    if not records:
        return 0
    padded = [_pad_lh_record(r) for r in records]
    with db_session(db_path) as conn:
        conn.executemany(
            """
            INSERT OR REPLACE INTO launch_history (
                launch_tag, launch_date, launch_year, lv_type, variant,
                flight_id, mission, agency, lv_state, launch_site, launch_pad, outcome, is_suborbital
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            padded,
        )
    _GCAT_FILTER_OPTIONS_CACHE.pop(str(db_path), None)
    _COUNTRY_ENTITIES_CACHE.pop(str(db_path), None)
    _bump_stats_data_version()
    return len(records)


def get_launch_history_count(db_path: Path = DB_PATH) -> int:
    with db_session(db_path) as conn:
        row = conn.execute("SELECT COUNT(*) AS c FROM launch_history").fetchone()
        return int(row["c"]) if row else 0


def get_launch_history_filters(db_path: Path = DB_PATH) -> dict[str, list[str]]:
    """Return distinct vehicles, agencies, sites, and outcomes for History filter dropdowns."""
    with db_session(db_path) as conn:
        vehicles = [
            r[0]
            for r in conn.execute(
                """
                SELECT lv_type FROM launch_history
                WHERE lv_type IS NOT NULL AND lv_type != ''
                GROUP BY lv_type ORDER BY COUNT(*) DESC LIMIT 120
                """
            ).fetchall()
        ]
        agencies = [
            r[0]
            for r in conn.execute(
                """
                SELECT agency FROM launch_history
                WHERE agency IS NOT NULL AND agency != ''
                GROUP BY agency ORDER BY COUNT(*) DESC LIMIT 100
                """
            ).fetchall()
        ]
        outcomes = [
            r[0]
            for r in conn.execute(
                """
                SELECT DISTINCT outcome FROM launch_history
                WHERE outcome IS NOT NULL AND outcome != ''
                ORDER BY outcome ASC
                """
            ).fetchall()
        ]
    return {"vehicles": vehicles, "agencies": agencies, "outcomes": outcomes}


_LH_QUERY_ALIASES: dict[str, str] = {
    "ula": "United Launch Alliance",
    "esa": "European Space Agency",
    "isro": "Indian Space Research Organisation",
    "jaxa": "Japan Aerospace Exploration Agency",
    "cnes": "French Space Agency",
    "usaf": "US Air Force",
    "ussf": "US Space Force",
    "mhi": "Mitsubishi Heavy Industries",
    "rfa": "Rocket Factory Augsburg",
    "long march": "Chang Zheng",
    "cz": "Chang Zheng",
}


def _build_launch_history_where(
    query: Optional[str] = None,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    lv_type: Optional[str] = None,
    agency: Optional[str] = None,
    outcome: Optional[str] = None,
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if query and query.strip():
        q_raw = query.strip()
        q = f"%{q_raw}%"
        alias_target = _LH_QUERY_ALIASES.get(q_raw.lower())
        if alias_target:
            qa = f"%{alias_target}%"
            clauses.append(
                "(mission LIKE ? OR lv_type LIKE ? OR agency LIKE ? OR launch_site LIKE ? OR launch_tag LIKE ?"
                " OR agency LIKE ? OR lv_type LIKE ?)"
            )
            params.extend([q, q, q, q, q, qa, qa])
        else:
            clauses.append(
                "(mission LIKE ? OR lv_type LIKE ? OR agency LIKE ? OR launch_site LIKE ? OR launch_tag LIKE ?)"
            )
            params.extend([q, q, q, q, q])
    if year_from is not None and year_to is not None:
        lo, hi = min(int(year_from), int(year_to)), max(int(year_from), int(year_to))
        clauses.append("launch_year BETWEEN ? AND ?")
        params.extend([lo, hi])
    elif year_from is not None:
        clauses.append("launch_year >= ?")
        params.append(int(year_from))
    elif year_to is not None:
        clauses.append("launch_year <= ?")
        params.append(int(year_to))
    if lv_type and lv_type != "all":
        clauses.append("lv_type = ?")
        params.append(lv_type)
    if agency and agency != "all":
        clauses.append("agency = ?")
        params.append(agency)
    if outcome and outcome != "all":
        clauses.append("outcome = ?")
        params.append(outcome)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where, params


def count_launch_history(
    query: Optional[str] = None,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    lv_type: Optional[str] = None,
    agency: Optional[str] = None,
    outcome: Optional[str] = None,
    db_path: Path = DB_PATH,
) -> int:
    where, params = _build_launch_history_where(query, year_from, year_to, lv_type, agency, outcome)
    with db_session(db_path) as conn:
        row = conn.execute(f"SELECT COUNT(*) AS c FROM launch_history {where}", params).fetchone()
        return int(row["c"]) if row else 0


_LH_SORT_COLS = {
    "launch_date": "launch_date",
    "mission": "mission",
    "lv_type": "lv_type",
    "agency": "agency",
    "launch_site": "launch_site",
    "outcome": "outcome",
}


def query_launch_history(
    query: Optional[str] = None,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    lv_type: Optional[str] = None,
    agency: Optional[str] = None,
    outcome: Optional[str] = None,
    sort_by: str = "launch_date",
    sort_desc: bool = True,
    limit: int = 50,
    offset: int = 0,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    where, params = _build_launch_history_where(query, year_from, year_to, lv_type, agency, outcome)
    col_sql = _LH_SORT_COLS.get(sort_by, "launch_date")
    dir_sql = "DESC" if sort_desc else "ASC"
    order_clause = (
        f"ORDER BY {col_sql} {dir_sql}, launch_date DESC"
        if col_sql != "launch_date"
        else f"ORDER BY launch_date {dir_sql}, launch_tag {dir_sql}"
    )
    params.extend([int(limit), int(offset)])
    with db_session(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM launch_history
            {where}
            {order_clause}
            LIMIT ? OFFSET ?
            """,
            params,
        ).fetchall()
        return _rows_to_dicts(rows)
