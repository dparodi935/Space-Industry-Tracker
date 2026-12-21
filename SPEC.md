# Space Industry Intelligence Platform — Technical Specification (`SPEC.md`)

## 1. Project Overview
A local-first, offline-capable desktop application for tracking space-industry news, upcoming launches, historical launch statistics, vehicle development milestones, and personal research notes.

### Core Design Principles
* **100% Python:** Built with Python 3.12+ and **NiceGUI** so the owner can easily read and hand-edit both backend and UI code.
* **Standalone Desktop Window:** Runs in its own OS window via NiceGUI's native mode (`pywebview`) bound to `127.0.0.1`.
* **Offline-First:** All UI assets, icons, and charting libraries must be served locally (no external CDN dependencies). Every feature except live network syncs must work with zero internet connection.
* **Single-File Database:** All data lives in one local SQLite database (`data/space_intel.db`) with FTS5 full-text search and one-click CSV export.
* **Phased Delivery & Manual Gate:** Implement **Phase 1 only**, run the Phase 1 Acceptance Test, and **STOP**. Do not create Phase 2/3 files or begin Phase 2 until the user explicitly reviews the running Phase 1 app and gives written approval to proceed.

---

## 2. Tech Stack & Dependencies

* **Runtime:** Python 3.12+
* **UI Framework:** `nicegui` (with `pywebview` for native desktop window)
* **Database:** Built-in `sqlite3` (WAL mode enabled, FTS5 enabled)
* **HTTP & Parsing:** `httpx`, `feedparser`, `beautifulsoup4`
* **Scheduling:** `apscheduler` (runs inside the NiceGUI/FastAPI event loop)
* **Data & Charts (Phase 2+):** `pandas`, `numpy`, NiceGUI built-in ECharts (`ui.echart`) or Plotly (`ui.plotly`)
* **Local AI (Phase 3):** Local **Ollama** HTTP API (`http://127.0.0.1:11434/api/generate`)

### NiceGUI Native Mode Rules
* Configure `app.native.window_args` / `app.native.settings` **outside** the `if __name__ == "__main__":` guard so the spawned `pywebview` child process inherits them.
* Launch with `ui.run(native=True, window_size=(1400, 900), title="Space Intel", reload=False)` (automatically binds an open local port on `127.0.0.1`).
* Never fail on startup if offline; catch all network exceptions gracefully and display a subtle "Offline / Last Synced" indicator in the header.

---

## 3. Project Folder Structure

```text
space-intel/
├── SPEC.md
├── requirements.txt
├── main.py                     # Entry point: initializes DB, scheduler, NiceGUI native app
├── config.py                   # App constants, default feeds, paths
├── data/
│   └── space_intel.db          # SQLite database (auto-created on first run)
├── db/
│   ├── __init__.py
│   ├── connection.py           # SQLite connection helper (WAL, foreign_keys=ON, loads schema.sql via executescript)
│   ├── schema.sql              # Complete DDL (tables, indexes, FTS5 triggers)
│   └── repository.py           # Clean CRUD & search queries
├── services/
│   ├── __init__.py
│   ├── scheduler.py            # APScheduler background jobs
│   ├── rss_fetcher.py          # Phase 1: feedparser ingestion
│   ├── ll2_client.py           # Phase 1: Launch Library 2 v2.3.0 client
│   ├── page_watchers.py        # Phase 2: SpaceX / Blue Origin / ULA watchers
│   ├── x_client.py             # Phase 2: Pluggable X interface + TwitterAPI.io
│   ├── gcat_importer.py        # Phase 2: Jonathan McDowell GCAT TSV importer
│   └── ollama_triage.py        # Phase 3: Local AI tagging & entity detection
└── ui/
    ├── __init__.py
    ├── layout.py               # Shared sidebar nav, top bar, dark/light toggle, Quick Capture button
    ├── components/
    │   └── quick_capture.py    # Global modal to log notes/L2/Discord/web intel
    └── pages/
        ├── dashboard.py        # Phase 1: Launches + News Inbox
        ├── intel_log.py        # Phase 1: Searchable timeline of notes & articles
        ├── settings.py         # Phase 1+: Feed manager, API keys, sync controls, CSV export
        ├── analytics.py        # Phase 2: GCAT stats & megaconstellation charts
        ├── milestones.py       # Phase 2: Rocket development progress matrix
        ├── economics.py        # Phase 2: Cost/kg editable database
        ├── calendar_pins.py    # Phase 3: Calendar & target pins
        ├── programs.py         # Phase 3: Reusable Program Workspaces (Artemis, Chinese Lunar)
        └── calculators.py      # Phase 3: Delta-v & Launch Window calculators
```

---

## 4. Exact SQLite Schema (`db/schema.sql`)

```sql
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
    launch_date TEXT,
    launch_year INTEGER,
    name TEXT,
    owner TEXT,
    state TEXT,
    launch_vehicle TEXT,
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
```

---

## 5. Default Seed Data (Phase 1 Startup)

Seed the `feeds` table on first run with these 10 feeds:

| Name | Category | Primary Source? | URL |
| :--- | :--- | :---: | :--- |
| Ars Technica (Space) | Core & Launches | No | `https://arstechnica.com/space/feed/` |
| SpaceNews | Core & Launches | No | `https://spacenews.com/feed/` |
| Spaceflight Now | Core & Launches | No | `https://spaceflightnow.com/feed/` |
| Payload Space | Business | No | `https://payloadspace.com/feed/` |
| European Spaceflight | Europe | No | `https://europeanspaceflight.com/feed/` |
| China-in-Space | China | No | `https://www.china-in-space.com/feed` |
| SpacePolicyOnline | Policy | No | `https://spacepolicyonline.com/feed/` |
| The Space Review | Analysis | No | `https://www.thespacereview.com/articles.xml` |
| NASA News Releases | Agency | **Yes** | `https://www.nasa.gov/news-release/feed/` |
| ESA Top News | Agency | **Yes** | `https://www.esa.int/rssfeed/TopNews` |

---

## 6. Phased Build Instructions

### Phase 1: The Daily Driver (BUILD FIRST)
1. **App Shell & Navigation:**
   * NiceGUI native desktop window with left navigation drawer (`Dashboard`, `Intel Log`, `Settings`) and a persistent **"+ Quick Capture"** button in the header.
   * Dark mode default with light/dark toggle persisted in `settings`.
2. **Launch Library 2 Client (`services/ll2_client.py`):**
   * Use `https://lldev.thespacedevs.com/2.3.0/launches/upcoming/?limit=20` during development and `https://ll.thespacedevs.com/2.3.0/launches/upcoming/?limit=20` for production (configurable toggle in Settings to respect the 15 req/hr unauthenticated limit).
   * Cache results in `launches`. Refresh hourly via APScheduler + manual "Sync Launches" button.
3. **RSS Ingestion (`services/rss_fetcher.py`):**
   * Fetch all enabled RSS feeds every 30 minutes using `httpx` + `feedparser`.
   * Deduplicate by `external_id` (article URL). Tag `is_primary_source=1` for NASA/ESA.
4. **Dashboard Page (`ui/pages/dashboard.py`):**
   * **Top strip:** "Today & Upcoming Launches" cards (vehicle, provider, pad, local countdown, status badge).
   * **Main area:** News Inbox with tabs (`Inbox`, `To Read`, `Done`), filter by outlet/Primary Source, and one-click buttons: `To Read`, `Done`, `Create Intel Note` (pre-fills Quick Capture with article title + URL).
5. **Quick Capture & Intel Log (`ui/components/quick_capture.py`, `ui/pages/intel_log.py`):**
   * Modal to create a `Note` with Title, Event Date, Category, Access Tier (`Public` / `Private/Paywalled`), Source URL, multi-select Entities (with inline "+ New Entity"), and Markdown Body.
   * Intel Log page: instant FTS5 search bar across both `notes` and `articles`, plus Entity, Category, Access Tier, and Date Range filters, displayed as a chronological timeline.
6. **Settings Page (`ui/pages/settings.py`):**
   * Add/Edit/Toggle/Delete RSS feeds, manage Entities, toggle LL2 dev/prod mode, and export `notes` or `articles` to CSV.

**Phase 1 Acceptance Test:** Disconnect from the internet, launch `python main.py`, verify the native window opens cleanly, cached launches and articles display, FTS5 search returns results, and creating a new Intel Note persists across restarts.

---

### Phase 2: Tracking, Analytics, X & Cost Data (DO NOT START UNTIL PHASE 1 REVIEWED)
1. **Company Page Watchers (`services/page_watchers.py`):**
   * Lightweight `httpx` + `BeautifulSoup` watchers for **SpaceX Updates** (`spacex.com/updates`), **Blue Origin News** (`blueorigin.com/news`), and **ULA Newsroom** (`newsroom.ulalaunch.com/releases`).
   * Save full article text into `articles.full_text` with `source_kind='primary_watcher'` and `is_primary_source=1` for offline reading.
2. **X / Twitter Integration (`services/x_client.py`):**
   * Define a pluggable `fetch_x_posts(handles: list[str])` interface implemented with **TwitterAPI.io** (`X-API-Key` stored in `settings`).
   * Configurable polling interval + list of tracked handles in Settings.
   * Track total API calls and estimated credits spent in `settings` and display a spend counter in Settings.
3. **GCAT Statistics & Megaconstellations (`services/gcat_importer.py`, `ui/pages/analytics.py`):**
   * Weekly downloadable TSV parser for Jonathan McDowell's GCAT catalog into `gcat_objects`.
   * Interactive ECharts/Plotly views: launches by year/country/provider, payload mass trends, and active satellite counts for megaconstellations (Starlink, Kuiper, Qianfan, Guowang).
4. **Rocket Development Progress Matrix (`ui/pages/milestones.py`):**
   * Seed `milestone_templates`: *Engine Hot Fire, Tank Qualification, Booster Static Fire, Wet Dress Rehearsal, First Flight, Orbital Insertion, Booster Recovery, Commercial Reuse*.
   * Matrix grid comparing selected vehicles side-by-side; clicking any cell opens a dialog to set status, date, proof URL, and notes.
5. **Cost/kg Database (`ui/pages/economics.py`):**
   * Editable table backed by `vehicle_economics` with auto-calculated `cost_per_kg_leo`, sorting, filtering, and a scatter chart (Payload to LEO vs. $/kg).

---

### Phase 3: Local AI, Accountability, Workspaces & Orbital Tools (DO NOT START UNTIL PHASE 2 REVIEWED)
1. **Local AI Triage (`services/ollama_triage.py`):**
   * Background worker calling local Ollama (`http://127.0.0.1:11434/api/generate`, configurable model name in Settings, e.g., `qwen2.5:7b` or `llama3.2:3b`).
   * Scores new articles/X posts (`1–5` relevance), suggests `article_entities` links, and inserts unrecognized space companies into `entities` with `status='pending_approval'` for a "New Entities Detected" review queue.
2. **Calendar & Target Pins (`ui/pages/calendar_pins.py`):**
   * Create target pins (Entity, Title, Target Date, Source URL).
   * When `target_date <= today` and `status='open'`, surface a banner on the Dashboard prompting the user to mark it **Met**, **Slipped** (updates `target_date` and increments `slip_count`), or **Cancelled**.
3. **Reusable Program Workspaces (`ui/pages/programs.py`):**
   * Database-driven workspace page pre-seeded with **Artemis** (SLS, Orion, Starship HLS, Gateway) and **Chinese Crewed Lunar Program** (CZ-10, Mengzhou, Lanyue).
   * Each workspace aggregates its linked entities' milestones, filtered Intel Notes, recent articles, and Target Pins.
4. **Technical Calculators (`ui/pages/calculators.py`):**
   * **Delta-v Calculator:** Tsiolkovsky rocket equation (Δv = Isp * g0 * ln(m0 / mf)) with multi-stage support and reference mission budgets (LEO, GTO, TLI, Mars).
   * **Launch Window Finder:** Synodic period and Hohmann transfer phase-angle calculator for planetary transfers (Mars, Venus, Jupiter).

