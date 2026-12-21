"""Application configuration, paths, and default seed data for Space Monitor."""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
EXPORT_DIR = DATA_DIR / "exports"
LOGOS_DIR = DATA_DIR / "logos"
ARTICLE_IMAGES_DIR = DATA_DIR / "article_images"
DB_PATH = DATA_DIR / "space_intel.db"
SCHEMA_PATH = BASE_DIR / "db" / "schema.sql"

APP_TITLE = "Space Monitor"
WINDOW_SIZE = (1400, 900)

# Launch Library 2 v2.3.0 endpoints
LL2_DEV_URL = "https://lldev.thespacedevs.com/2.3.0/launches/upcoming/?limit=20"
LL2_PROD_URL = "https://ll.thespacedevs.com/2.3.0/launches/upcoming/?limit=20"
LL2_PREVIOUS_DEV_URL = "https://lldev.thespacedevs.com/2.3.0/launches/previous/?limit=50"
LL2_PREVIOUS_PROD_URL = "https://ll.thespacedevs.com/2.3.0/launches/previous/?limit=50"

# Default sync intervals (minutes)
DEFAULT_RSS_INTERVAL_MINUTES = 30
DEFAULT_LL2_INTERVAL_MINUTES = 60

# HTTP client settings
HTTP_TIMEOUT_SECONDS = 15.0
USER_AGENT = "SpaceMonitorDesktop/1.0 (+local-offline-client)"

# Enumerations matching db/schema.sql CHECK constraints
NOTE_CATEGORIES = [
    "Technical",
    "Schedule",
    "Policy",
    "Rumour",
    "Milestone",
    "General",
]

ACCESS_TIERS = [
    "Public",
    "Private/Paywalled",
]

ENTITY_TYPES = [
    "company",
    "agency",
    "vehicle",
    "program",
    "other",
]

TRIAGE_STATUSES = [
    "inbox",
    "to_read",
    "done",
    "archived",
]

# Complete master lists for Launch Filters (unioned with all cached DB entries)
MASTER_LAUNCH_COUNTRIES = [
    "Australia",
    "China",
    "French Guiana",
    "India",
    "Iran",
    "Israel",
    "Japan",
    "Kazakhstan",
    "New Zealand",
    "North Korea",
    "Norway",
    "Russia",
    "South Korea",
    "United Kingdom",
    "USA",
]

MASTER_LAUNCH_PROVIDERS = [
    "Arianespace",
    "Avio",
    "Blue Origin",
    "CAS Space",
    "China Aerospace Science and Technology Corporation",
    "ExPace",
    "Firefly Aerospace",
    "Galactic Energy",
    "Gilmour Space",
    "Indian Space Research Organization",
    "Isar Aerospace",
    "Japan Aerospace Exploration Agency",
    "LandSpace",
    "Mitsubishi Heavy Industries",
    "Northrop Grumman",
    "Orienspace",
    "Relativity Space",
    "Rocket Factory Augsburg",
    "Rocket Lab",
    "Russian Federal Space Agency (ROSCOSMOS)",
    "Space Pioneer",
    "SpaceX",
    "United Launch Alliance",
]

MASTER_LAUNCH_VEHICLES = [
    "Alpha",
    "Angara A5",
    "Ariane 62",
    "Ariane 64",
    "Ceres-1",
    "Electron",
    "Eris",
    "Falcon 9 Block 5",
    "Falcon Heavy",
    "Gravity-1",
    "GSLV Mk II",
    "H3",
    "Kinetica-1",
    "Long March 2C",
    "Long March 2D",
    "Long March 2F",
    "Long March 3B",
    "Long March 4B",
    "Long March 5",
    "Long March 5B",
    "Long March 6A",
    "Long March 7",
    "Long March 8",
    "Long March 10",
    "LVM3",
    "Minotaur IV",
    "Neutron",
    "New Glenn",
    "New Shepard",
    "PSLV",
    "RFA One",
    "SLS Block 1",
    "Soyuz 2.1a",
    "Soyuz 2.1b",
    "Spectrum",
    "SSLV",
    "Starship",
    "Terran R",
    "Vega C",
    "Vulcan VC2S",
    "Vulcan VC4S",
    "Zhuque-2",
    "Zhuque-3",
]

MASTER_LAUNCH_STATUSES = [
    "Go",
    "TBC",
    "TBD",
    "In Flight",
    "Hold",
    "Success",
    "Failure",
    "Partial Failure",
]

DEFAULT_SETTINGS = {
    "theme": "dark",
    "ll2_mode": "dev",
    "rss_interval_minutes": str(DEFAULT_RSS_INTERVAL_MINUTES),
    "ll2_interval_minutes": str(DEFAULT_LL2_INTERVAL_MINUTES),
    "watchers_interval_minutes": "60",
    "x_api_key": "",
    "x_tracked_handles": "",
    "x_poll_interval_minutes": "60",
    "x_api_calls": "0",
    "x_api_credits_spent": "0",
}

# Phase 2: Rocket Development Checkpoints
DEFAULT_MILESTONE_TEMPLATES = [
    ("Engine Hot Fire", 1),
    ("Tank Qualification", 2),
    ("Booster Static Fire", 3),
    ("Wet Dress Rehearsal", 4),
    ("First Flight", 5),
    ("Orbital Insertion", 6),
    ("Booster Recovery", 7),
    ("Commercial Reuse", 8),
]

# Phase 2: Cost/kg Launch Economics (clean short notes)
DEFAULT_VEHICLE_ECONOMICS = [
    {
        "vehicle_name": "Falcon 9 (External, 2026)",
        "provider": "SpaceX",
        "payload_leo_kg": 16666.67,
        "payload_gto_kg": 5500.0,
        "launch_price_usd_m": 70.0,
        "reusable": "Partial (1st stage)",
        "notes": "Single launch, max payload",
    },
    {
        "vehicle_name": "Falcon 9 (Internal)",
        "provider": "SpaceX",
        "payload_leo_kg": 17500.0,
        "payload_gto_kg": None,
        "launch_price_usd_m": 15.75,
        "reusable": "Partial (1st stage)",
        "notes": "Internal Starlink cost",
    },
    {
        "vehicle_name": "Starship (Optimistic)",
        "provider": "SpaceX",
        "payload_leo_kg": 200000.0,
        "payload_gto_kg": None,
        "launch_price_usd_m": 5.0,
        "reusable": "Full",
        "notes": "200t payload, $5M target",
    },
    {
        "vehicle_name": "Electron",
        "provider": "Rocket Lab",
        "payload_leo_kg": 300.0,
        "payload_gto_kg": None,
        "launch_price_usd_m": 7.5,
        "reusable": "Partial (experimental)",
        "notes": "",
    },
    {
        "vehicle_name": "Neutron",
        "provider": "Rocket Lab",
        "payload_leo_kg": 13000.0,
        "payload_gto_kg": None,
        "launch_price_usd_m": 70.0,
        "reusable": "Partial (1st stage)",
        "notes": "Base price; COGS $20–25M",
    },
]

# Phase 2: GCAT Historical Catalog URLs (Jonathan McDowell)
GCAT_SATCAT_URL = "https://planet4589.org/space/gcat/tsv/cat/satcat.tsv"
GCAT_SATCAT_100K_URL = "https://planet4589.org/space/gcat/tsv/cat/satcat100k.tsv"
GCAT_AUXCAT_URL = "https://planet4589.org/space/gcat/tsv/cat/auxcat.tsv"
GCAT_LAUNCHLOG_URL = "https://planet4589.org/space/gcat/tsv/derived/launchlog.tsv"
GCAT_LAUNCH_TSV_URL = "https://planet4589.org/space/gcat/tsv/launch/launch.tsv"

# Section 5: Default Seed Data (10 RSS feeds)
DEFAULT_FEEDS = [
    {
        "name": "Ars Technica (Space)",
        "category": "Core & Launches",
        "is_primary_source": 0,
        "url": "https://arstechnica.com/space/feed/",
    },
    {
        "name": "SpaceNews",
        "category": "Core & Launches",
        "is_primary_source": 0,
        "url": "https://spacenews.com/feed/",
    },
    {
        "name": "Spaceflight Now",
        "category": "Core & Launches",
        "is_primary_source": 0,
        "url": "https://spaceflightnow.com/feed/",
    },
    {
        "name": "Payload Space",
        "category": "Business",
        "is_primary_source": 0,
        "url": "https://payloadspace.com/feed/",
    },
    {
        "name": "European Spaceflight",
        "category": "Europe",
        "is_primary_source": 0,
        "url": "https://europeanspaceflight.com/feed/",
    },
    {
        "name": "China-in-Space",
        "category": "China",
        "is_primary_source": 0,
        "url": "https://www.china-in-space.com/feed",
    },
    {
        "name": "SpacePolicyOnline",
        "category": "Policy",
        "is_primary_source": 0,
        "url": "https://spacepolicyonline.com/feed/",
    },
    {
        "name": "The Space Review",
        "category": "Analysis",
        "is_primary_source": 0,
        "url": "https://www.thespacereview.com/articles.xml",
    },
    {
        "name": "NASA News Releases",
        "category": "Agency",
        "is_primary_source": 1,
        "url": "https://www.nasa.gov/news-release/feed/",
    },
    {
        "name": "ESA Top News",
        "category": "Agency",
        "is_primary_source": 1,
        "url": "https://www.esa.int/rssfeed/TopNews",
    },
    {
        "name": "UK Space Agency",
        "category": "Agency",
        "is_primary_source": 1,
        "url": "https://www.gov.uk/government/organisations/uk-space-agency.atom",
    },
]
