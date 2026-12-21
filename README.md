# Space Monitor

A personal desktop application built in Python for tracking space-industry news, agency press releases, live orbital launches, satellite and launch statistics, and personal research notes.

*This is a personal project built for my own tracking of the space sector. Architected and specified by me; implemented with AI assistance via Antigravity.*

![Space Monitor Dashboard](docs/dashboard.png)

## Features

- **Native Offline-First Desktop App:** Single-Page App shell running locally on `127.0.0.1` with SQLite/FTS5 storage, automatic split-screen icon-rail responsiveness, and zero runtime external CDN dependencies.
- **Launch Tracker & Historical Log:**
  - Upcoming and recent past launches from Launch Library 2 (`v2.3.0`, dev/prod toggle) with a 24-hour vs. 7-day Dashboard split, live auto-updating countdowns, Ongoing/Launched status badges, starring, searchable multi-select filters, and Cards / Table views.
  - Full searchable historical orbital launch log (1957–present, 7,400+ launches) powered by Jonathan McDowell's GCAT catalog, with sortable columns and acronym search (`ULA`, `ESA`, `ISRO`, `CZ`, etc.).
- **News & Press Releases Workspace:**
  - Concurrent RSS/Atom ingestion with `ETag` / `If-Modified-Since` caching across curated space outlets and agency feeds (NASA, ESA, UK Space Agency, Ars Technica, SpaceNews, European Spaceflight, China-in-Space, Spaceflight Now, Payload Space, etc.).
  - Automatic filtering of sponsored articles and SpaceMinds podcast episodes, FTS5 full-text search across stored articles, WebP image compression, starring, bulk triage with Undo, and 25-row pagination.
- **Full-Bleed Multi-Tab Article Reader:** Read cached articles offline with preserved formatting, embedded images, internal links, Copy Link, keyboard `←`/`→` skimming, and middle-click closable tabs.
- **X / Twitter Feed (Optional):** Built-in `twitterapi.io` batched search client with per-account Replies/Retweets/Suspend toggles, credit usage tracking, exact local timestamps, and quick-skim controls.
- **Interactive Statistics & Quick Explorer:**
  - Powered by Jonathan McDowell's GCAT satellite catalog and historical launch log (83,000+ cataloged objects; megaconstellation tracking for Starlink, Kuiper, Guowang, Qianfan, OneWeb).
  - **Saved Modules:** Draggable, fullscreenable, hideable chart cards with a live expanding inline editor and cached chart queries.
  - **Quick Explorer:** Ad-hoc chart lab with one-click templates, **All from Country** company/rocket selection, **Agency Groupings** (`NASA`, `US Military`, `China Aerospace (CASC)`, `Northrop Grumman`, `ULA`, `JAXA`), acronym hover explanations, relative ramp-up (`Years Since First Launch`), stacked **Success / Failure** view, contextual **Include HASTE** and **Include Starship suborbital** toggles, and click-to-drill-down launch popups.
- **Intel Log (Personal Research Files) & Quick Capture:** Living Markdown dossiers per company or program with instant FTS5 search, Cards / Table views, Undo Delete, and one-click CSV export.
- **Desktop Notifications (Windows):** Configurable native Windows toast alerts for launch countdowns, news/press release keywords, and priority X accounts, with quiet hours and digest collapsing.

## Screenshots

### Statistics — Saved Modules
![Statistics Saved Modules](docs/statistics.png)

### Statistics — Quick Explorer (Country Launch Comparison)
![Statistics Quick Explorer](docs/quick_explorer.png)

## Quick Start

```bash
pip install -r requirements.txt
python main.py
```

The local database (`data/space_intel.db`), outlet/provider logos (`data/logos/`), and cached article images (`data/article_images/`) are created and populated automatically on your machine at runtime.

## Data Sources & Acknowledgements

- **Orbital Launch History & Satellite Catalog:** [Jonathan McDowell's General Catalog of Artificial Space Objects (GCAT)](https://planet4589.org/space/gcat/)
- **Live & Upcoming Launch Schedules:** [The Space Devs — Launch Library 2 API](https://thespacedevs.com/llapi)
- **News, Press Releases & Optional X Feed:** Public RSS/Atom feeds from space-industry outlets and agencies, plus optional user-supplied `twitterapi.io` API key. Local logo caching and full-article extraction are strictly for personal offline reading.
