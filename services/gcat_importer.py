"""Phase 2: Jonathan McDowell GCAT TSV catalog downloader & parser."""

import asyncio
import csv
from datetime import datetime, timezone
import io
import logging
from pathlib import Path
import re
from typing import Any, Optional

import httpx

from config import (
    DB_PATH,
    GCAT_AUXCAT_URL,
    GCAT_LAUNCH_TSV_URL,
    GCAT_LAUNCHLOG_URL,
    GCAT_SATCAT_100K_URL,
    GCAT_SATCAT_URL,
    USER_AGENT,
)
from db.repository import (
    count_gcat_objects,
    get_launch_history_count,
    get_setting,
    replace_gcat_objects,
    replace_launch_history,
    set_setting,
    upsert_launch_history,
)
from services.name_normalizer import (
    normalize_operator_name,
    normalize_state_name,
    resolve_launch_country,
)

logger = logging.getLogger(__name__)

_YEAR_RE = re.compile(r"(\d{4})")


def derive_constellation(name: str, owner: str) -> Optional[str]:
    """Tag megaconstellations from GCAT satellite name / owner."""
    low = f"{name} {owner}".lower()
    if "starlink" in low:
        return "Starlink"
    if "kuiper" in low or "amazon leo" in low:
        return "Kuiper"
    if "qianfan" in low or "g60" in low:
        return "Qianfan"
    if (
        "guowang" in low
        or "hulianwang" in low
        or "satnet" in low
        or "xingwang" in low
        or "whdw" in low
        or (owner or "").strip().upper() == "ZXW"
    ):
        return "Guowang"
    if "oneweb" in low:
        return "OneWeb"
    if "iridium" in low:
        return "Iridium"
    if "galileo" in low:
        return "Galileo"
    if "beidou" in low:
        return "BeiDou"
    if "glonass" in low or "uragan" in low:
        return "GLONASS"
    if "navstar" in low or "gps " in low:
        return "GPS"
    return None


def _parse_float(val: str) -> Optional[float]:
    cleaned = (val or "").strip().replace("?", "")
    if not cleaned or cleaned in ("-", "N/A"):
        return None
    try:
        num = float(cleaned)
        return num if num >= 0 else None
    except ValueError:
        return None


def _parse_year(ldate: str) -> Optional[int]:
    m = _YEAR_RE.search(ldate or "")
    return int(m.group(1)) if m else None


def _classify_object_type(raw_type: str) -> str:
    t = (raw_type or "").strip().upper()
    if t.startswith("P"):
        return "Payload"
    if t.startswith("R"):
        return "Rocket Body"
    if t.startswith("D"):
        return "Debris"
    if t.startswith("C"):
        return "Component"
    return "Other"


def parse_gcat_tsv_text(tsv_text: str) -> list[tuple]:
    """Parse Jonathan McDowell's satcat/auxcat TSV text into tuples ready for gcat_objects."""
    lines = tsv_text.splitlines()
    if not lines:
        return []

    header_idx = 0
    for idx, line in enumerate(lines[:10]):
        if "JCAT" in line and "\t" in line:
            header_idx = idx
            break

    header_line = lines[header_idx].lstrip("#")
    body_lines = [header_line] + [l for l in lines[header_idx + 1 :] if l and not l.startswith("#")]
    reader = csv.DictReader(io.StringIO("\n".join(body_lines)), delimiter="\t")

    records: list[tuple] = []
    for row in reader:
        jcat = (row.get("JCAT") or "").strip()
        if not jcat:
            continue
        launch_tag = (row.get("Launch_Tag") or "").strip()
        if not launch_tag:
            piece = (row.get("Piece") or "").strip()
            # e.g. '2025-085A' -> '2025-085'
            m_tag = re.match(r"^(\d{4}-\d{3})", piece)
            launch_tag = m_tag.group(1) if m_tag else ""
        ldate = (row.get("LDate") or "").strip()
        lyear = _parse_year(ldate) or _parse_year(launch_tag)
        name = (row.get("Name") or row.get("PLName") or "").strip()
        owner_raw = (row.get("Owner") or "").strip()
        state_raw = (row.get("State") or "").strip()
        vehicle = (row.get("LVType") or row.get("Launch_Vehicle") or "").strip()
        obj_type = _classify_object_type(row.get("Type") or "")
        orbit_class = (row.get("OpOrbit") or row.get("Orbit") or "").strip()
        status = (row.get("Status") or "").strip()
        mass_kg = _parse_float(row.get("Mass") or row.get("DryMass") or "")
        constellation = derive_constellation(name, owner_raw)
        owner = normalize_operator_name(owner_raw)
        state = normalize_state_name(state_raw)

        records.append(
            (
                jcat,
                launch_tag,
                ldate,
                lyear,
                name,
                owner,
                state,
                vehicle,
                obj_type,
                orbit_class,
                status,
                mass_kg,
                constellation,
            )
        )
    return records


def backfill_gcat_launch_vehicles(db_path: Path = DB_PATH) -> int:
    """Populate gcat_objects.launch_vehicle & launch_agency from launch_history."""
    from db.connection import db_session

    with db_session(db_path) as conn:
        # 1. Exact join via launch_tag (100% precision)
        conn.execute(
            """
            UPDATE gcat_objects
            SET launch_vehicle = (
                    SELECT lv_type FROM launch_history
                    WHERE launch_history.launch_tag = gcat_objects.launch_tag
                ),
                launch_agency = (
                    SELECT agency FROM launch_history
                    WHERE launch_history.launch_tag = gcat_objects.launch_tag
                )
            WHERE launch_tag IS NOT NULL AND launch_tag != ''
              AND EXISTS (
                    SELECT 1 FROM launch_history
                    WHERE launch_history.launch_tag = gcat_objects.launch_tag
                )
            """
        )
        by_date: dict[str, list[tuple[str, str, str, str]]] = {}
        for ldate, lv, mission, agency in conn.execute(
            "SELECT launch_date, lv_type, mission, agency FROM launch_history "
            "WHERE lv_type IS NOT NULL AND lv_type != ''"
        ).fetchall():
            d = (ldate or "")[:10]
            if len(d) == 10:
                by_date.setdefault(d, []).append(
                    (lv, agency or "", (mission or "").lower(), (agency or "").lower())
                )
        if not by_date:
            return 0

        updates: list[tuple[str, str, str]] = []
        for jcat, raw_ldate, name, constellation, owner in conn.execute(
            "SELECT jcat, launch_date, name, constellation, owner FROM gcat_objects "
            "WHERE launch_vehicle IS NULL OR launch_vehicle = '' "
            "   OR launch_agency IS NULL OR launch_agency = ''"
        ).fetchall():
            d = _normalize_launchlog_date(raw_ldate or "")[:10]
            cands = by_date.get(d)
            if not cands:
                continue
            chosen: tuple[str, str] | None = None
            if len(cands) == 1:
                chosen = (cands[0][0], cands[0][1])
            else:
                const_l = (constellation or "").lower()
                name_l = (name or "").lower()
                for lv, ag, m_l, _ in cands:
                    if const_l and (
                        const_l in m_l
                        or (const_l == "guowang" and ("xingwang" in m_l or "hulianwang" in m_l))
                        or (const_l == "qianfan" and ("qianfan" in m_l or "g60" in m_l))
                    ):
                        chosen = (lv, ag)
                        break
                if not chosen:
                    toks = name_l.split()
                    first_tok = toks[0] if toks else ""
                    if len(first_tok) >= 4:
                        for lv, ag, m_l, _ in cands:
                            if first_tok in m_l:
                                chosen = (lv, ag)
                                break
                if not chosen and owner:
                    ow_l = owner.lower()
                    for lv, ag, _, a_l in cands:
                        if ow_l[:3] == a_l[:3]:
                            chosen = (lv, ag)
                            break
                if not chosen:
                    chosen = (cands[0][0], cands[0][1])
            if chosen:
                updates.append((chosen[0], chosen[1], jcat))

        if updates:
            conn.executemany(
                "UPDATE gcat_objects SET launch_vehicle = ?, launch_agency = ? WHERE jcat = ?",
                updates,
            )
        return len(updates)


def import_gcat_tsv_text(tsv_text: str, db_path: Path = DB_PATH) -> int:
    """Parse GCAT TSV text and bulk-replace gcat_objects."""
    records = parse_gcat_tsv_text(tsv_text)
    if not records:
        return 0
    count = replace_gcat_objects(records, db_path=db_path)
    backfill_gcat_launch_vehicles(db_path=db_path)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    set_setting("last_sync_gcat", now_iso, db_path=db_path)
    return count


async def download_and_import_gcat(
    url: str = GCAT_SATCAT_URL, db_path: Path = DB_PATH
) -> dict[str, Any]:
    """Download Jonathan McDowell's satcat.tsv + satcat100k.tsv (post-Jul 2026 NORAD 100k+) + auxcat.tsv."""
    records: list[tuple] = []
    cond_headers: dict[str, str] = {}
    has_existing = count_gcat_objects(db_path=db_path) > 0
    if has_existing:
        prev_etag = get_setting("gcat_etag", "", db_path=db_path)
        prev_lm = get_setting("gcat_last_modified", "", db_path=db_path)
        if prev_etag:
            cond_headers["If-None-Match"] = prev_etag
        if prev_lm:
            cond_headers["If-Modified-Since"] = prev_lm
    new_etag: Optional[str] = None
    new_lm: Optional[str] = None
    try:
        async with httpx.AsyncClient(
            timeout=90.0,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            resp = await client.get(url, headers=cond_headers)
            if resp.status_code == 304 and has_existing:
                now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                await asyncio.to_thread(set_setting, "last_sync_gcat", now_iso, db_path)
                return {"ok": True, "count": count_gcat_objects(db_path=db_path), "unchanged": True, "error": None}
            resp.raise_for_status()
            new_etag = resp.headers.get("etag")
            new_lm = resp.headers.get("last-modified")
            records.extend(await asyncio.to_thread(parse_gcat_tsv_text, resp.text))
            for extra_url in (GCAT_SATCAT_100K_URL, GCAT_AUXCAT_URL):
                try:
                    r_ex = await client.get(extra_url)
                    if r_ex.status_code == 200:
                        records.extend(await asyncio.to_thread(parse_gcat_tsv_text, r_ex.text))
                except Exception as exc2:
                    logger.warning("Extra GCAT catalog %s skipped: %s", extra_url, exc2)
    except Exception as exc:
        logger.warning("GCAT download failed: %s", exc)
        return {"ok": False, "count": 0, "error": str(exc)}

    if not records:
        return {"ok": False, "count": 0, "error": "No records parsed"}
    count = await asyncio.to_thread(replace_gcat_objects, records, db_path)
    await asyncio.to_thread(backfill_gcat_launch_vehicles, db_path)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    await asyncio.to_thread(set_setting, "last_sync_gcat", now_iso, db_path)
    if new_etag:
        await asyncio.to_thread(set_setting, "gcat_etag", new_etag, db_path)
    if new_lm:
        await asyncio.to_thread(set_setting, "gcat_last_modified", new_lm, db_path)
    return {"ok": count > 0, "count": count, "error": None}


# ---------------------------------------------------------------------------
# Jonathan McDowell Historical Orbital Launch Log (launchlog.tsv, 1957-now)
# ---------------------------------------------------------------------------

_MONTH_MAP = {
    "jan": "01", "feb": "02", "mar": "03", "apr": "04",
    "may": "05", "jun": "06", "jul": "07", "aug": "08",
    "sep": "09", "oct": "10", "nov": "11", "dec": "12",
}
_LDATE_RE = re.compile(
    r"^\s*(\d{4})(?:\s+([A-Za-z]{3}))?(?:\s+(\d{1,2}))?(?:\s+(\d{2})(\d{2}))?"
)


def _normalize_launchlog_date(raw: str) -> str:
    """Convert McDowell '2026 Sep 28 1248:59' into sortable ISO '2026-09-28 12:48'."""
    m = _LDATE_RE.match(raw or "")
    if not m:
        return (raw or "").strip()
    yr, mon_s, day_s, hh, mm = m.groups()
    mon = _MONTH_MAP.get((mon_s or "").lower(), "00")
    day = f"{int(day_s):02d}" if day_s else "00"
    if hh and mm:
        return f"{yr}-{mon}-{day} {hh}:{mm}"
    if day != "00":
        return f"{yr}-{mon}-{day}"
    if mon != "00":
        return f"{yr}-{mon}"
    return yr


def _normalize_launch_outcome(launch_code: str, category: str) -> str:
    code = (launch_code or "").strip().upper()
    cat = (category or "").strip().upper()
    if code.startswith("OF") or "F" in code or cat.startswith("F"):
        return "Failure"
    if code.startswith("OS") or code.startswith("O") or "S" in code:
        return "Success"
    return "Success" if code else "Unknown"


def parse_launchlog_tsv_text(tsv_text: str) -> list[tuple]:
    """Parse McDowell's launchlog.tsv into one deduplicated row per orbital launch."""
    lines = tsv_text.splitlines()
    if not lines:
        return []

    header_idx = 0
    for idx, line in enumerate(lines[:15]):
        if "\t" in line and ("Launch_Tag" in line or "LV_Type" in line or "Launch_Date" in line):
            header_idx = idx
            break

    header_line = lines[header_idx].lstrip("#")
    body_lines = [header_line] + [l for l in lines[header_idx + 1 :] if l and not l.startswith("#")]
    reader = csv.DictReader(io.StringIO("\n".join(body_lines)), delimiter="\t")

    seen: dict[str, tuple] = {}
    for row in reader:
        tag = (row.get("Launch_Tag") or row.get("LaunchTag") or "").strip()
        if not tag:
            continue
        # Only keep orbital launches (skip suborbital if present)
        lcode = (row.get("Launch_Code") or "").strip()
        if lcode and lcode[0].upper() not in ("O", "D", "M", "H"):
            continue
        if tag in seen:
            continue

        raw_ldate = (row.get("Launch_Date") or row.get("LDate") or "").strip()
        ldate = _normalize_launchlog_date(raw_ldate)
        lyear = _parse_year(ldate) or _parse_year(tag)
        lv_type = (row.get("LV_Type") or row.get("LVType") or "").strip()
        variant = (row.get("Variant") or "").strip()
        if variant in ("-", ""):
            variant = ""
        flight_id = (row.get("Flight_ID") or row.get("Flight") or "").strip()
        if flight_id in ("-", ""):
            flight_id = ""
        mission = (
            row.get("Mission")
            or row.get("PLName")
            or row.get("Name")
            or ""
        ).strip()
        if mission in ("-", ""):
            mission = flight_id or lv_type or tag
        agency = normalize_operator_name(row.get("Agency") or row.get("Owner") or row.get("State") or "")
        site = (row.get("Launch_Site") or "").strip()
        lv_state = resolve_launch_country(
            row.get("LVState") or row.get("Launch_State") or row.get("State") or "",
            agency=agency,
            launch_site=site,
        )
        pad = (row.get("Launch_Pad") or "").strip()
        if pad in ("-", ""):
            pad = ""
        outcome = _normalize_launch_outcome(lcode, row.get("Category") or "")
        cat_raw = (row.get("Category") or "").strip().upper()
        # Mark HASTE and Starship pre-orbital test flights (Flight 13 and earlier) as suborbital
        is_suborbital = 0
        if lv_type.upper() == "HASTE":
            is_suborbital = 1
        elif lv_type.lower().startswith("starship"):
            if cat_raw == "SAT LEO S" or (ldate and ldate[:10] < "2026-09-01"):
                is_suborbital = 1

        seen[tag] = (
            tag,
            ldate,
            lyear,
            lv_type,
            variant,
            flight_id,
            mission,
            agency,
            lv_state,
            site,
            pad,
            outcome,
            is_suborbital,
        )
    return list(seen.values())


def import_launchlog_tsv_text(tsv_text: str, db_path: Path = DB_PATH) -> int:
    records = parse_launchlog_tsv_text(tsv_text)
    if not records:
        return 0
    count = replace_launch_history(records, db_path=db_path)
    backfill_gcat_launch_vehicles(db_path=db_path)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    set_setting("last_sync_launch_history", now_iso, db_path=db_path)
    return count


_STARSHIP_FLIGHT_RE = re.compile(r"starship\s+flight\s+(\d+)", re.IGNORECASE)


def parse_supplementary_from_launch_tsv(tsv_text: str) -> list[tuple]:
    """Extract all Rocket Lab HASTE flights and full-stack Starship flights from McDowell's launch.tsv."""
    lines = tsv_text.splitlines()
    if not lines:
        return []
    header_idx = 0
    for idx, line in enumerate(lines[:15]):
        if "\t" in line and "Launch_Tag" in line and "LV_Type" in line:
            header_idx = idx
            break
    header_line = lines[header_idx].lstrip("#")
    # Fast pre-filter before DictReader since launch.tsv has ~76k lines
    matched_lines = [
        l
        for l in lines[header_idx + 1 :]
        if l and not l.startswith("#") and ("haste" in l.lower() or "starship" in l.lower())
    ]
    if not matched_lines:
        return []
    reader = csv.DictReader(io.StringIO("\n".join([header_line] + matched_lines)), delimiter="\t")
    records: list[tuple] = []
    for row in reader:
        lv_type = (row.get("LV_Type") or "").strip()
        lv_low = lv_type.lower()
        is_haste = lv_type.upper() == "HASTE"
        # Include full-stack Starship flights only (exclude 2020-2021 single-stage 'Starship V1.0 Ship' hops)
        is_starship = lv_low.startswith("starship") and "ship" not in lv_low[8:]
        if not is_haste and not is_starship:
            continue

        tag = (row.get("Launch_Tag") or "").strip()
        if not tag:
            continue
        ldate = _normalize_launchlog_date((row.get("Launch_Date") or "").strip())
        lyear = _parse_year(ldate) or _parse_year(tag)
        variant = (row.get("Variant") or "").strip()
        if variant in ("-", ""):
            variant = ""
        flight_id = (row.get("Flight_ID") or "").strip()
        if flight_id in ("-", ""):
            flight_id = ""
        flight = (row.get("Flight") or "").strip()
        mission_raw = (row.get("Mission") or "").strip()
        parts = [p for p in (flight, mission_raw) if p and p != "-"]
        mission = " · ".join(parts) if parts else (flight_id or lv_type)
        site = (row.get("Launch_Site") or "").strip()
        pad = (row.get("Launch_Pad") or "").strip()
        if pad in ("-", ""):
            pad = ""
        lcode = (row.get("LaunchCode") or row.get("Launch_Code") or "").strip()
        cat_raw = (row.get("Category") or "").strip().upper()
        outcome = "Failure" if ("F" in lcode.upper()) else "Success"

        if is_haste:
            agency = normalize_operator_name(row.get("Agency") or "RLABU") or "Rocket Lab"
            records.append(
                (tag, ldate, lyear, "HASTE", variant, flight_id, mission, agency, "US", site, pad, outcome, 1)
            )
        else:
            # Skip non-spaceflight ground/atmospheric tests if any slip through
            if lcode.upper().startswith("A") or cat_raw in ("TEST", "EXPLOSION"):
                continue
            agency = normalize_operator_name(row.get("Agency") or "SPX") or "SpaceX"
            m_flt = _STARSHIP_FLIGHT_RE.search(flight)
            flt_num = int(m_flt.group(1)) if m_flt else None
            # Mark Flight 13 and earlier (and any 'Sat LEO S' transatmospheric flight) as suborbital
            is_sub = 1 if (
                (flt_num is not None and flt_num <= 13)
                or cat_raw == "SAT LEO S"
                or (flt_num is None and ldate and ldate[:10] < "2026-09-01")
            ) else 0
            records.append(
                (tag, ldate, lyear, lv_type, variant, flight_id, mission, agency, "US", site, pad, outcome, is_sub)
            )
    return records


def parse_haste_from_launch_tsv(tsv_text: str) -> list[tuple]:
    """Backwards-compatible wrapper returning HASTE + Starship supplementary flights."""
    return parse_supplementary_from_launch_tsv(tsv_text)


async def download_and_import_haste_launches(
    url: str = GCAT_LAUNCH_TSV_URL, db_path: Path = DB_PATH
) -> dict[str, Any]:
    """Download McDowell's launch.tsv and upsert all HASTE & Starship flights into launch_history."""
    try:
        async with httpx.AsyncClient(
            timeout=60.0,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            tsv_text = resp.text
    except Exception as exc:
        logger.warning("Supplementary launch.tsv download failed: %s", exc)
        return {"ok": False, "count": 0, "error": str(exc)}

    records = await asyncio.to_thread(parse_supplementary_from_launch_tsv, tsv_text)
    count = await asyncio.to_thread(upsert_launch_history, records, db_path)
    return {"ok": count > 0, "count": count, "error": None}


async def download_and_import_launchlog(
    url: str = GCAT_LAUNCHLOG_URL, db_path: Path = DB_PATH
) -> dict[str, Any]:
    """Download McDowell's launchlog.tsv (~1.5 MB) + all HASTE suborbital flights from launch.tsv."""
    cond_headers: dict[str, str] = {}
    has_existing = get_launch_history_count(db_path=db_path) > 0
    if has_existing:
        prev_etag = get_setting("launchlog_etag", "", db_path=db_path)
        prev_lm = get_setting("launchlog_last_modified", "", db_path=db_path)
        if prev_etag:
            cond_headers["If-None-Match"] = prev_etag
        if prev_lm:
            cond_headers["If-Modified-Since"] = prev_lm
    new_etag: Optional[str] = None
    new_lm: Optional[str] = None
    try:
        async with httpx.AsyncClient(
            timeout=60.0,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            resp = await client.get(url, headers=cond_headers)
            if resp.status_code == 304 and has_existing:
                return {
                    "ok": True,
                    "count": get_launch_history_count(db_path=db_path),
                    "unchanged": True,
                    "error": None,
                }
            resp.raise_for_status()
            new_etag = resp.headers.get("etag")
            new_lm = resp.headers.get("last-modified")
            tsv_text = resp.text
    except Exception as exc:
        logger.warning("Launch history download failed: %s", exc)
        return {"ok": False, "count": 0, "error": str(exc)}

    count = await asyncio.to_thread(import_launchlog_tsv_text, tsv_text, db_path)
    haste_res = await download_and_import_haste_launches(db_path=db_path)
    haste_n = haste_res.get("count", 0) if haste_res.get("ok") else 0
    if new_etag:
        await asyncio.to_thread(set_setting, "launchlog_etag", new_etag, db_path)
    if new_lm:
        await asyncio.to_thread(set_setting, "launchlog_last_modified", new_lm, db_path)
    return {
        "ok": count > 0,
        "count": count + max(0, haste_n - 1),
        "haste_count": haste_n,
        "error": None if count > 0 else "No records parsed",
    }
