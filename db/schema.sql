PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- 1. Settings (Key-Value store for API keys, sync intervals, theme)
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- 2. Entities (Companies, Agencies, Rockets, Programs)
CREATE TABLE IF NOT EXISTS entities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    entity_type TEXT NOT NULL CHECK(entity_type IN ('company', 'agency', 'vehicle', 'program', 'other')),
    country TEXT,
    website TEXT,
    x_handle TEXT,
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'pending_approval', 'archived')),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 3. RSS Feeds & Primary Sources
CREATE TABLE IF NOT EXISTS feeds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    url TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL,
    is_primary_source INTEGER NOT NULL DEFAULT 0, -- 1 = NASA/ESA/Company update
    source_type TEXT NOT NULL DEFAULT 'rss' CHECK(source_type IN ('rss', 'watcher')),
    enabled INTEGER NOT NULL DEFAULT 1,
    last_fetched_at TEXT
);

-- 4. Articles & Posts (RSS, Page Watchers, and Phase 2 X posts)
CREATE TABLE IF NOT EXISTS articles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    feed_id INTEGER REFERENCES feeds(id) ON DELETE SET NULL,
    external_id TEXT UNIQUE,                      -- URL or Tweet ID for deduplication
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    author TEXT,
    summary TEXT,
    full_text TEXT,                               -- Saved for offline reading when available
    published_at TEXT NOT NULL,
    fetched_at TEXT NOT NULL DEFAULT (datetime('now')),
    source_kind TEXT NOT NULL DEFAULT 'rss' CHECK(source_kind IN ('rss', 'primary_watcher', 'x_post')),
    is_primary_source INTEGER NOT NULL DEFAULT 0,
    triage_status TEXT NOT NULL DEFAULT 'inbox' CHECK(triage_status IN ('inbox', 'to_read', 'done', 'archived')),
    is_starred INTEGER NOT NULL DEFAULT 0,
    ai_relevance_score INTEGER                    -- Phase 3 (1-5)
);

-- 5. Structured Intel Notes (Replaces Google Doc)
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    body TEXT NOT NULL,                           -- Markdown
    event_date TEXT NOT NULL,                     -- Date the event occurred (YYYY-MM-DD)
    recorded_at TEXT NOT NULL DEFAULT (datetime('now')),
    category TEXT NOT NULL CHECK(category IN ('Technical', 'Schedule', 'Policy', 'Rumour', 'Milestone', 'General')),
    source_url TEXT,
    access_tier TEXT NOT NULL DEFAULT 'Public' CHECK(access_tier IN ('Public', 'Private/Paywalled')),
    linked_article_id INTEGER REFERENCES articles(id) ON DELETE SET NULL
);

-- Many-to-Many Entity Links
CREATE TABLE IF NOT EXISTS note_entities (
    note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
    entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    PRIMARY KEY (note_id, entity_id)
);

CREATE TABLE IF NOT EXISTS article_entities (
    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    PRIMARY KEY (article_id, entity_id)
);

-- 6. Upcoming & Recent Launches (Cached from Launch Library 2 v2.3.0)
CREATE TABLE IF NOT EXISTS launches (
    ll2_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    net TEXT NOT NULL,                            -- ISO-8601 No Earlier Than
    status_name TEXT,
    provider_name TEXT,
    vehicle_name TEXT,
    pad_name TEXT,
    location_name TEXT,
    mission_description TEXT,
    webcast_url TEXT,
    is_starred INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 7. Phase 2: Rocket Development Checkpoints
CREATE TABLE IF NOT EXISTS milestone_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    sort_order INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS vehicle_milestones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    template_id INTEGER NOT NULL REFERENCES milestone_templates(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'in_progress', 'completed', 'skipped')),
    achieved_date TEXT,
    proof_url TEXT,
    notes TEXT,
    UNIQUE(entity_id, template_id)
);

-- 8. Phase 2: Cost/kg Launch Economics Database
CREATE TABLE IF NOT EXISTS vehicle_economics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id INTEGER REFERENCES entities(id) ON DELETE SET NULL,
    vehicle_name TEXT NOT NULL UNIQUE,
    provider TEXT NOT NULL,
    payload_leo_kg REAL,
    payload_gto_kg REAL,
    launch_price_usd_m REAL,                      -- Millions USD
    cost_per_kg_leo REAL GENERATED ALWAYS AS (
        CASE WHEN payload_leo_kg > 0 AND launch_price_usd_m > 0
             THEN (launch_price_usd_m * 1000000.0) / payload_leo_kg
             ELSE NULL END
    ) STORED,
    reusable TEXT,
    notes TEXT,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 9. Phase 2: GCAT Historical Catalog (Subset of key columns)
CREATE TABLE IF NOT EXISTS gcat_objects (
    jcat TEXT PRIMARY KEY,
    launch_tag TEXT,
    launch_date TEXT,
    launch_year INTEGER,
    name TEXT,
    owner TEXT,
    state TEXT,
    launch_vehicle TEXT,
    launch_agency TEXT,
    object_type TEXT,
    orbit_class TEXT,
    status TEXT,
    mass_kg REAL,
    constellation TEXT                            -- Derived tag: Starlink, Kuiper, Qianfan, Guowang, etc.
);

-- 10. Phase 3: Calendar & Target Pins
CREATE TABLE IF NOT EXISTS target_pins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id INTEGER REFERENCES entities(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    target_date TEXT NOT NULL,                    -- YYYY-MM-DD
    original_target_date TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open', 'met', 'slipped', 'cancelled')),
    slip_count INTEGER NOT NULL DEFAULT 0,
    source_url TEXT,
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 11. Phase 3: Program Workspaces
CREATE TABLE IF NOT EXISTS programs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    description TEXT
);

-- 11b. Phase 2: Full Historical Orbital Launch Log (McDowell launchlog.tsv, 1957-present)
CREATE TABLE IF NOT EXISTS launch_history (
    launch_tag TEXT PRIMARY KEY,
    launch_date TEXT,
    launch_year INTEGER,
    lv_type TEXT,
    variant TEXT,
    flight_id TEXT,
    mission TEXT,
    agency TEXT,
    lv_state TEXT,
    launch_site TEXT,
    launch_pad TEXT,
    outcome TEXT
);

CREATE INDEX IF NOT EXISTS idx_launch_history_year ON launch_history(launch_year DESC);
CREATE INDEX IF NOT EXISTS idx_launch_history_date ON launch_history(launch_date DESC);
CREATE INDEX IF NOT EXISTS idx_launch_history_lv ON launch_history(lv_type);
CREATE INDEX IF NOT EXISTS idx_launch_history_agency ON launch_history(agency);
CREATE INDEX IF NOT EXISTS idx_launch_history_outcome ON launch_history(outcome);

CREATE TABLE IF NOT EXISTS program_entities (
    program_id INTEGER NOT NULL REFERENCES programs(id) ON DELETE CASCADE,
    entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    role_label TEXT,                              -- e.g., 'Heavy Launcher', 'Crewed Spacecraft', 'Lunar Lander'
    PRIMARY KEY (program_id, entity_id)
);

-- 12. FTS5 Full-Text Search (Notes + Articles)
CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
    title, body, category, content='notes', content_rowid='id'
);

CREATE TRIGGER IF NOT EXISTS notes_ai AFTER INSERT ON notes BEGIN
    INSERT INTO notes_fts(rowid, title, body, category) VALUES (new.id, new.title, new.body, new.category);
END;
CREATE TRIGGER IF NOT EXISTS notes_ad AFTER DELETE ON notes BEGIN
    INSERT INTO notes_fts(notes_fts, rowid, title, body, category) VALUES('delete', old.id, old.title, old.body, old.category);
END;
CREATE TRIGGER IF NOT EXISTS notes_au AFTER UPDATE ON notes BEGIN
    INSERT INTO notes_fts(notes_fts, rowid, title, body, category) VALUES('delete', old.id, old.title, old.body, old.category);
    INSERT INTO notes_fts(rowid, title, body, category) VALUES (new.id, new.title, new.body, new.category);
END;

CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
    title, summary, full_text, content='articles', content_rowid='id'
);

CREATE TRIGGER IF NOT EXISTS articles_ai AFTER INSERT ON articles BEGIN
    INSERT INTO articles_fts(rowid, title, summary, full_text) VALUES (new.id, new.title, new.summary, new.full_text);
END;
CREATE TRIGGER IF NOT EXISTS articles_ad AFTER DELETE ON articles BEGIN
    INSERT INTO articles_fts(articles_fts, rowid, title, summary, full_text) VALUES('delete', old.id, old.title, old.summary, old.full_text);
END;
CREATE TRIGGER IF NOT EXISTS articles_au AFTER UPDATE ON articles BEGIN
    INSERT INTO articles_fts(articles_fts, rowid, title, summary, full_text) VALUES('delete', old.id, old.title, old.summary, old.full_text);
    INSERT INTO articles_fts(rowid, title, summary, full_text) VALUES (new.id, new.title, new.summary, new.full_text);
END;
