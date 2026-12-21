"""Offline deterministic auto-tagger for space companies, agencies, vehicles, and programs."""

from pathlib import Path
import re
from typing import Optional

from config import DB_PATH
from db.repository import create_entity, list_entities

# (canonical_name, entity_type, country, regex_patterns)
KNOWN_TAG_RULES: list[tuple[str, str, Optional[str], tuple[str, ...]]] = [
    ("ESA", "agency", "Europe", (r"\besa\b", r"european space agency")),
    ("NASA", "agency", "USA", (r"\bnasa\b",)),
    ("SpaceX", "company", "USA", (r"\bspacex\b", r"\bstarbase\b")),
    ("Blue Origin", "company", "USA", (r"blue origin",)),
    ("Rocket Lab", "company", "USA", (r"rocket lab",)),
    ("ULA", "company", "USA", (r"\bula\b", r"united launch alliance")),
    ("Arianespace", "company", "Europe", (r"arianespace",)),
    ("ISRO", "agency", "India", (r"\bisro\b",)),
    ("JAXA", "agency", "Japan", (r"\bjaxa\b",)),
    ("CNSA", "agency", "China", (r"\bcnsa\b", r"\bcasc\b", r"china national space")),
    ("Roscosmos", "agency", "Russia", (r"roscosmos",)),
    ("Space Force", "agency", "USA", (r"space force", r"\bussf\b")),
    ("Firefly Aerospace", "company", "USA", (r"firefly aerospace", r"\bfirefly\b")),
    ("Relativity Space", "company", "USA", (r"relativity space",)),
    ("LandSpace", "company", "China", (r"landspace",)),
    ("Galactic Energy", "company", "China", (r"galactic energy",)),
    ("Starship", "vehicle", "USA", (r"\bstarship\b", r"super heavy", r"raptor\s*[23]")),
    ("Falcon 9", "vehicle", "USA", (r"falcon\s*9", r"falcon heavy")),
    ("New Glenn", "vehicle", "USA", (r"new glenn",)),
    ("Vulcan", "vehicle", "USA", (r"\bvulcan\b",)),
    ("Ariane 6", "vehicle", "Europe", (r"ariane\s*6",)),
    ("Vega C", "vehicle", "Europe", (r"vega[\s-]c",)),
    ("Electron", "vehicle", "New Zealand", (r"\belectron\b",)),
    ("Neutron", "vehicle", "USA", (r"\bneutron\b",)),
    ("Long March", "vehicle", "China", (r"long march", r"\bcz-\d+")),
    ("SLS", "vehicle", "USA", (r"\bsls\b", r"space launch system")),
    ("Artemis", "program", "USA", (r"\bartemis\b",)),
    ("Starlink", "program", "USA", (r"\bstarlink\b",)),
    ("Kuiper", "program", "USA", (r"\bkuiper\b",)),
    ("ISS", "program", None, (r"\biss\b", r"international space station")),
    ("Tiangong", "program", "China", (r"\btiangong\b",)),
]


def detect_and_ensure_tags(
    text: str,
    feed_name: Optional[str] = None,
    db_path: Path = DB_PATH,
) -> list[int]:
    """Detect space tags in text/feed_name, ensure they exist in entities, and return their IDs."""
    haystack = f"{feed_name or ''} {text or ''}".strip()
    if not haystack:
        return []
    low = haystack.lower()

    existing = list_entities(status="active", db_path=db_path)
    by_lower: dict[str, int] = {e["name"].lower(): int(e["id"]) for e in existing}
    matched_ids: list[int] = []

    # 1. Match known space rules (auto-creating canonical entities if needed)
    for canonical, etype, country, patterns in KNOWN_TAG_RULES:
        if any(re.search(pat, low) for pat in patterns):
            eid = by_lower.get(canonical.lower())
            if eid is None:
                try:
                    eid = create_entity(
                        name=canonical,
                        entity_type=etype,
                        country=country,
                        db_path=db_path,
                    )
                    by_lower[canonical.lower()] = eid
                except Exception:
                    continue
            if eid not in matched_ids:
                matched_ids.append(eid)

    # 2. Also match any user-created custom entities already in SQLite
    for ent in existing:
        ename = ent["name"]
        if len(ename) < 2:
            continue
        eid = int(ent["id"])
        if eid in matched_ids:
            continue
        if re.search(rf"\b{re.escape(ename.lower())}\b", low):
            matched_ids.append(eid)

    return matched_ids
