"""Statistics page: Saved draggable/fullscreenable Modules + Quick Explorer ad-hoc chart lab."""

import copy
import json
import re
from typing import Any, Optional
import uuid

from nicegui import ui

from db.repository import (
    AGENCY_GROUPS,
    get_gcat_filter_options,
    get_launch_entities_by_country,
    get_setting,
    get_stats_data_version,
    query_launch_drilldown,
    query_statistics_series,
    set_setting,
)
from services.scheduler import run_gcat_sync_now
from ui.layout import build_layout

CHART_TYPES = {
    "bar": "Vertical Bar",
    "stacked_bar": "Stacked Bar",
    "horizontal_bar": "Horizontal Bar",
    "line": "Line",
    "area": "Area",
    "pie": "Pie",
    "donut": "Donut",
    "scatter": "Scatter",
}

DIMENSIONS = {
    "year": "Year",
    "years_since_first": "Years Since First Launch",
    "launch_vehicle": "Launch Vehicle / Rocket",
    "agency": "Launch Company / Agency",
    "state": "Country / State",
    "owner": "Satellite Operator / Owner",
    "constellation": "Constellation",
    "orbit_class": "Orbit Class",
    "status": "Object Status",
}

_TIME_DIMENSIONS = ("year", "years_since_first")
_LAUNCH_ONLY_METRICS = ("distinct_launches", "launch_failures")

METRICS = {
    "distinct_launches": "Orbital Launches",
    "launch_failures": "Launch Failures",
    "object_count": "Satellites / Objects",
    "active_count": "Active Satellites",
    "total_mass_tonnes": "Total Mass (Tonnes)",
    "avg_mass_kg": "Avg Object Mass (kg)",
}

COMPARE_MODES = {
    "none": "None (Single Series)",
    "launch_vehicle": "Rockets / Vehicles",
    "agency": "Launch Companies / Agencies",
    "state": "Countries / States",
    "constellation": "Constellations",
    "owner": "Satellite Operators",
    "orbit_class": "Orbit Classes",
}

SERIES_PALETTE = [
    "#38bdf8",  # sky
    "#f59e0b",  # amber
    "#22c55e",  # emerald
    "#a855f7",  # violet
    "#f43f5e",  # rose
    "#14b8a6",  # teal
    "#fb923c",  # orange
    "#60a5fa",  # blue
]

ACCENT_COLORS = {
    "#38bdf8": "Sky Blue",
    "#22c55e": "Emerald",
    "#f59e0b": "Amber",
    "#14b8a6": "Teal",
    "#a855f7": "Violet",
    "#f43f5e": "Rose",
}

PRESET_MODULES: list[dict[str, Any]] = [
    {
        "title": "Total Launches per Year",
        "chart_type": "bar",
        "dimension": "year",
        "metric": "distinct_launches",
        "year_from": 2000,
        "year_to": 2026,
        "compare_by": "none",
        "compare_values": [],
        "filter_state": "all",
        "filter_vehicle": "all",
        "filter_agency": "all",
        "filter_constellation": "all",
        "filter_orbit": "all",
        "active_only": False,
        "cumulative": False,
        "top_n": 12,
        "span": "half",
        "hidden": False,
        "color": "#38bdf8",
    },
    {
        "title": "Active Megaconstellation Satellites",
        "chart_type": "bar",
        "dimension": "constellation",
        "metric": "active_count",
        "year_from": 2015,
        "year_to": 2026,
        "compare_by": "none",
        "compare_values": [],
        "filter_state": "all",
        "filter_vehicle": "all",
        "filter_agency": "all",
        "filter_constellation": "any_mega",
        "filter_orbit": "all",
        "active_only": True,
        "cumulative": False,
        "top_n": 10,
        "span": "half",
        "hidden": False,
        "color": "#22c55e",
    },
    {
        "title": "Payload Mass to Orbit per Year (Tonnes)",
        "chart_type": "area",
        "dimension": "year",
        "metric": "total_mass_tonnes",
        "year_from": 2000,
        "year_to": 2026,
        "compare_by": "none",
        "compare_values": [],
        "filter_state": "all",
        "filter_vehicle": "all",
        "filter_agency": "all",
        "filter_constellation": "all",
        "filter_orbit": "all",
        "active_only": False,
        "cumulative": False,
        "top_n": 12,
        "span": "half",
        "hidden": False,
        "color": "#f59e0b",
    },
    {
        "title": "Top Launching Countries / States",
        "chart_type": "horizontal_bar",
        "dimension": "state",
        "metric": "distinct_launches",
        "year_from": 2010,
        "year_to": 2026,
        "compare_by": "none",
        "compare_values": [],
        "filter_state": "all",
        "filter_vehicle": "all",
        "filter_agency": "all",
        "filter_constellation": "all",
        "filter_orbit": "all",
        "active_only": False,
        "cumulative": False,
        "top_n": 12,
        "span": "half",
        "hidden": False,
        "color": "#14b8a6",
    },
    {
        "title": "Top Launch Vehicles (2015–2026)",
        "chart_type": "horizontal_bar",
        "dimension": "launch_vehicle",
        "metric": "distinct_launches",
        "year_from": 2015,
        "year_to": 2026,
        "compare_by": "none",
        "compare_values": [],
        "filter_state": "all",
        "filter_vehicle": "all",
        "filter_agency": "all",
        "filter_constellation": "all",
        "filter_orbit": "all",
        "active_only": False,
        "cumulative": False,
        "top_n": 12,
        "span": "half",
        "hidden": False,
        "color": "#38bdf8",
    },
    {
        "title": "Cumulative Starlink Satellites",
        "chart_type": "area",
        "dimension": "year",
        "metric": "object_count",
        "year_from": 2019,
        "year_to": 2026,
        "compare_by": "none",
        "compare_values": [],
        "filter_state": "all",
        "filter_vehicle": "all",
        "filter_agency": "all",
        "filter_constellation": "Starlink",
        "filter_orbit": "all",
        "active_only": False,
        "cumulative": True,
        "top_n": 12,
        "span": "half",
        "hidden": False,
        "color": "#a855f7",
    },
    {
        "title": "Share by Orbit Class",
        "chart_type": "donut",
        "dimension": "orbit_class",
        "metric": "object_count",
        "year_from": 2015,
        "year_to": 2026,
        "compare_by": "none",
        "compare_values": [],
        "filter_state": "all",
        "filter_vehicle": "all",
        "filter_agency": "all",
        "filter_constellation": "all",
        "filter_orbit": "all",
        "active_only": False,
        "cumulative": False,
        "top_n": 8,
        "span": "half",
        "hidden": False,
        "color": "#14b8a6",
    },
    {
        "title": "US vs China vs Russia Launches / Year",
        "chart_type": "line",
        "dimension": "year",
        "metric": "distinct_launches",
        "year_from": 2010,
        "year_to": 2026,
        "compare_by": "state",
        "compare_values": ["US", "China", "Russia"],
        "filter_state": "all",
        "filter_vehicle": "all",
        "filter_agency": "all",
        "filter_constellation": "all",
        "filter_orbit": "all",
        "active_only": False,
        "cumulative": False,
        "top_n": 12,
        "span": "full",
        "hidden": False,
        "color": "#38bdf8",
    },
]

# Quick Explorer one-click ad-hoc templates
EXPLORER_TEMPLATES: list[dict[str, Any]] = [
    {
        "label": "Rocket Launches",
        "icon": "rocket_launch",
        "cfg": {
            "title": "Electron Launches per Year",
            "chart_type": "bar",
            "dimension": "year",
            "metric": "distinct_launches",
            "year_from": 2017,
            "year_to": 2026,
            "compare_by": "none",
            "compare_values": [],
            "filter_vehicle": "Electron",
            "filter_agency": "all",
            "filter_state": "all",
            "filter_constellation": "all",
            "filter_orbit": "all",
            "active_only": False,
            "cumulative": False,
            "top_n": 15,
            "color": "#38bdf8",
        },
    },
    {
        "label": "Compare Rockets",
        "icon": "compare_arrows",
        "cfg": {
            "title": "Rocket Comparison: Falcon 9 vs Electron vs Chang Zheng 2D",
            "chart_type": "line",
            "dimension": "year",
            "metric": "distinct_launches",
            "year_from": 2015,
            "year_to": 2026,
            "compare_by": "launch_vehicle",
            "compare_values": ["Falcon 9", "Electron", "Chang Zheng 2D"],
            "filter_vehicle": "all",
            "filter_agency": "all",
            "filter_state": "all",
            "filter_constellation": "all",
            "filter_orbit": "all",
            "active_only": False,
            "cumulative": False,
            "top_n": 15,
            "color": "#38bdf8",
        },
    },
    {
        "label": "Companies",
        "icon": "business",
        "cfg": {
            "title": "Rocket Operators: SpaceX vs Rocket Lab vs Arianespace vs United Launch Alliance",
            "chart_type": "bar",
            "dimension": "year",
            "metric": "distinct_launches",
            "year_from": 2016,
            "year_to": 2026,
            "compare_by": "agency",
            "compare_values": ["SpaceX", "Rocket Lab", "Arianespace", "United Launch Alliance"],
            "filter_vehicle": "all",
            "filter_agency": "all",
            "filter_state": "all",
            "filter_constellation": "all",
            "filter_orbit": "all",
            "active_only": False,
            "cumulative": False,
            "top_n": 15,
            "color": "#f59e0b",
        },
    },
    {
        "label": "Countries",
        "icon": "public",
        "cfg": {
            "title": "Launches per Year: US vs China vs Russia vs India",
            "chart_type": "line",
            "dimension": "year",
            "metric": "distinct_launches",
            "year_from": 2010,
            "year_to": 2026,
            "compare_by": "state",
            "compare_values": ["US", "China", "Russia", "India"],
            "filter_vehicle": "all",
            "filter_agency": "all",
            "filter_state": "all",
            "filter_constellation": "all",
            "filter_orbit": "all",
            "active_only": False,
            "cumulative": False,
            "top_n": 15,
            "color": "#14b8a6",
        },
    },
    {
        "label": "Constellations",
        "icon": "trending_up",
        "cfg": {
            "title": "Cumulative Satellites Deployed by Megaconstellation",
            "chart_type": "area",
            "dimension": "year",
            "metric": "object_count",
            "year_from": 2019,
            "year_to": 2026,
            "compare_by": "constellation",
            "compare_values": ["Starlink", "OneWeb", "Kuiper", "Qianfan", "Guowang"],
            "filter_vehicle": "all",
            "filter_agency": "all",
            "filter_state": "all",
            "filter_constellation": "all",
            "filter_orbit": "all",
            "active_only": False,
            "cumulative": True,
            "top_n": 15,
            "color": "#22c55e",
        },
    },
    {
        "label": "Relative Ramp-Up",
        "icon": "timeline",
        "cfg": {
            "title": "Launch Cadence Since First Flight: Falcon 9 vs Electron",
            "chart_type": "line",
            "dimension": "years_since_first",
            "metric": "distinct_launches",
            "year_from": 2000,
            "year_to": 2026,
            "compare_by": "launch_vehicle",
            "compare_values": ["Falcon 9", "Electron"],
            "filter_vehicle": "all",
            "filter_agency": "all",
            "filter_state": "all",
            "filter_constellation": "all",
            "filter_orbit": "all",
            "active_only": False,
            "cumulative": False,
            "top_n": 15,
            "color": "#38bdf8",
        },
    },
    {
        "label": "Payload Mass",
        "icon": "scale",
        "cfg": {
            "title": "Cumulative Payload Mass to Orbit (Tonnes)",
            "chart_type": "area",
            "dimension": "year",
            "metric": "total_mass_tonnes",
            "year_from": 2005,
            "year_to": 2026,
            "compare_by": "state",
            "compare_values": ["US", "China", "Russia"],
            "filter_vehicle": "all",
            "filter_agency": "all",
            "filter_state": "all",
            "filter_constellation": "all",
            "filter_orbit": "all",
            "active_only": False,
            "cumulative": True,
            "top_n": 15,
            "color": "#a855f7",
        },
    },
]


def _load_saved_modules() -> list[dict[str, Any]]:
    raw = get_setting("statistics_modules_json")
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return parsed
        except Exception:
            pass
    defaults = []
    for preset in PRESET_MODULES[:4]:
        item = copy.deepcopy(preset)
        item["id"] = uuid.uuid4().hex[:8]
        defaults.append(item)
    _save_modules(defaults)
    return defaults


def _save_modules(modules: list[dict[str, Any]]) -> None:
    set_setting("statistics_modules_json", json.dumps(modules))


def _normalize_vehicle_list(fv: Any) -> list[str]:
    if not fv or fv == "all":
        return []
    if isinstance(fv, (list, tuple, set)):
        return [str(v).strip() for v in fv if str(v).strip() and str(v).strip() != "all"]
    s = str(fv).strip()
    return [] if (not s or s == "all") else [s]


def _vehicle_list_to_cfg(vals: list[str]) -> Any:
    if not vals:
        return "all"
    if len(vals) == 1:
        return vals[0]
    return list(vals)


def _common_rocket_family(names: list[str]) -> Optional[str]:
    """Return shared leading word prefix for a group of rocket variants (e.g. 'Starship', 'Chang Zheng')."""
    if len(names) < 2:
        return None
    split_names = [n.strip().split() for n in names if n.strip()]
    if len(split_names) < 2:
        return None
    prefix: list[str] = []
    for tokens in zip(*split_names):
        if len({t.lower() for t in tokens}) == 1:
            prefix.append(tokens[0])
        else:
            break
    if not prefix:
        return None
    return " ".join(prefix)


def _generate_auto_title(cfg: dict[str, Any]) -> str:
    """Build a natural, concise chart title from the current Statistics configuration."""
    dim = cfg.get("dimension") or "year"
    met = cfg.get("metric") or "distinct_launches"
    is_time = dim in _TIME_DIMENSIONS
    is_cum = bool(cfg.get("cumulative")) and is_time

    met_names = {
        "distinct_launches": "Launches",
        "launch_failures": "Launch Failures",
        "object_count": "Satellites",
        "active_count": "Active Satellites",
        "total_mass_tonnes": "Payload Mass (Tonnes)",
        "avg_mass_kg": "Avg Payload Mass (kg)",
    }
    met_lbl = met_names.get(met, "Launches")
    if is_cum:
        met_lbl = f"Cumulative {met_lbl}"

    dim_suffixes = {
        "year": "per Year",
        "years_since_first": "by Years Since First Launch",
        "launch_vehicle": "by Rocket",
        "agency": "by Company",
        "state": "by Country",
        "owner": "by Operator",
        "constellation": "by Constellation",
        "orbit_class": "by Orbit Class",
        "status": "by Status",
    }
    dim_sfx = dim_suffixes.get(dim, "")

    cmp_by = cfg.get("compare_by") or "none"
    cmp_vals = [str(v) for v in (cfg.get("compare_values") or []) if str(v).strip()]
    subject = ""
    if cmp_by != "none" and cmp_vals:
        if len(cmp_vals) <= 3:
            subject = " vs ".join(cmp_vals)
        else:
            fam = _common_rocket_family(cmp_vals) if cmp_by == "launch_vehicle" else None
            if fam:
                subject = f"{fam} ({len(cmp_vals)} Variants)"
            else:
                subject = f"{cmp_vals[0]} vs {cmp_vals[1]} (+{len(cmp_vals) - 2})"
    else:
        subj_parts: list[str] = []
        fv_list = _normalize_vehicle_list(cfg.get("filter_vehicle"))
        if len(fv_list) == 1:
            subj_parts.append(fv_list[0])
        elif len(fv_list) > 1:
            fam = _common_rocket_family(fv_list)
            if fam:
                subj_parts.append(fam)
            elif len(fv_list) == 2:
                subj_parts.append(f"{fv_list[0]} & {fv_list[1]}")
            else:
                subj_parts.append(f"{fv_list[0]} & {len(fv_list) - 1} More Rockets")
        fa = cfg.get("filter_agency") or "all"
        if fa != "all":
            subj_parts.append(str(fa))
        fs = cfg.get("filter_state") or "all"
        if fs != "all":
            subj_parts.append(str(fs))
        fc = cfg.get("filter_constellation") or "all"
        if fc != "all":
            subj_parts.append("Megaconstellations" if fc == "any_mega" else str(fc))
        subject = " · ".join(subj_parts)

    if subject:
        base = f"{subject} {met_lbl}"
    else:
        base = f"Total {met_lbl}" if dim in _TIME_DIMENSIONS else met_lbl

    title = f"{base} {dim_sfx}".strip()
    if bool(cfg.get("split_outcome")) and met == "distinct_launches" and cmp_by == "none":
        title = f"{title} (Success / Failure)"
    return title


def _module_subtitle(cfg: dict[str, Any]) -> str:
    if cfg.get("dimension") == "years_since_first":
        parts = ["Relative to first launch (Yr 0+)"]
    else:
        parts = [f"{cfg.get('year_from', 2000)}–{cfg.get('year_to', 2026)}"]
    met_lbl = METRICS.get(cfg.get("metric") or "", "Metric")
    is_time_dim = (cfg.get("dimension") or "year") in _TIME_DIMENSIONS
    if cfg.get("cumulative") and is_time_dim:
        met_lbl = f"Cumulative {met_lbl}"
    parts.append(met_lbl)

    cmp_by = cfg.get("compare_by") or "none"
    cmp_vals = cfg.get("compare_values") or []
    if cmp_by != "none" and cmp_vals:
        if len(cmp_vals) <= 5:
            parts.append(" vs ".join(str(v) for v in cmp_vals))
        else:
            parts.append(" vs ".join(str(v) for v in cmp_vals[:4]) + f" +{len(cmp_vals) - 4} more")
    else:
        fv_list = _normalize_vehicle_list(cfg.get("filter_vehicle"))
        if len(fv_list) == 1:
            parts.append(fv_list[0])
        elif len(fv_list) > 1:
            if len(fv_list) <= 3:
                parts.append(" + ".join(fv_list))
            else:
                parts.append(f"{fv_list[0]}, {fv_list[1]} +{len(fv_list) - 2} rockets")
        if (cfg.get("filter_agency") or "all") != "all":
            parts.append(str(cfg["filter_agency"]))
        if (cfg.get("filter_state") or "all") != "all":
            parts.append(str(cfg["filter_state"]))
        fc = cfg.get("filter_constellation") or "all"
        if fc != "all":
            parts.append("Megaconstellations" if fc == "any_mega" else str(fc))
        if (cfg.get("filter_orbit") or "all") != "all":
            parts.append(str(cfg["filter_orbit"]))
    if cfg.get("include_haste") and (cfg.get("metric") or "") in _LAUNCH_ONLY_METRICS:
        parts.append("incl. HASTE")
    if cfg.get("active_only") and (cfg.get("metric") or "") not in _LAUNCH_ONLY_METRICS:
        parts.append("Active satellites only")
    return " · ".join(parts)


def _should_show_haste_toggle(cfg: dict[str, Any]) -> bool:
    """Show 'Include HASTE' switch only when plotting launches for Electron or Rocket Lab."""
    if (cfg.get("metric") or "distinct_launches") not in _LAUNCH_ONLY_METRICS:
        return False
    if "Electron" in _normalize_vehicle_list(cfg.get("filter_vehicle")):
        return True
    if (cfg.get("filter_agency") or "") == "Rocket Lab":
        return True
    cmp_vals = cfg.get("compare_values") or []
    return "Electron" in cmp_vals or "Rocket Lab" in cmp_vals


def _should_show_starship_sub_toggle(cfg: dict[str, Any]) -> bool:
    """Show 'Include Starship suborbital' switch when viewing launches that could include Starship."""
    if (cfg.get("metric") or "distinct_launches") not in _LAUNCH_ONLY_METRICS:
        return False
    cmp_by = cfg.get("compare_by") or "none"
    cmp_vals = [str(v) for v in (cfg.get("compare_values") or [])]
    if cmp_by != "none":
        if cmp_by == "launch_vehicle":
            return any(v.lower().startswith("starship") for v in cmp_vals)
        if cmp_by == "agency":
            return "SpaceX" in cmp_vals
        if cmp_by == "state":
            return "US" in cmp_vals
        return False
    fv_list = _normalize_vehicle_list(cfg.get("filter_vehicle"))
    if fv_list and not any(v.lower().startswith("starship") for v in fv_list):
        return False
    fa = cfg.get("filter_agency") or "all"
    if fa != "all" and fa != "SpaceX":
        return False
    fs = cfg.get("filter_state") or "all"
    if fs != "all" and fs != "US":
        return False
    return True


AGENCY_ACRONYM_GLOSSARY: dict[str, str] = {
    # Grouped buckets
    "NASA": "Grouped: All NASA centers (Goddard, Space Shuttle, Glenn, Marshall, Langley)",
    "US Military": "Grouped: All US military branches (USAF, USSF, Army ABMA, Navy NRL/NOTS, AFSMC squadrons, RSLP)",
    "China Aerospace (CASC)": "Grouped: CALT, SAST, CGWIC/CALT, CGWIC/SAST, and China Rocket",
    "Northrop Grumman (All)": "Grouped: Northrop Grumman, Orbital Sciences, Orbital ATK (OATKC), NGISD, NGISC",
    "United Launch Alliance (All)": "Grouped: United Launch Alliance + ULA Defense (ULAD)",
    "JAXA (All)": "Grouped: JAXA + legacy Japanese agencies (NASDA, ISAS)",
    "Russian Military Space Forces": "Grouped: Russian Aerospace Forces, Space Forces, Aerospace Defence Forces, Strategic Rocket Forces, Kosmotras, Navy",
    # US commercial & government acronyms
    "ILSL": "International Launch Services (Lockheed Martin Atlas commercial)",
    "SEALP": "Sea Launch (Pacific Ocean ocean-platform launches)",
    "SEALC": "Sea Launch (Cayman Islands operating entity)",
    "10ADS": "10th Aerospace Defense Squadron (US Air Force)",
    "2SLS/AFSMC": "2nd Space Launch Squadron / US Air Force Space & Missile Systems Center",
    "3SLS/AFSMC": "3rd Space Launch Squadron / US Air Force Space & Missile Systems Center",
    "4SLS/AFSMC": "4th Space Launch Squadron / US Air Force Space & Missile Systems Center",
    "GDCLS": "General Dynamics Commercial Launch Services (Atlas)",
    "MMCLS": "Martin Marietta Commercial Launch Services (Titan)",
    "MMA": "Martin Marietta Astronautics",
    "RSLP": "Rocket Systems Launch Program (USAF / USSF Minotaur launches)",
    "ABMA": "US Army Ballistic Missile Agency",
    "NRL": "US Naval Research Laboratory (Vanguard)",
    "AFSC": "US Air Force Systems Command",
    "AFSSD2": "US Air Force Space Systems Division",
    "S4300": "4300th Support Squadron (US Air Force)",
    "AFSPC": "US Air Force Space Command",
    "MSC/AFSSD": "Manned Spacecraft Center / US Air Force Space Systems Division",
    "ELUS": "Eurockot Launch Services (US commercial launches)",
    "NOTS": "US Naval Ordnance Test Station",
    "VORB": "Virgin Orbit (LauncherOne)",
    "ULAD": "United Launch Alliance — Defense / NSSL missions",
    "BLOR": "Blue Origin (New Glenn)",
    "NGISD": "Northrop Grumman Innovation Systems — Defense",
    "NGISC": "Northrop Grumman Innovation Systems — Commercial",
    "OATKC": "Orbital ATK — Commercial",
    "ABLSS": "ABL Space Systems (RS1)",
    "AFORS/SAND": "US Air Force Operationally Responsive Space / Sandia",
    "EER": "EER Systems (Conestoga)",
    "MICOM/WRE": "US Army Missile Command / Weapons Research Establishment",
    "RELSP": "Relativity Space (Terran 1)",
    "S394I": "394th ICBM Test Maintenance Squadron (US Air Force)",
    # International acronyms
    "ELDO": "European Launcher Development Organisation (predecessor to ESA)",
    "CGWIC/CALT": "China Great Wall Industry Corp / China Academy of Launch Vehicle Technology",
    "CGWIC/SAST": "China Great Wall Industry Corp / Shanghai Academy of Spaceflight Technology",
    "PLA2AC": "People's Liberation Army Second Artillery Corps (China)",
    "CASIC4A": "China Aerospace Science & Industry Corp — 4th Academy",
    "DFK": "ExPace / Dongfanghong Commercial Launch (China)",
    "LYK": "LinkSpace / Chinese commercial launch entity",
    "NSIL": "NewSpace India Limited (ISRO commercial arm)",
    "SKYRT": "Skyroot Aerospace (India)",
    "SPONE": "Space One (Japan — Kairos rocket)",
    "RSC": "Rocket Systems Corporation (Japan)",
    "IRGC": "Islamic Revolutionary Guard Corps (Iran)",
    "CRA": "Centro Ricerche Aerospaziali (Italy — San Marco platform)",
    "KCST": "Korean Committee of Space Technology (North Korea)",
    "UNKSR": "Russian Federal Space Agency (legacy GCAT code)",
    "RAKA": "Russian Aviation and Space Agency (Rosaviakosmos)",
    "RKA": "Russian Space Agency (1992–1999)",
    "KTRAS/RVSNR": "Kosmotras / Russian Strategic Rocket Forces (Dnepr)",
    "EUROK": "Eurockot Launch Services (Rockot)",
    "VMFR": "Russian Navy (Volna / Shtil submarine launches)",
    "SIS": "Sea Launch / Energia",
    "SIS/ELUS": "Sea Launch / Eurockot joint commercial",
    "MVS": "Soviet Navy (Ministry of Defense)",
}


_STATS_CHART_CACHE: dict[str, dict[str, Any]] = {}
_STATS_CACHE_MAX = 64


def _cached_query_statistics(cfg: dict[str, Any]) -> dict[str, Any]:
    """Cache Statistics query results keyed by query config + data version (invalidated on GCAT/history sync)."""
    q_fields = {
        k: cfg.get(k)
        for k in (
            "dimension",
            "metric",
            "year_from",
            "year_to",
            "compare_by",
            "compare_values",
            "filter_state",
            "filter_vehicle",
            "filter_agency",
            "filter_owner",
            "filter_constellation",
            "filter_orbit",
            "filter_outcome",
            "active_only",
            "cumulative",
            "include_haste",
            "include_starship_suborbital",
            "split_outcome",
            "top_n",
        )
    }
    key = f"{get_stats_data_version()}|{json.dumps(q_fields, sort_keys=True, default=str)}"
    hit = _STATS_CHART_CACHE.get(key)
    if hit is not None:
        return hit
    res = query_statistics_series(cfg)
    if len(_STATS_CHART_CACHE) >= _STATS_CACHE_MAX:
        _STATS_CHART_CACHE.pop(next(iter(_STATS_CHART_CACHE)))
    _STATS_CHART_CACHE[key] = res
    return res


def _should_show_split_outcome_toggle(cfg: dict[str, Any]) -> bool:
    """Show 'Success / Failure' stacked toggle for single-series orbital launch charts."""
    return (
        (cfg.get("metric") or "distinct_launches") == "distinct_launches"
        and (cfg.get("compare_by") or "none") == "none"
    )


def _build_echart_option(cfg: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    ctype = cfg.get("chart_type") or "bar"
    base_color = cfg.get("color") or "#38bdf8"
    labels = result.get("labels") or []
    raw_series = result.get("series") or []
    is_stacked_outcome = bool(result.get("stacked_outcome"))

    # When comparing multiple series, hide entities with 0 across the entire selected range
    # so old/inactive agencies don't clutter the legend, shrink bar widths, or spam tooltips.
    if len(raw_series) > 1 and not is_stacked_outcome:
        non_zero = [
            s for s in raw_series if any((v or 0) > 0 for v in (s.get("values") or []))
        ]
        series_data = non_zero if non_zero else raw_series
    else:
        series_data = raw_series

    is_multi = len(series_data) > 1

    base_tooltip: dict[str, Any] = {
        "backgroundColor": "rgba(15, 23, 42, 0.96)",
        "borderColor": "#334155",
        "textStyle": {"color": "#f8fafc", "fontSize": 12},
        "confine": True,
        "order": "valueDesc",
    }

    # Build compact glossary map only for names present in this chart (for legend & hover tooltips)
    chart_glossary = {
        s["name"]: AGENCY_ACRONYM_GLOSSARY[s["name"]]
        for s in series_data
        if s.get("name") in AGENCY_ACRONYM_GLOSSARY
    }
    for lbl in labels:
        if lbl in AGENCY_ACRONYM_GLOSSARY:
            chart_glossary[lbl] = AGENCY_ACRONYM_GLOSSARY[lbl]
    glossary_js = json.dumps(chart_glossary)

    scroll_legend_style: dict[str, Any] = {
        "type": "scroll",
        "textStyle": {"color": "#cbd5e1", "fontSize": 11},
        "pageIconColor": "#38bdf8",
        "pageIconInactiveColor": "#475569",
        "pageTextStyle": {"color": "#94a3b8", "fontSize": 11},
        "pageIconSize": 12,
        "tooltip": {
            "show": True,
            "confine": True,
            "backgroundColor": "rgba(15, 23, 42, 0.96)",
            "borderColor": "#38bdf8",
            "textStyle": {"color": "#f8fafc", "fontSize": 12},
            ":formatter": (
                f"(p) => {{"
                f" const g = {glossary_js};"
                f" const desc = g[p.name];"
                f" return desc ? `<div style='font-weight:700;margin-bottom:2px;'>${{p.name}}</div><div style='opacity:0.85;max-width:300px;white-space:normal;'>${{desc}}</div>` : p.name;"
                f"}}"
            ),
        },
    }

    if ctype in ("pie", "donut") and not is_multi:
        vals = series_data[0]["values"] if series_data else []
        radius = ["44%", "74%"] if ctype == "donut" else "72%"
        return {
            "animation": False,
            "color": SERIES_PALETTE,
            "tooltip": {**base_tooltip, "trigger": "item", "formatter": "{b}: {c} ({d}%)"},
            "legend": {
                **scroll_legend_style,
                "bottom": 0,
                "left": 12,
                "right": 12,
                "textStyle": {"color": "#94a3b8", "fontSize": 11},
            },
            "series": [
                {
                    "name": series_data[0]["name"] if series_data else "Value",
                    "type": "pie",
                    "radius": radius,
                    "center": ["50%", "44%"],
                    "data": [{"name": l, "value": v} for l, v in zip(labels, vals)],
                    "label": {"color": "#cbd5e1", "fontSize": 11},
                }
            ],
        }

    if ctype == "horizontal_bar" and (not is_multi or is_stacked_outcome):
        rev_labels = list(reversed(labels))
        h_series = []
        for idx, s in enumerate(series_data):
            col = s.get("color") or (SERIES_PALETTE[idx % len(SERIES_PALETTE)] if is_multi else base_color)
            s_item: dict[str, Any] = {
                "name": s["name"],
                "type": "bar",
                "data": list(reversed(s["values"])),
                "itemStyle": {"color": col},
            }
            if is_stacked_outcome:
                s_item["stack"] = "outcome"
            else:
                s_item["itemStyle"]["borderRadius"] = [0, 4, 4, 0]
            h_series.append(s_item)
        h_opt: dict[str, Any] = {
            "animation": False,
            "tooltip": {**base_tooltip, "trigger": "axis"},
            "grid": {"left": 115, "right": 28, "bottom": 26, "top": 34 if is_stacked_outcome else 14},
            "xAxis": {
                "type": "value",
                "axisLabel": {"color": "#94a3b8"},
                "splitLine": {"lineStyle": {"color": "rgba(148,163,184,0.12)"}},
            },
            "yAxis": {
                "type": "category",
                "data": rev_labels,
                "axisLabel": {"color": "#cbd5e1", "fontSize": 11},
            },
            "series": h_series,
        }
        if is_stacked_outcome:
            h_opt["legend"] = {"top": 4, "textStyle": {"color": "#cbd5e1", "fontSize": 11}}
        return h_opt

    echart_series: list[dict[str, Any]] = []
    for idx, s in enumerate(series_data):
        col = s.get("color") or (SERIES_PALETTE[idx % len(SERIES_PALETTE)] if is_multi else base_color)
        s_obj: dict[str, Any] = {
            "name": s["name"],
            "data": s["values"],
            "itemStyle": {"color": col},
        }
        if ctype in ("bar", "stacked_bar", "horizontal_bar") or is_stacked_outcome:
            if ctype == "area" and is_stacked_outcome:
                s_obj["type"] = "line"
                s_obj["stack"] = "outcome"
                s_obj["smooth"] = True
                s_obj["symbolSize"] = 5
                s_obj["lineStyle"] = {"width": 2, "color": col}
                s_obj["areaStyle"] = {"opacity": 0.35, "color": col}
            else:
                s_obj["type"] = "bar"
                if ctype == "stacked_bar" or is_stacked_outcome:
                    s_obj["stack"] = "outcome" if is_stacked_outcome else "total"
                else:
                    s_obj["itemStyle"]["borderRadius"] = [4, 4, 0, 0]
        elif ctype == "line":
            s_obj["type"] = "line"
            s_obj["smooth"] = True
            s_obj["symbolSize"] = 6
            s_obj["lineStyle"] = {"width": 2.5, "color": col}
        elif ctype == "area":
            s_obj["type"] = "line"
            s_obj["smooth"] = True
            s_obj["symbolSize"] = 5
            s_obj["lineStyle"] = {"width": 2, "color": col}
            s_obj["areaStyle"] = {"opacity": 0.22 if is_multi else 0.28, "color": col}
        elif ctype == "scatter":
            s_obj["type"] = "scatter"
            s_obj["symbolSize"] = 10
        else:
            s_obj["type"] = "bar"
        echart_series.append(s_obj)

    has_long_labels = any(len(str(l)) > 7 for l in labels)
    rotate_deg = 25 if (len(labels) > 10 or has_long_labels) else 0
    bottom_pad = 64 if has_long_labels else (46 if len(labels) > 10 else 32)
    axis_tooltip: dict[str, Any] = {
        **base_tooltip,
        "trigger": "axis" if ctype != "scatter" else "item",
    }
    if (len(echart_series) > 6 or chart_glossary) and ctype != "scatter":
        axis_tooltip[":formatter"] = (
            "(params) => {"
            " if (!Array.isArray(params) || !params.length) return '';"
            f" const g = {glossary_js};"
            " const rawList = params.length > 6"
            "   ? params.filter(p => Number(p.value || 0) > 0).sort((a, b) => Number(b.value || 0) - Number(a.value || 0))"
            "   : params;"
            " const hdrLbl = params[0].axisValueLabel;"
            " const hdrDesc = g[hdrLbl] ? `<div style='font-size:11px;opacity:0.75;margin-top:1px;max-width:300px;white-space:normal;'>${g[hdrLbl]}</div>` : '';"
            " const header = `<div style='font-weight:700;margin-bottom:4px;'>${hdrLbl}${hdrDesc}</div>`;"
            " if (!rawList.length) return header + '<div style=\"opacity:0.65\">No activity</div>';"
            " const shown = rawList.slice(0, 15).map(p => {"
            "   const d = g[p.seriesName];"
            "   const nameHtml = d ? `${p.seriesName} <span style='opacity:0.65;font-size:11px;'>(${d.replace(/^Grouped:\\s*/,'').slice(0,42)}${d.length>42?'…':''})</span>` : p.seriesName;"
            "   return `<div style='display:flex;justify-content:space-between;gap:14px;'>"
            "     <span>${p.marker}${nameHtml}</span>"
            "     <span style='font-weight:600;font-family:monospace;'>${p.value}</span>"
            "   </div>`;"
            " }).join('');"
            " const extra = rawList.length > 15"
            "   ? `<div style='opacity:0.65;margin-top:3px;font-size:11px;'>+${rawList.length - 15} more</div>` : '';"
            " return header + shown + extra;"
            "}"
        )

    opt: dict[str, Any] = {
        "animation": False,
        "tooltip": axis_tooltip,
        "grid": {
            "left": 62,
            "right": 24,
            "bottom": bottom_pad,
            "top": 42 if is_multi else 20,
        },
        "xAxis": {
            "type": "category",
            "data": labels,
            "axisLabel": {"color": "#94a3b8", "rotate": rotate_deg},
        },
        "yAxis": {
            "type": "value",
            "axisLabel": {"color": "#94a3b8"},
            "splitLine": {"lineStyle": {"color": "rgba(148,163,184,0.12)"}},
        },
        "series": echart_series,
    }
    if is_multi:
        opt["legend"] = {
            **scroll_legend_style,
            "top": 4,
            "left": 12,
            "right": 12,
        }
    return opt


def _compare_options_for_mode(mode: str, opts: dict[str, list[str]]) -> list[str]:
    if mode == "launch_vehicle":
        return opts.get("vehicles") or []
    if mode == "agency":
        return opts.get("agencies") or []
    if mode == "state":
        return opts.get("states") or []
    if mode == "constellation":
        return opts.get("constellations") or []
    if mode == "owner":
        return opts.get("owners") or []
    if mode == "orbit_class":
        return opts.get("orbits") or []
    return []


_SEARCH_ALIASES: dict[str, tuple[str, ...]] = {
    "ula": ("united launch alliance",),
    "esa": ("european space agency",),
    "isro": ("indian space research organisation",),
    "jaxa": ("japan aerospace exploration agency", "japan space agency"),
    "cnes": ("french space agency",),
    "cnsa": ("china",),
    "casc": ("china aerospace",),
    "usaf": ("us air force",),
    "ussf": ("us space force",),
    "mhi": ("mitsubishi heavy industries",),
    "rfa": ("rocket factory augsburg",),
    "rl": ("rocket lab",),
    "spx": ("spacex",),
    "bo": ("blue origin",),
    "cz": ("chang zheng",),
    "lm": ("chang zheng",),
    "long march": ("chang zheng",),
    "f9": ("falcon 9",),
    "fh": ("falcon heavy",),
    "ng": ("new glenn",),
}


def _option_matches_query(option: str, q: str) -> bool:
    opt_low = option.lower()
    if q in opt_low:
        return True
    # Match word-initials acronym (e.g. "ula" -> "United Launch Alliance", "esa" -> "European Space Agency")
    if len(q) >= 2:
        tokens = [t for t in re.split(r"[\s\-_/()]+", opt_low) if t]
        initials = "".join(t[0] for t in tokens if t[0].isalnum())
        if q in initials:
            return True
    # Match common space-industry abbreviations / aliases
    for alias, targets in _SEARCH_ALIASES.items():
        if q == alias or (len(q) >= 2 and alias.startswith(q)):
            if any(t in opt_low for t in targets):
                return True
    return False


class _CheckboxPicker:
    """Reusable searchable checkbox multi-select popover (ideal for selecting many rockets)."""

    def __init__(
        self,
        label: str,
        options: list[str],
        initial_selected: list[str],
        empty_label: str = "All",
        search_placeholder: str = "Search…",
        on_change: Any = None,
        btn_classes: str = "min-w-[180px]",
    ) -> None:
        self._label = label
        self._options: list[str] = list(options)
        self._selected: list[str] = [v for v in initial_selected if v in self._options]
        self._empty_label = empty_label
        self._is_all_filter = empty_label.strip().lower().startswith("all")
        self._on_change = on_change
        self._search_text = ""
        self._visible_limit = 80

        self.container = ui.row().classes("items-center")
        with self.container:
            self._btn = ui.button(
                self._format_btn_text(),
                icon="checklist",
            ).props("outline dense no-caps color=grey-3 align=left").classes(
                f"h-10 px-3 border border-slate-600/70 bg-black/20 hover:border-sky-400/70 {btn_classes}"
            )
            with self._btn:
                self._tooltip = ui.tooltip(self._format_tooltip())
                with ui.menu().props("anchor='bottom left' self='top left'").classes(
                    "bg-[#14171c] border border-slate-700/90 shadow-2xl rounded-lg p-0"
                ) as self._menu:
                    with ui.column().classes("w-80 p-3 gap-2 bg-[#14171c]"):
                        with ui.row().classes("w-full items-center justify-between gap-2"):
                            self._hdr_lbl = ui.label(self._label).classes(
                                "text-xs font-bold uppercase tracking-wider text-sky-300"
                            )
                            with ui.row().classes("items-center gap-1.5"):
                                self._cnt_badge = ui.badge(
                                    self._format_badge_text(), color="primary"
                                ).classes("text-[11px] font-mono")
                                ui.button(
                                    "Done", on_click=self._menu.close
                                ).props("flat dense no-caps size=xs color=sky")

                        self._select_all_btn = None
                        if self._is_all_filter:
                            self._select_all_btn = ui.button(
                                f"Show All {self._label}",
                                icon="select_all",
                                on_click=self._choose_all_mode,
                            ).props("unelevated dense no-caps size=sm color=primary").classes(
                                "w-full font-semibold"
                            )

                        self._search_inp = ui.input(
                            placeholder=search_placeholder,
                            on_change=self._on_search_change,
                        ).props("outlined dense clearable debounce=80").classes("w-full")

                        with ui.row().classes("w-full items-center gap-1.5 flex-wrap"):
                            self._sel_match_btn = ui.button(
                                "Select Matching",
                                icon="done_all",
                                on_click=self._select_matching,
                            ).props("outline dense no-caps size=xs color=positive")
                            ui.button(
                                "Deselect",
                                icon="remove_done",
                                on_click=self._deselect_matching,
                            ).props("outline dense no-caps size=xs color=amber")
                            if not self._is_all_filter:
                                ui.button(
                                    "Clear All",
                                    icon="clear",
                                    on_click=self._clear_all,
                                ).props("flat dense no-caps size=xs color=grey-4")

                        self._list_box = ui.column().classes(
                            "w-full max-h-64 overflow-y-auto gap-0.5 pr-1 border-t border-slate-700/60 pt-1.5"
                        )
            self._sync_all_btn_style()
            self._menu.on("before-show", lambda _: self._render_list())

    def _format_badge_text(self) -> str:
        if not self._selected and self._is_all_filter:
            return "All"
        return f"{len(self._selected)} selected"

    def _sync_all_btn_style(self) -> None:
        if self._select_all_btn is None:
            return
        if not self._selected:
            self._select_all_btn.props("unelevated color=primary", remove="outline")
            self._select_all_btn.set_text(f"Showing All {self._label} ✓")
        else:
            self._select_all_btn.props("outline color=sky", remove="unelevated color=primary")
            self._select_all_btn.set_text(f"Select All {self._label}")

    def _choose_all_mode(self) -> None:
        if self._selected:
            self._selected = []
            self._render_list()
            self._emit_change()
        self._menu.close()

    def _format_btn_text(self) -> str:
        n = len(self._selected)
        if n == 0:
            return f"{self._label}: {self._empty_label}"
        if n == 1:
            txt = self._selected[0]
            return f"{self._label}: {txt[:20] + '…' if len(txt) > 20 else txt}"
        return f"{self._label}: {n} selected"

    def _format_tooltip(self) -> str:
        if not self._selected:
            return f"{self._label}: {self._empty_label} (click to tick multiple)"
        if len(self._selected) <= 12:
            return ", ".join(self._selected)
        return ", ".join(self._selected[:12]) + f" (+{len(self._selected) - 12} more)"

    def _sync_btn(self) -> None:
        self._btn.set_text(self._format_btn_text())
        self._tooltip.set_text(self._format_tooltip())
        self._cnt_badge.set_text(self._format_badge_text())
        self._sync_all_btn_style()

    def _matching_options(self) -> list[str]:
        q = (self._search_text or "").strip().lower()
        if not q:
            return list(self._options)
        return [o for o in self._options if _option_matches_query(o, q)]

    def _on_search_change(self, e: Any) -> None:
        self._search_text = str(e.value or "")
        self._visible_limit = 80
        self._render_list()

    def _show_more(self, step: int = 100) -> None:
        self._visible_limit += step
        self._render_list()

    def _show_all(self) -> None:
        self._visible_limit = max(len(self._options), 10000)
        self._render_list()

    def _emit_change(self) -> None:
        self._sync_btn()
        if self._on_change:
            self._on_change(list(self._selected))

    def _toggle_item(self, opt: str, checked: bool) -> None:
        if checked:
            if opt not in self._selected:
                self._selected.append(opt)
        else:
            if opt in self._selected:
                self._selected.remove(opt)
        self._emit_change()

    def _select_matching(self) -> None:
        matches = self._matching_options()
        changed = False
        for opt in matches:
            if opt not in self._selected:
                self._selected.append(opt)
                changed = True
        if changed:
            self._render_list()
            self._emit_change()

    def _deselect_matching(self) -> None:
        matches = set(self._matching_options())
        new_sel = [v for v in self._selected if v not in matches]
        if len(new_sel) != len(self._selected):
            self._selected = new_sel
            self._render_list()
            self._emit_change()

    def _clear_all(self) -> None:
        if self._selected:
            self._selected = []
            self._render_list()
            self._emit_change()

    def _render_list(self) -> None:
        q = (self._search_text or "").strip().lower()
        matches = self._matching_options()
        self._sel_match_btn.set_text(f"Select Matching ({len(matches)})")
        self._list_box.clear()
        with self._list_box:
            if not matches:
                ui.label("No matching items.").classes("text-xs opacity-55 py-3 text-center w-full")
                return
            # Put already-selected items first when search is empty so user sees current picks immediately
            if not q:
                sel_set = set(self._selected)
                ordered = [o for o in self._selected if o in matches] + [
                    o for o in matches if o not in sel_set
                ]
                visible = ordered[: self._visible_limit]
                truncated = len(ordered) - len(visible)
            else:
                lim = max(self._visible_limit, 200)
                visible = matches[:lim]
                truncated = len(matches) - len(visible)

            sel_set_now = set(self._selected)
            for opt in visible:
                is_sel = opt in sel_set_now
                gloss = AGENCY_ACRONYM_GLOSSARY.get(opt)
                is_grp = opt in AGENCY_GROUPS
                with ui.row().classes(
                    "w-full items-center justify-between gap-1 px-1.5 py-0.5 rounded flex-nowrap "
                    + ("bg-sky-500/15" if is_sel else "hover:bg-white/5")
                ):
                    cb = ui.checkbox(
                        opt,
                        value=is_sel,
                        on_change=lambda e, o=opt: self._toggle_item(o, bool(e.value)),
                    ).props("dense size=sm").classes("text-xs flex-1 min-w-0")
                    if is_grp:
                        ui.badge("Group", color="sky").props("outline").classes(
                            "text-[9px] px-1 py-0 shrink-0"
                        )
                    elif gloss:
                        ui.icon("help_outline", size="13px").classes("opacity-45 shrink-0")
                    if gloss:
                        safe_g = gloss.replace('"', "'")
                        cb.props(f'title="{safe_g}"')

            if truncated > 0:
                step_n = min(100, truncated)
                with ui.row().classes(
                    "w-full items-center justify-center gap-2 pt-2 pb-1 border-t border-slate-700/50 mt-1"
                ):
                    ui.button(
                        f"Show more (+{step_n})",
                        icon="expand_more",
                        on_click=lambda: self._show_more(100),
                    ).props("flat dense no-caps size=xs color=sky")
                    if truncated > step_n:
                        ui.button(
                            f"Show all ({len(matches)})",
                            on_click=self._show_all,
                        ).props("flat dense no-caps size=xs color=grey-4")

    def get_value(self) -> list[str]:
        return list(self._selected)

    def set_value(self, vals: list[str], silent: bool = True) -> None:
        self._selected = [v for v in (vals or []) if v in self._options]
        self._sync_btn()
        if not silent:
            self._emit_change()

    def set_options(self, new_opts: list[str], selected: Optional[list[str]] = None) -> None:
        self._options = list(new_opts or [])
        if selected is not None:
            self._selected = [v for v in selected if v in self._options]
        else:
            self._selected = [v for v in self._selected if v in self._options]
        self._sync_btn()

    def set_visibility(self, visible: bool) -> None:
        self.container.set_visibility(visible)


def register_statistics_page(register_route: bool = True) -> Any:
    def statistics_page(quick_capture: Optional[Any] = None) -> None:
        if quick_capture is None:
            quick_capture = build_layout(page_title="Statistics", active_route="/statistics")

        modules: list[dict[str, Any]] = _load_saved_modules()
        page_state: dict[str, Any] = {
            "mode": "modules",  # "modules" | "explorer"
            "hidden_open": False,
            "editing_id": None,
            "inline_edit_id": None,
            "inline_draft": None,
        }
        explorer_cfg: dict[str, Any] = copy.deepcopy(EXPLORER_TEMPLATES[0]["cfg"])

        # Drag-and-drop styling + handler for module cards
        ui.add_head_html(
            """
            <style>
              .stat-mod-card { transition: border-color 120ms ease, box-shadow 120ms ease, opacity 120ms ease; }
              .stat-mod-card.dragging { opacity: 0.45; }
              .stat-mod-card.drag-over {
                border-color: #38bdf8 !important;
                box-shadow: 0 0 0 2px rgba(56, 189, 248, 0.35);
              }
              .stat-drag-handle { cursor: grab; }
              .stat-drag-handle:active { cursor: grabbing; }
              .stat-fs-card { background: #14171c !important; opacity: 1 !important; }
              body:not(.body--dark) .stat-fs-card { background: #ffffff !important; }
            </style>
            """
        )

        # Fullscreen Chart Dialog (solid opaque surface, instant open)
        with ui.dialog().props("transition-show=none transition-hide=none") as fs_dialog, ui.card().classes(
            "stat-fs-card w-[92vw] max-w-[1400px] p-5 gap-3 border border-gray-600/70 shadow-2xl"
        ):
            fs_body = ui.column().classes("w-full gap-3")

        # Launch Drill-Down Dialog (opens when clicking any datapoint on a launch-count chart)
        with ui.dialog().props("transition-show=none transition-hide=none") as drill_dialog, ui.card().classes(
            "stat-fs-card w-[92vw] max-w-5xl p-5 gap-3 border border-sky-500/50 shadow-2xl"
        ):
            drill_body = ui.column().classes("w-full gap-3")

        def _handle_point_click(cfg: dict[str, Any], event: Any) -> None:
            met_key = cfg.get("metric") or "distinct_launches"
            if met_key not in _LAUNCH_ONLY_METRICS:
                return
            clicked_label = str(getattr(event, "name", "") or "").strip()
            clicked_series = str(getattr(event, "series_name", "") or "").strip() or None
            if not clicked_label:
                return
            launches = query_launch_drilldown(
                cfg, clicked_label=clicked_label, clicked_series=clicked_series, limit=500
            )
            title_parts = []
            if (cfg.get("compare_by") or "none") != "none" and clicked_series:
                title_parts.append(clicked_series)
            elif cfg.get("title"):
                title_parts.append(cfg["title"])
            title_parts.append(clicked_label)
            header_title = " · ".join(title_parts)

            drill_body.clear()
            with drill_body:
                with ui.row().classes("w-full items-center justify-between gap-2 flex-nowrap"):
                    with ui.row().classes("items-center gap-2.5 min-w-0 flex-1"):
                        ui.icon("rocket_launch", size="22px").classes("text-sky-400 shrink-0")
                        ui.label(header_title).classes("text-lg font-bold truncate")
                        drill_cnt_badge = ui.badge(
                            f"{len(launches):,} launch{'es' if len(launches) != 1 else ''}",
                            color="primary",
                        ).classes("text-xs font-mono px-2 py-1 shrink-0")
                    ui.button(icon="close", on_click=drill_dialog.close).props(
                        "flat round dense"
                    )

                if not launches:
                    ui.label("No matching launches found for this datapoint.").classes(
                        "text-sm opacity-65 py-10 text-center w-full"
                    )
                else:
                    drill_sort: dict[str, Any] = {"col": "launch_date", "desc": True, "q": ""}

                    def _on_drill_search(e: Any) -> None:
                        drill_sort["q"] = str(e.value or "").strip().lower()
                        _render_drill_table()

                    drill_search_in = ui.input(
                        placeholder="Filter launches by mission, rocket, operator, or acronym (e.g. ULA, Starlink)…",
                        on_change=_on_drill_search,
                    ).props("outlined dense clearable debounce=100").classes("w-full")
                    with drill_search_in.add_slot("prepend"):
                        ui.icon("search", size="18px")

                    drill_table_box = ui.column().classes("w-full gap-0")

                    def _toggle_drill_sort(col_key: str) -> None:
                        if drill_sort["col"] == col_key:
                            drill_sort["desc"] = not drill_sort["desc"]
                        else:
                            drill_sort["col"] = col_key
                            drill_sort["desc"] = (col_key == "launch_date")
                        _render_drill_table()

                    def _render_drill_table() -> None:
                        col = drill_sort["col"]
                        desc = drill_sort["desc"]
                        dq = drill_sort["q"]
                        if dq:
                            filtered = [
                                r
                                for r in launches
                                if _option_matches_query(
                                    f"{r.get('mission') or ''} {r.get('lv_type') or ''} "
                                    f"{r.get('agency') or ''} {r.get('lv_state') or ''} {r.get('outcome') or ''}",
                                    dq,
                                )
                            ]
                            drill_cnt_badge.set_text(
                                f"{len(filtered):,} / {len(launches):,} launches"
                            )
                        else:
                            filtered = launches
                            drill_cnt_badge.set_text(
                                f"{len(launches):,} launch{'es' if len(launches) != 1 else ''}"
                            )
                        ordered = sorted(
                            filtered,
                            key=lambda r: (
                                str(r.get(col) or "").lower(),
                                str(r.get("launch_date") or ""),
                            ),
                            reverse=desc,
                        )

                        def _hdr(lbl: str, key: str, cls: str) -> None:
                            is_act = drill_sort["col"] == key
                            arrow = (" ▼" if drill_sort["desc"] else " ▲") if is_act else ""
                            col_cls = "text-sky-400 opacity-100" if is_act else "hover:text-sky-300"
                            ui.label(f"{lbl}{arrow}").classes(
                                f"{cls} cursor-pointer select-none {col_cls}"
                            ).on("click", lambda _, k=key: _toggle_drill_sort(k))

                        drill_table_box.clear()
                        with drill_table_box:
                            with ui.row().classes(
                                "w-full items-center gap-3 px-3 py-2 text-xs font-semibold uppercase "
                                "tracking-wide opacity-75 border-b border-gray-700/40 flex-nowrap"
                            ):
                                _hdr("Date (UTC)", "launch_date", "w-32 shrink-0")
                                _hdr("Mission / Payload", "mission", "flex-1 min-w-0")
                                _hdr("Rocket", "lv_type", "w-36 shrink-0")
                                _hdr("Operator", "agency", "w-36 shrink-0")
                                _hdr("Country", "lv_state", "w-24 shrink-0")
                                _hdr("Outcome", "outcome", "w-24 text-right shrink-0")

                            with ui.scroll_area().classes("w-full h-[58vh]"):
                                with ui.column().classes("w-full gap-0"):
                                    for row in ordered:
                                        out = row.get("outcome") or "Unknown"
                                        out_col = (
                                            "positive"
                                            if out == "Success"
                                            else "negative"
                                            if out == "Failure"
                                            else "grey"
                                        )
                                        with ui.row().classes(
                                            "quiet-row w-full items-center gap-3 px-3 py-2 border-b "
                                            "border-gray-700/20 hover:bg-white/5 flex-nowrap"
                                        ):
                                            ui.label((row.get("launch_date") or "")[:16]).classes(
                                                "w-32 text-xs font-mono opacity-80 shrink-0"
                                            )
                                            ui.label(row.get("mission") or row["launch_tag"]).classes(
                                                "flex-1 min-w-0 text-sm font-medium truncate"
                                            )
                                            ui.label(row.get("lv_type") or "—").classes(
                                                "w-36 text-xs opacity-80 truncate shrink-0"
                                            )
                                            ag_val = row.get("agency") or "—"
                                            ag_lbl = ui.label(ag_val).classes(
                                                "w-36 text-xs opacity-75 truncate shrink-0"
                                                + (" underline decoration-dotted cursor-help" if ag_val in AGENCY_ACRONYM_GLOSSARY else "")
                                            )
                                            if ag_val in AGENCY_ACRONYM_GLOSSARY:
                                                safe_ag = AGENCY_ACRONYM_GLOSSARY[ag_val].replace('"', "'")
                                                ag_lbl.props(f'title="{safe_ag}"')
                                            ui.label(row.get("lv_state") or "—").classes(
                                                "w-24 text-xs opacity-75 truncate shrink-0"
                                            )
                                            with ui.row().classes(
                                                "w-24 justify-end items-center gap-1 shrink-0"
                                            ):
                                                ui.badge(out, color=out_col).classes(
                                                    "text-[11px] font-semibold"
                                                )
                                                ui.button(
                                                    icon="note_add",
                                                    on_click=lambda r=row: quick_capture.open(
                                                        prefill={
                                                            "title": f"{r.get('lv_type') or 'Launch'} — {r.get('mission') or r['launch_tag']}",
                                                            "event_date": (r.get("launch_date") or "")[:10],
                                                            "category": "Schedule",
                                                        }
                                                    ),
                                                ).props(
                                                    'flat round dense size=xs color=secondary title="Add Note"'
                                                )

                    _render_drill_table()
            drill_dialog.open()

        def _compute_kpis(cfg: dict[str, Any], res: dict[str, Any]) -> tuple[float, float]:
            non_null = [v for s in res["series"] for v in s["values"] if v is not None]
            is_cum_time = bool(cfg.get("cumulative")) and (
                (cfg.get("dimension") or "year") in _TIME_DIMENSIONS
            )
            if is_cum_time:
                total_v = sum(
                    next((v for v in reversed(s["values"]) if v is not None), 0)
                    for s in res["series"]
                )
            else:
                total_v = sum(non_null)
            if res.get("stacked_outcome") or (cfg.get("chart_type") == "stacked_bar"):
                n_pts = len(res.get("labels") or [])
                stacked_totals = [
                    sum((s["values"][i] or 0) for s in res["series"] if i < len(s["values"]))
                    for i in range(n_pts)
                ]
                peak_v = max(stacked_totals) if stacked_totals else 0
            else:
                peak_v = max(non_null) if non_null else 0
            return total_v, peak_v

        def _open_fullscreen(cfg: dict[str, Any]) -> None:
            res = _cached_query_statistics(cfg)
            total_v, peak_v = _compute_kpis(cfg, res)

            fs_body.clear()
            with fs_body:
                with ui.row().classes("w-full items-center justify-between gap-2 flex-nowrap"):
                    with ui.column().classes("gap-0.5 min-w-0 flex-1"):
                        ui.label(cfg.get("title") or "Chart").classes("text-xl font-bold truncate")
                    with ui.row().classes("items-center gap-2 shrink-0"):
                        ui.badge(
                            f"{'Latest Total' if cfg.get('cumulative') else 'Total'}: {total_v:,.0f}",
                            color="primary",
                        ).classes("text-xs font-mono px-2 py-1")
                        ui.badge(f"Peak: {peak_v:,.0f}", color="teal").classes(
                            "text-xs font-mono px-2 py-1"
                        )
                        ui.button(icon="close", on_click=fs_dialog.close).props(
                            "flat round dense"
                        )
                if not res["labels"]:
                    ui.label("No data matches this configuration.").classes(
                        "text-sm opacity-60 py-16 text-center w-full"
                    )
                else:
                    ui.echart(
                        _build_echart_option(cfg, res),
                        on_point_click=lambda e, c=copy.deepcopy(cfg): _handle_point_click(c, e),
                    ).classes("w-full h-[64vh]")
            fs_dialog.open()

        # Module Builder / Editor Dialog (for Saved Modules)
        with ui.dialog() as mod_dialog, ui.card().classes("w-full max-w-2xl p-5 gap-3"):
            mod_dialog_title = ui.label("New Statistics Module").classes("text-lg font-bold")
            m_title = ui.input(
                label="Module Title *", placeholder="e.g., Falcon 9 vs Electron Launches"
            ).props("outlined dense").classes("w-full")

            with ui.row().classes("w-full gap-3"):
                m_chart = ui.select(CHART_TYPES, value="bar", label="Chart Type").props(
                    "outlined dense options-dense"
                ).classes("flex-1")
                m_dim = ui.select(DIMENSIONS, value="year", label="Group By (X-Axis)").props(
                    "outlined dense options-dense"
                ).classes("flex-1")
                m_met = ui.select(METRICS, value="distinct_launches", label="Plot Metric").props(
                    "outlined dense options-dense"
                ).classes("flex-1")

            with ui.row().classes("w-full gap-3"):
                m_yfrom = ui.number(label="Year From", value=2000, min=1957, max=2030).props(
                    "outlined dense"
                ).classes("w-28")
                m_yto = ui.number(label="Year To", value=2026, min=1957, max=2030).props(
                    "outlined dense"
                ).classes("w-28")
                m_topn = ui.select(
                    {8: "Top 8", 12: "Top 12", 20: "Top 20", "all": "All"},
                    value=12,
                    label="Limit",
                ).props("outlined dense options-dense").classes("w-28")
                m_span = ui.select(
                    {"half": "Half Width", "full": "Full Width"}, value="half", label="Card Width"
                ).props("outlined dense options-dense").classes("flex-1")

            with ui.row().classes("w-full items-center gap-3"):
                m_cmp_by = ui.select(
                    COMPARE_MODES, value="none", label="Compare Series By"
                ).props("outlined dense options-dense").classes("w-48")
                m_cmp_vals = _CheckboxPicker(
                    label="Compare",
                    options=[],
                    initial_selected=[],
                    empty_label="Select items…",
                    search_placeholder="Search items…",
                    btn_classes="flex-1 min-w-[220px]",
                )

            with ui.row().classes("w-full items-center gap-3"):
                m_veh = _CheckboxPicker(
                    label="Rockets",
                    options=[],
                    initial_selected=[],
                    empty_label="All Rockets",
                    search_placeholder="Search rockets…",
                    btn_classes="flex-1 min-w-[180px]",
                )
                m_state = ui.select(
                    {"all": "All Countries"}, value="all", with_input=True, label="Filter Country"
                ).props("outlined dense options-dense input-debounce=0").classes("flex-1")
                m_const = ui.select(
                    {"all": "All", "any_mega": "All Megaconstellations"},
                    value="all",
                    label="Filter Constellation",
                ).props("outlined dense options-dense").classes("flex-1")

            with ui.row().classes("w-full items-center justify-between gap-3 flex-wrap"):
                m_color = ui.select(ACCENT_COLORS, value="#38bdf8", label="Accent Color").props(
                    "outlined dense options-dense"
                ).classes("w-40")
                with ui.row().classes("items-center gap-4 flex-wrap"):
                    m_cum = ui.switch("Cumulative", value=False)
                    m_split = ui.switch("Success / Failure", value=False)
                    m_starship_sub = ui.switch("Include Starship suborbital", value=False)
                    m_active = ui.switch("Active sats only", value=False)
                    m_active.set_visibility(False)

            def _sync_modal_visibility() -> None:
                is_t = (m_dim.value or "year") in _TIME_DIMENSIONS
                m_cum.set_visibility(is_t)
                if not is_t and m_cum.value:
                    m_cum.set_value(False)
                show_a = (m_met.value or "distinct_launches") not in _LAUNCH_ONLY_METRICS
                m_active.set_visibility(show_a)
                if not show_a and m_active.value:
                    m_active.set_value(False)
                if not is_t and (m_chart.value or "bar") in ("line", "area"):
                    m_chart.set_value("bar")

            m_dim.on_value_change(lambda _: _sync_modal_visibility())
            m_met.on_value_change(lambda _: _sync_modal_visibility())

            def _sync_modal_compare_opts() -> None:
                opts = get_gcat_filter_options()
                mode = m_cmp_by.value or "none"
                items = _compare_options_for_mode(mode, opts)
                m_cmp_vals.set_options(items, selected=[v for v in m_cmp_vals.get_value() if v in items])
                m_cmp_vals.set_visibility(mode != "none")

            m_cmp_by.on_value_change(lambda _: _sync_modal_compare_opts())

            def _populate_modal_filters() -> None:
                opts = get_gcat_filter_options()
                m_veh.set_options(opts["vehicles"])
                m_state.options = {"all": "All Countries", **{s: s for s in opts["states"]}}
                m_const.options = {
                    "all": "All",
                    "any_mega": "All Megaconstellations",
                    **{c: c for c in opts["constellations"]},
                }
                m_state.update()
                m_const.update()
                _sync_modal_compare_opts()

            def _open_module_dialog(existing: Optional[dict[str, Any]] = None) -> None:
                _populate_modal_filters()
                if existing:
                    page_state["editing_id"] = existing["id"]
                    mod_dialog_title.set_text("Edit Statistics Module")
                    m_title.set_value(existing.get("title") or "")
                    m_chart.set_value(existing.get("chart_type") or "bar")
                    m_dim.set_value(existing.get("dimension") or "year")
                    m_met.set_value(existing.get("metric") or "distinct_launches")
                    m_yfrom.set_value(existing.get("year_from", 2000))
                    m_yto.set_value(existing.get("year_to", 2026))
                    m_topn.set_value(existing.get("top_n", 12))
                    m_span.set_value(existing.get("span") or "half")
                    m_cmp_by.set_value(existing.get("compare_by") or "none")
                    _sync_modal_compare_opts()
                    m_cmp_vals.set_value(list(existing.get("compare_values") or []))
                    m_veh.set_value(_normalize_vehicle_list(existing.get("filter_vehicle")))
                    m_state.set_value(existing.get("filter_state") or "all")
                    m_const.set_value(existing.get("filter_constellation") or "all")
                    m_color.set_value(existing.get("color") or "#38bdf8")
                    m_cum.set_value(bool(existing.get("cumulative")))
                    m_split.set_value(bool(existing.get("split_outcome")))
                    m_starship_sub.set_value(bool(existing.get("include_starship_suborbital")))
                    m_active.set_value(bool(existing.get("active_only")))
                else:
                    page_state["editing_id"] = None
                    mod_dialog_title.set_text("New Statistics Module")
                    m_title.set_value("")
                    m_chart.set_value("bar")
                    m_dim.set_value("year")
                    m_met.set_value("distinct_launches")
                    m_yfrom.set_value(2000)
                    m_yto.set_value(2026)
                    m_topn.set_value(12)
                    m_span.set_value("half")
                    m_cmp_by.set_value("none")
                    _sync_modal_compare_opts()
                    m_cmp_vals.set_value([])
                    m_veh.set_value([])
                    m_state.set_value("all")
                    m_const.set_value("all")
                    m_color.set_value("#38bdf8")
                    m_cum.set_value(False)
                    m_split.set_value(False)
                    m_starship_sub.set_value(False)
                    m_active.set_value(False)
                mod_dialog.open()

            def _save_module_dialog() -> None:
                title = (m_title.value or "").strip()
                if not title:
                    ui.notify("Please enter a module title.", type="warning")
                    return
                payload = {
                    "id": page_state["editing_id"] or uuid.uuid4().hex[:8],
                    "title": title,
                    "chart_type": m_chart.value or "bar",
                    "dimension": m_dim.value or "year",
                    "metric": m_met.value or "distinct_launches",
                    "year_from": int(m_yfrom.value or 2000),
                    "year_to": int(m_yto.value or 2026),
                    "compare_by": m_cmp_by.value or "none",
                    "compare_values": m_cmp_vals.get_value(),
                    "filter_vehicle": _vehicle_list_to_cfg(m_veh.get_value()),
                    "filter_agency": "all",
                    "filter_state": m_state.value or "all",
                    "filter_constellation": m_const.value or "all",
                    "filter_orbit": "all",
                    "active_only": bool(m_active.value),
                    "cumulative": bool(m_cum.value),
                    "split_outcome": bool(m_split.value),
                    "include_starship_suborbital": bool(m_starship_sub.value),
                    "top_n": m_topn.value,
                    "span": m_span.value or "half",
                    "hidden": False,
                    "color": m_color.value or "#38bdf8",
                }
                if page_state["editing_id"]:
                    for i, mod in enumerate(modules):
                        if mod["id"] == page_state["editing_id"]:
                            payload["hidden"] = mod.get("hidden", False)
                            modules[i] = payload
                            break
                else:
                    modules.append(payload)
                _save_modules(modules)
                mod_dialog.close()
                _render_workspace()
                ui.notify(f"Saved module '{title}'.", type="positive")

            with ui.row().classes("w-full justify-end gap-2 pt-1"):
                ui.button("Cancel", on_click=mod_dialog.close).props("flat no-caps")
                ui.button("Save Module", on_click=_save_module_dialog).props(
                    "color=primary unelevated no-caps"
                )

        # Listen for drag-and-drop reorder events from browser
        def _on_reorder_event(e: Any) -> None:
            args = e.args if isinstance(e.args, dict) else {}
            src_id = args.get("source_id")
            tgt_id = args.get("target_id")
            if not src_id or not tgt_id or src_id == tgt_id:
                return
            src_idx = next((i for i, m in enumerate(modules) if m["id"] == src_id), None)
            tgt_idx = next((i for i, m in enumerate(modules) if m["id"] == tgt_id), None)
            if src_idx is None or tgt_idx is None:
                return
            item = modules.pop(src_idx)
            modules.insert(tgt_idx, item)
            _save_modules(modules)
            _render_workspace()

        ui.on("reorder_stat_modules", _on_reorder_event)

        # Page Layout
        with ui.column().classes("w-full max-w-[1600px] mx-auto p-4 gap-4"):
            # Top Header Bar (clean — NO "X objects" badge next to title!)
            with ui.card().classes("w-full p-3.5"):
                with ui.row().classes("w-full items-center justify-between flex-wrap gap-3"):
                    with ui.row().classes("items-center gap-2.5 flex-wrap"):
                        ui.icon("bar_chart", size="24px").classes("text-sky-400")
                        ui.label("Statistics").classes("text-lg font-bold")

                        with ui.button(icon="info_outline").props(
                            "flat round dense size=sm color=grey-5"
                        ):
                            with ui.tooltip().classes("max-w-sm text-xs leading-relaxed p-2.5"):
                                ui.label("Data & Attribution Notes").classes("font-bold text-sky-300 mb-1")
                                ui.label(
                                    "• Rocket Lab launches from New Zealand (Mahia) are counted under US."
                                )
                                ui.label(
                                    "• French Guiana (CSG), Arianespace, and ESA launches are counted under Europe."
                                )
                                ui.label(
                                    "• Rocket launches are counted by rocket operator. HASTE and Starship Flights 1–13 (suborbital) are excluded from orbital totals unless toggled on."
                                )
                                ui.label(
                                    "• Satellite counts and payload mass exclude spent rocket stages and debris."
                                )

                        mode_toggle = ui.toggle(
                            {"modules": "Modules", "explorer": "Quick Explorer"},
                            value="modules",
                            on_change=lambda e: _set_mode(e.value),
                        ).props("unelevated no-caps toggle-color=primary text-color=grey-4").classes(
                            "segmented-pill"
                        )

                    with ui.row().classes("items-center gap-1.5 flex-wrap"):
                        mod_actions_row = ui.row().classes("items-center gap-1.5 flex-wrap")
                        with mod_actions_row:
                            ui.button(
                                "New Module",
                                icon="add",
                                on_click=lambda: _open_module_dialog(None),
                            ).props("color=primary unelevated dense no-caps").classes("px-2.5")

                            with ui.button("Preset", icon="auto_awesome").props(
                                "outline dense no-caps color=grey-4"
                            ).classes("px-2.5"):
                                with ui.menu():
                                    for p in PRESET_MODULES:
                                        ui.menu_item(
                                            p["title"],
                                            on_click=lambda preset=p: _add_preset(preset),
                                        )

                            hidden_toggle_btn = ui.button(
                                "Hidden (0)",
                                icon="visibility_off",
                                on_click=lambda: _toggle_hidden_tray(),
                            ).props("outline dense no-caps color=amber").classes("px-2.5")

                        sync_btn = ui.button("Sync Data", icon="cloud_download").props(
                            "outline dense no-caps color=primary"
                        ).classes("px-2.5")

            hidden_tray_container = ui.column().classes("w-full")
            workspace_container = ui.column().classes("w-full gap-4")

        def _set_mode(val: str) -> None:
            page_state["mode"] = val
            _render_workspace()

        def _toggle_hidden_tray() -> None:
            page_state["hidden_open"] = not page_state["hidden_open"]
            _render_hidden_tray()

        def _add_preset(preset: dict[str, Any]) -> None:
            item = copy.deepcopy(preset)
            item["id"] = uuid.uuid4().hex[:8]
            modules.append(item)
            _save_modules(modules)
            _render_workspace()
            ui.notify(f"Added '{item['title']}'.", type="positive")

        def _toggle_hide(mod_id: str) -> None:
            for mod in modules:
                if mod["id"] == mod_id:
                    mod["hidden"] = not mod.get("hidden", False)
                    break
            _save_modules(modules)
            _render_workspace()

        def _show_all_hidden() -> None:
            for mod in modules:
                mod["hidden"] = False
            page_state["hidden_open"] = False
            _save_modules(modules)
            _render_workspace()

        def _toggle_span(mod_id: str) -> None:
            for mod in modules:
                if mod["id"] == mod_id:
                    mod["span"] = "full" if mod.get("span") != "full" else "half"
                    break
            _save_modules(modules)
            _render_workspace()

        def _delete_module(mod_id: str) -> None:
            for i, mod in enumerate(modules):
                if mod["id"] == mod_id:
                    title = mod.get("title", "Module")
                    modules.pop(i)
                    _save_modules(modules)
                    _render_workspace()
                    ui.notify(f"Deleted '{title}'.", type="info")
                    return

        def _render_hidden_tray() -> None:
            hidden_tray_container.clear()
            hidden_mods = [m for m in modules if m.get("hidden")]
            is_mod_mode = page_state["mode"] == "modules"
            hidden_toggle_btn.set_visibility(is_mod_mode and len(hidden_mods) > 0)
            hidden_toggle_btn.set_text(f"Hidden ({len(hidden_mods)})")

            if not is_mod_mode or not hidden_mods or not page_state["hidden_open"]:
                return

            with hidden_tray_container:
                with ui.card().classes(
                    "w-full p-3.5 gap-2.5 border border-amber-500/40 bg-amber-500/5"
                ):
                    with ui.row().classes("w-full items-center justify-between gap-2"):
                        with ui.row().classes("items-center gap-2"):
                            ui.icon("visibility_off", size="18px").classes("text-amber-400")
                            ui.label(f"Hidden Modules ({len(hidden_mods)})").classes(
                                "text-sm font-bold text-amber-300"
                            )
                        with ui.row().classes("items-center gap-1.5"):
                            ui.button(
                                "Show All", icon="visibility", on_click=_show_all_hidden
                            ).props("outline dense no-caps size=sm color=amber")
                            ui.button(
                                icon="close", on_click=_toggle_hidden_tray
                            ).props("flat round dense size=sm color=grey-5")

                    with ui.row().classes("w-full items-center gap-2 flex-wrap"):
                        for hm in hidden_mods:
                            with ui.row().classes(
                                "items-center gap-2 px-3 py-1.5 rounded-lg border border-gray-700/50 "
                                "bg-black/25"
                            ):
                                ui.label(hm["title"]).classes("text-xs font-semibold")
                                ui.label(
                                    CHART_TYPES.get(hm.get("chart_type") or "bar", "Chart")
                                ).classes("text-[11px] opacity-55")
                                ui.button(
                                    "Show",
                                    icon="visibility",
                                    on_click=lambda mid=hm["id"]: _toggle_hide(mid),
                                ).props("flat dense no-caps size=sm color=positive")
                                ui.button(
                                    icon="delete",
                                    on_click=lambda mid=hm["id"]: _delete_module(mid),
                                ).props("flat round dense size=xs color=negative title='Delete'")

        def _start_inline_edit(mod: dict[str, Any]) -> None:
            page_state["inline_edit_id"] = mod["id"]
            page_state["inline_draft"] = copy.deepcopy(mod)
            _render_workspace()

        def _cancel_inline_edit() -> None:
            page_state["inline_edit_id"] = None
            page_state["inline_draft"] = None
            _render_workspace()

        def _save_inline_edit() -> None:
            draft = page_state.get("inline_draft")
            eid = page_state.get("inline_edit_id")
            if not draft or not eid:
                return
            title = (draft.get("title") or "").strip()
            if not title:
                ui.notify("Please enter a module title.", type="warning")
                return
            draft["title"] = title
            for i, m in enumerate(modules):
                if m["id"] == eid:
                    modules[i] = copy.deepcopy(draft)
                    break
            _save_modules(modules)
            page_state["inline_edit_id"] = None
            page_state["inline_draft"] = None
            _render_workspace()
            ui.notify(f"Updated '{title}'.", type="positive")

        def _render_modules_view() -> None:
            visible = [m for m in modules if not m.get("hidden")]
            if not visible:
                with ui.card().classes("w-full p-10 items-center text-center gap-3"):
                    ui.icon("bar_chart", size="42px").classes("text-sky-400 opacity-70")
                    ui.label("No visible Statistics modules.").classes("text-lg font-semibold")
                    ui.label(
                        "Create a new module, pick a preset, or restore a hidden module above."
                    ).classes("text-sm opacity-70")
                return

            opts = get_gcat_filter_options() if page_state.get("inline_edit_id") else {}

            with ui.element("div").classes("w-full grid grid-cols-1 lg:grid-cols-2 gap-4"):
                # Auto-balance an orphan trailing half-width card (and force full width when editing inline)
                half_run = 0
                computed_spans: list[str] = []
                for idx_m, mod in enumerate(visible):
                    is_editing_this = mod["id"] == page_state.get("inline_edit_id")
                    is_full = mod.get("span") == "full" or is_editing_this
                    if is_full:
                        computed_spans.append("lg:col-span-2")
                        half_run = 0
                    else:
                        is_last = idx_m == len(visible) - 1
                        if is_last and (half_run % 2 == 0):
                            computed_spans.append("lg:col-span-2")
                        else:
                            computed_spans.append("")
                        half_run += 1

                for mod, span_cls in zip(visible, computed_spans):
                    is_editing_this = mod["id"] == page_state.get("inline_edit_id")

                    if is_editing_this and isinstance(page_state.get("inline_draft"), dict):
                        draft = page_state["inline_draft"]
                        with ui.card().classes(
                            "w-full p-4 gap-3 border-2 border-sky-400/75 bg-sky-500/[0.03] lg:col-span-2"
                        ):
                            # Live Edit Header
                            with ui.row().classes(
                                "w-full items-center justify-between gap-2 flex-wrap"
                            ):
                                with ui.row().classes("items-center gap-2"):
                                    ui.icon("tune", size="20px").classes("text-sky-400")
                                    ui.label("Editing Module (Live Preview)").classes(
                                        "text-sm font-bold text-sky-300"
                                    )
                                with ui.row().classes("items-center gap-2"):
                                    ui.button(
                                        "Cancel", icon="close", on_click=_cancel_inline_edit
                                    ).props("flat dense no-caps color=grey-4")
                                    ui.button(
                                        "Save Changes", icon="check", on_click=_save_inline_edit
                                    ).props("color=primary unelevated dense no-caps")

                            # Row 1: Title, Chart, X-Axis, Metric, From, To, Color, Width
                            with ui.row().classes("w-full items-center gap-2 flex-wrap"):
                                ie_title = ui.input(
                                    label="Title", value=draft.get("title") or ""
                                ).props("outlined dense").classes("flex-1 min-w-[180px]")

                                ie_chart = ui.select(
                                    CHART_TYPES,
                                    value=draft.get("chart_type") or "bar",
                                    label="Chart",
                                ).props("outlined dense options-dense").classes("w-32")

                                ie_dim = ui.select(
                                    DIMENSIONS,
                                    value=draft.get("dimension") or "year",
                                    label="X-Axis",
                                ).props("outlined dense options-dense").classes("w-40")

                                ie_met = ui.select(
                                    METRICS,
                                    value=draft.get("metric") or "distinct_launches",
                                    label="Metric",
                                ).props("outlined dense options-dense").classes("w-36")

                                ie_yfrom = ui.number(
                                    label="From",
                                    value=draft.get("year_from", 2000),
                                    min=1957,
                                    max=2030,
                                ).props("outlined dense").classes("w-20")

                                ie_yto = ui.number(
                                    label="To",
                                    value=draft.get("year_to", 2026),
                                    min=1957,
                                    max=2030,
                                ).props("outlined dense").classes("w-20")

                                ie_color = ui.select(
                                    ACCENT_COLORS,
                                    value=draft.get("color") or "#38bdf8",
                                    label="Color",
                                ).props("outlined dense options-dense").classes("w-28")

                            # Row 2: Compare Multiple OR Single Filters + Width + Toggles
                            with ui.row().classes("w-full items-center gap-2 flex-wrap"):
                                ie_cmp_by = ui.select(
                                    COMPARE_MODES,
                                    value=draft.get("compare_by") or "none",
                                    label="Compare Multiple",
                                ).props("outlined dense options-dense").classes("w-44")

                                d_cmp_mode = draft.get("compare_by") or "none"
                                d_cmp_opts = _compare_options_for_mode(d_cmp_mode, opts)
                                ie_cmp_vals = _CheckboxPicker(
                                    label="Compare",
                                    options=d_cmp_opts,
                                    initial_selected=list(draft.get("compare_values") or []),
                                    empty_label="Select items…",
                                    search_placeholder="Search…",
                                    on_change=lambda _: _sync_inline(),
                                    btn_classes="min-w-[220px]",
                                )
                                ie_cmp_vals.set_visibility(d_cmp_mode != "none")

                                by_c_map_ie = get_launch_entities_by_country()
                                ie_cmp_country_opts = {"": "Select all from country…", **{c: c for c in opts.get("states", []) if c in by_c_map_ie["agencies"]}}
                                ie_cmp_country = ui.select(
                                    ie_cmp_country_opts,
                                    value="",
                                    with_input=True,
                                    label="All from Country",
                                ).props("outlined dense options-dense input-debounce=0").classes("w-44")
                                ie_cmp_country.set_visibility(d_cmp_mode in ("agency", "launch_vehicle"))

                                def _on_ie_cmp_country() -> None:
                                    c_pick = ie_cmp_country.value or ""
                                    if not c_pick:
                                        return
                                    cm_now = ie_cmp_by.value or "none"
                                    bucket_key = "agencies" if cm_now == "agency" else "vehicles"
                                    c_items = by_c_map_ie.get(bucket_key, {}).get(c_pick, [])
                                    if c_items:
                                        ie_cmp_vals.set_value(c_items, silent=False)
                                        ui.notify(
                                            f"Selected all {len(c_items)} {('companies' if cm_now == 'agency' else 'rockets')} from {c_pick}.",
                                            type="info",
                                        )
                                    ie_cmp_country.set_value("")

                                ie_cmp_country.on_value_change(lambda _: _on_ie_cmp_country())

                                ie_single_row = ui.row().classes("items-center gap-2 flex-wrap")
                                ie_single_row.set_visibility(d_cmp_mode == "none")
                                with ie_single_row:
                                    ie_veh = _CheckboxPicker(
                                        label="Rockets",
                                        options=opts.get("vehicles", []),
                                        initial_selected=_normalize_vehicle_list(draft.get("filter_vehicle")),
                                        empty_label="All",
                                        search_placeholder="Search rockets…",
                                        on_change=lambda _: _sync_inline(),
                                        btn_classes="min-w-[175px]",
                                    )

                                    ie_ag = ui.select(
                                        {"all": "All Agencies", **{a: a for a in opts.get("agencies", [])}},
                                        value=draft.get("filter_agency") or "all",
                                        with_input=True,
                                        label="Company",
                                    ).props("outlined dense options-dense input-debounce=0").classes("w-36")

                                    ie_state = ui.select(
                                        {"all": "All Countries", **{s: s for s in opts.get("states", [])}},
                                        value=draft.get("filter_state") or "all",
                                        with_input=True,
                                        label="Country",
                                    ).props("outlined dense options-dense input-debounce=0").classes("w-36")

                                    ie_const = ui.select(
                                        {
                                            "all": "All",
                                            "any_mega": "All Megaconstellations",
                                            **{c: c for c in opts.get("constellations", [])},
                                        },
                                        value=draft.get("filter_constellation") or "all",
                                        label="Constellation",
                                    ).props("outlined dense options-dense").classes("w-36")

                                ie_span = ui.select(
                                    {"half": "Half", "full": "Full"},
                                    value=draft.get("span") or "half",
                                    label="Width",
                                ).props("outlined dense options-dense").classes("w-24")

                                ie_cum = ui.switch("Cumulative", value=bool(draft.get("cumulative")))
                                ie_cum.set_visibility(
                                    (draft.get("dimension") or "year") in _TIME_DIMENSIONS
                                )
                                ie_haste = ui.switch(
                                    "Include HASTE", value=bool(draft.get("include_haste"))
                                )
                                ie_haste.set_visibility(_should_show_haste_toggle(draft))
                                ie_starship_sub = ui.switch(
                                    "Include Starship suborbital",
                                    value=bool(draft.get("include_starship_suborbital")),
                                )
                                ie_starship_sub.set_visibility(
                                    _should_show_starship_sub_toggle(draft)
                                )
                                ie_split = ui.switch(
                                    "Success / Failure",
                                    value=bool(draft.get("split_outcome")),
                                )
                                ie_split.set_visibility(
                                    _should_show_split_outcome_toggle(draft)
                                )
                                ie_active = ui.switch(
                                    "Active sats only", value=bool(draft.get("active_only"))
                                )
                                ie_active.set_visibility(
                                    (draft.get("metric") or "distinct_launches")
                                    not in _LAUNCH_ONLY_METRICS
                                )
                                is_rel_d = (draft.get("dimension") or "year") == "years_since_first"
                                ie_yfrom.set_visibility(not is_rel_d)
                                ie_yto.set_visibility(not is_rel_d)

                            live_chart_box = ui.column().classes("w-full pt-1")

                            def _replot_inline(
                                _box=live_chart_box, _d=draft
                            ) -> None:
                                _box.clear()
                                res_live = _cached_query_statistics(_d)
                                with _box:
                                    if not res_live["labels"]:
                                        ui.label("No data matches these settings.").classes(
                                            "text-sm opacity-55 py-12 text-center w-full"
                                        )
                                    else:
                                        ui.echart(
                                            _build_echart_option(_d, res_live),
                                            on_point_click=lambda e, c=copy.deepcopy(_d): _handle_point_click(c, e),
                                        ).classes("w-full h-80")

                            ie_title_state = {"setting": False, "manual": False}

                            def _sync_inline(_d=draft, _from_title: bool = False) -> None:
                                if _from_title:
                                    if ie_title_state["setting"]:
                                        return
                                    raw_t = (ie_title.value or "").strip()
                                    ie_title_state["manual"] = bool(raw_t)
                                    _d["title"] = raw_t or _generate_auto_title(_d)
                                    _replot_inline()
                                    return

                                _d["chart_type"] = ie_chart.value or "bar"
                                _d["dimension"] = ie_dim.value or "year"
                                _d["metric"] = ie_met.value or "distinct_launches"
                                _d["year_from"] = int(ie_yfrom.value or 2000)
                                _d["year_to"] = int(ie_yto.value or 2026)
                                _d["color"] = ie_color.value or "#38bdf8"
                                _d["span"] = ie_span.value or "half"
                                _d["compare_by"] = ie_cmp_by.value or "none"
                                _d["compare_values"] = ie_cmp_vals.get_value()
                                _d["filter_vehicle"] = _vehicle_list_to_cfg(ie_veh.get_value())
                                _d["filter_agency"] = ie_ag.value or "all"
                                _d["filter_state"] = ie_state.value or "all"
                                _d["filter_constellation"] = ie_const.value or "all"
                                _d["cumulative"] = (
                                    bool(ie_cum.value)
                                    if _d["dimension"] in _TIME_DIMENSIONS
                                    else False
                                )
                                _d["include_haste"] = (
                                    bool(ie_haste.value)
                                    if _should_show_haste_toggle(_d)
                                    else False
                                )
                                ie_haste.set_visibility(_should_show_haste_toggle(_d))
                                _d["include_starship_suborbital"] = (
                                    bool(ie_starship_sub.value)
                                    if _should_show_starship_sub_toggle(_d)
                                    else False
                                )
                                ie_starship_sub.set_visibility(
                                    _should_show_starship_sub_toggle(_d)
                                )
                                _d["split_outcome"] = (
                                    bool(ie_split.value)
                                    if _should_show_split_outcome_toggle(_d)
                                    else False
                                )
                                ie_split.set_visibility(
                                    _should_show_split_outcome_toggle(_d)
                                )
                                _d["active_only"] = (
                                    bool(ie_active.value)
                                    if _d["metric"] not in _LAUNCH_ONLY_METRICS
                                    else False
                                )
                                if not ie_title_state["manual"]:
                                    auto_t = _generate_auto_title(_d)
                                    ie_title_state["setting"] = True
                                    ie_title.set_value(auto_t)
                                    ie_title_state["setting"] = False
                                    _d["title"] = auto_t
                                else:
                                    _d["title"] = (ie_title.value or "").strip() or _generate_auto_title(_d)
                                _replot_inline()

                            def _on_ie_dim() -> None:
                                nd = ie_dim.value or "year"
                                cc = ie_chart.value or "bar"
                                is_t = nd in _TIME_DIMENSIONS
                                if not is_t and cc in ("line", "area"):
                                    ie_chart.set_value("bar")
                                elif is_t and cc in ("pie", "donut", "horizontal_bar"):
                                    ie_chart.set_value(
                                        "line" if (ie_cmp_by.value or "none") != "none" else "bar"
                                    )
                                ie_cum.set_visibility(is_t)
                                if not is_t and ie_cum.value:
                                    ie_cum.set_value(False)
                                ie_yfrom.set_visibility(nd != "years_since_first")
                                ie_yto.set_visibility(nd != "years_since_first")
                                _sync_inline()

                            def _on_ie_met() -> None:
                                mt = ie_met.value or "distinct_launches"
                                show_a = mt not in _LAUNCH_ONLY_METRICS
                                ie_active.set_visibility(show_a)
                                if not show_a and ie_active.value:
                                    ie_active.set_value(False)
                                _sync_inline()

                            def _on_ie_cmp() -> None:
                                cm = ie_cmp_by.value or "none"
                                n_opts = _compare_options_for_mode(cm, opts)
                                ie_cmp_vals.set_options(n_opts, selected=(n_opts[:3] if cm != "none" else []))
                                ie_cmp_vals.set_visibility(cm != "none")
                                ie_cmp_country.set_visibility(cm in ("agency", "launch_vehicle"))
                                ie_single_row.set_visibility(cm == "none")
                                if cm != "none":
                                    ie_veh.set_value([])
                                    ie_ag.set_value("all")
                                    ie_state.set_value("all")
                                    ie_const.set_value("all")
                                _sync_inline()

                            ie_title.on_value_change(lambda _: _sync_inline(_from_title=True))
                            ie_chart.on_value_change(lambda _: _sync_inline())
                            ie_dim.on_value_change(lambda _: _on_ie_dim())
                            ie_met.on_value_change(lambda _: _on_ie_met())
                            ie_yfrom.on_value_change(lambda _: _sync_inline())
                            ie_yto.on_value_change(lambda _: _sync_inline())
                            ie_color.on_value_change(lambda _: _sync_inline())
                            ie_span.on_value_change(lambda _: _sync_inline())
                            ie_cmp_by.on_value_change(lambda _: _on_ie_cmp())
                            ie_ag.on_value_change(lambda _: _sync_inline())
                            ie_state.on_value_change(lambda _: _sync_inline())
                            ie_const.on_value_change(lambda _: _sync_inline())
                            ie_cum.on_value_change(lambda _: _sync_inline())
                            ie_haste.on_value_change(lambda _: _sync_inline())
                            ie_starship_sub.on_value_change(lambda _: _sync_inline())
                            ie_split.on_value_change(lambda _: _sync_inline())
                            ie_active.on_value_change(lambda _: _sync_inline())

                            _replot_inline()
                        continue

                    res = _cached_query_statistics(mod)
                    card = ui.card().classes(
                        f"stat-mod-card quiet-row w-full p-4 gap-2 border border-slate-700/50 {span_cls}"
                    )
                    card.props(f'draggable="true" data-mod-id="{mod["id"]}"')
                    with card:
                        with ui.row().classes(
                            "w-full items-start justify-between gap-2 flex-nowrap"
                        ):
                            with ui.row().classes(
                                "items-start gap-1.5 flex-1 min-w-0 overflow-hidden flex-nowrap"
                            ):
                                ui.icon("drag_indicator", size="20px").classes(
                                    "stat-drag-handle opacity-45 hover:opacity-90 mt-0.5 shrink-0"
                                ).props('title="Drag to reorder"')
                                with ui.column().classes("gap-0.5 flex-1 min-w-0 overflow-hidden"):
                                    safe_t = (mod["title"] or "").replace('"', "'")
                                    ui.label(mod["title"]).classes(
                                        "text-base font-bold leading-snug w-full truncate"
                                    ).props(f'title="{safe_t}"')
                            with ui.row().classes("row-actions items-center gap-0.5 shrink-0 flex-nowrap"):
                                ui.button(
                                    icon="open_in_full",
                                    on_click=lambda m=mod: _open_fullscreen(m),
                                ).props('flat round dense size=sm color=sky title="Fullscreen"')
                                ui.button(
                                    icon="width_full" if mod.get("span") != "full" else "width_normal",
                                    on_click=lambda mid=mod["id"]: _toggle_span(mid),
                                ).props(
                                    'flat round dense size=sm color=grey-5 title="Toggle Half / Full Width"'
                                )
                                ui.button(
                                    icon="edit",
                                    on_click=lambda m=mod: _start_inline_edit(m),
                                ).props('flat round dense size=sm color=primary title="Edit Module"')
                                ui.button(
                                    icon="visibility_off",
                                    on_click=lambda mid=mod["id"]: _toggle_hide(mid),
                                ).props('flat round dense size=sm color=amber title="Hide Module"')
                                ui.button(
                                    icon="delete",
                                    on_click=lambda mid=mod["id"]: _delete_module(mid),
                                ).props('flat round dense size=sm color=negative title="Delete Module"')

                        if not res["labels"]:
                            ui.label("No data matches this module's filters.").classes(
                                "text-sm opacity-55 py-12 text-center w-full"
                            )
                        else:
                            ui.echart(
                                _build_echart_option(mod, res),
                                on_point_click=lambda e, c=copy.deepcopy(mod): _handle_point_click(c, e),
                            ).classes("w-full h-72")

            # Attach HTML5 drag-and-drop listeners to all rendered .stat-mod-card elements
            ui.run_javascript(
                """
                (() => {
                  let draggedId = null;
                  document.querySelectorAll('.stat-mod-card[data-mod-id]').forEach(card => {
                    if (card.dataset.dndBound) return;
                    card.dataset.dndBound = '1';
                    card.addEventListener('dragstart', e => {
                      draggedId = card.dataset.modId;
                      card.classList.add('dragging');
                      e.dataTransfer.effectAllowed = 'move';
                      e.dataTransfer.setData('text/plain', draggedId);
                    });
                    card.addEventListener('dragend', () => {
                      card.classList.remove('dragging');
                      document.querySelectorAll('.stat-mod-card.drag-over').forEach(c => c.classList.remove('drag-over'));
                    });
                    card.addEventListener('dragover', e => {
                      e.preventDefault();
                      if (draggedId && card.dataset.modId !== draggedId) {
                        card.classList.add('drag-over');
                      }
                    });
                    card.addEventListener('dragleave', () => {
                      card.classList.remove('drag-over');
                    });
                    card.addEventListener('drop', e => {
                      e.preventDefault();
                      card.classList.remove('drag-over');
                      const targetId = card.dataset.modId;
                      const srcId = draggedId || e.dataTransfer.getData('text/plain');
                      if (srcId && targetId && srcId !== targetId) {
                        emitEvent('reorder_stat_modules', { source_id: srcId, target_id: targetId });
                      }
                    });
                  });
                })();
                """
            )

        def _render_explorer_view() -> None:
            opts = get_gcat_filter_options()

            def _pin_explorer_to_modules() -> None:
                pinned = copy.deepcopy(explorer_cfg)
                pinned["id"] = uuid.uuid4().hex[:8]
                pinned["span"] = "half"
                pinned["hidden"] = False
                modules.append(pinned)
                _save_modules(modules)
                ui.notify(f"Pinned '{pinned['title']}' to your Modules!", type="positive")

            def _apply_template(tpl_cfg: dict[str, Any]) -> None:
                explorer_cfg.clear()
                explorer_cfg.update(copy.deepcopy(tpl_cfg))
                _render_workspace()

            # 1. Quick Templates + Compact Live Controls Card (AT TOP so controls + chart fit on 1 screen)
            with ui.card().classes("w-full p-3.5 gap-2.5"):
                with ui.row().classes("items-center gap-2 flex-wrap"):
                    ui.label("Quick Templates:").classes(
                        "text-xs font-bold uppercase tracking-wider opacity-60 mr-1"
                    )
                    for tpl in EXPLORER_TEMPLATES:
                        ui.button(
                            tpl["label"],
                            icon=tpl["icon"],
                            on_click=lambda c=tpl["cfg"]: _apply_template(c),
                        ).props("outline dense no-caps size=sm color=sky")

                ui.separator().classes("opacity-30")

                # Row 1: Title, Chart, X-Axis, Metric, From, To — fits cleanly on ONE row at 1400px
                with ui.row().classes("w-full items-center gap-2 flex-wrap"):
                    e_title = ui.input(
                        label="Chart Title", value=explorer_cfg.get("title") or ""
                    ).props("outlined dense").classes("flex-1 min-w-[180px]")

                    e_chart = ui.select(
                        CHART_TYPES, value=explorer_cfg.get("chart_type", "bar"), label="Chart"
                    ).props("outlined dense options-dense").classes("w-32")

                    e_dim = ui.select(
                        DIMENSIONS, value=explorer_cfg.get("dimension", "year"), label="X-Axis"
                    ).props("outlined dense options-dense").classes("w-40")

                    e_met = ui.select(
                        METRICS,
                        value=explorer_cfg.get("metric", "distinct_launches"),
                        label="Metric",
                    ).props("outlined dense options-dense").classes("w-40")

                    e_yfrom = ui.number(
                        label="From", value=explorer_cfg.get("year_from", 2015), min=1957, max=2030
                    ).props("outlined dense").classes("w-20")

                    e_yto = ui.number(
                        label="To", value=explorer_cfg.get("year_to", 2026), min=1957, max=2030
                    ).props("outlined dense").classes("w-20")

                # Row 2: Compare Mode + Multi-Series Picker OR Single-Series Filters + Cumulative/Active
                with ui.row().classes("w-full items-center gap-2 flex-wrap"):
                    e_cmp_by = ui.select(
                        COMPARE_MODES,
                        value=explorer_cfg.get("compare_by", "none"),
                        label="Compare Multiple",
                    ).props("outlined dense options-dense").classes("w-44")

                    cmp_mode_now = explorer_cfg.get("compare_by", "none")
                    cmp_opts_now = _compare_options_for_mode(cmp_mode_now, opts)
                    e_cmp_vals = _CheckboxPicker(
                        label="Compare",
                        options=cmp_opts_now,
                        initial_selected=list(explorer_cfg.get("compare_values") or []),
                        empty_label="Select items…",
                        search_placeholder="Search…",
                        on_change=lambda _: _on_explorer_change(),
                        btn_classes="min-w-[230px]",
                    )
                    e_cmp_vals.set_visibility(cmp_mode_now != "none")

                    by_c_map_ex = get_launch_entities_by_country()
                    e_cmp_country_opts = {"": "Select all from country…", **{c: c for c in opts.get("states", []) if c in by_c_map_ex["agencies"]}}
                    e_cmp_country = ui.select(
                        e_cmp_country_opts,
                        value="",
                        with_input=True,
                        label="All from Country",
                    ).props("outlined dense options-dense input-debounce=0").classes("w-44")
                    e_cmp_country.set_visibility(cmp_mode_now in ("agency", "launch_vehicle"))

                    def _on_e_cmp_country() -> None:
                        c_pick = e_cmp_country.value or ""
                        if not c_pick:
                            return
                        cm_now = e_cmp_by.value or "none"
                        bucket_key = "agencies" if cm_now == "agency" else "vehicles"
                        c_items = by_c_map_ex.get(bucket_key, {}).get(c_pick, [])
                        if c_items:
                            e_cmp_vals.set_value(c_items, silent=False)
                            ui.notify(
                                f"Selected all {len(c_items)} {('companies' if cm_now == 'agency' else 'rockets')} from {c_pick}.",
                                type="info",
                            )
                        e_cmp_country.set_value("")

                    e_cmp_country.on_value_change(lambda _: _on_e_cmp_country())

                    single_filter_row = ui.row().classes("items-center gap-2 flex-wrap")
                    single_filter_row.set_visibility(cmp_mode_now == "none")
                    with single_filter_row:
                        e_veh = _CheckboxPicker(
                            label="Rockets",
                            options=opts["vehicles"],
                            initial_selected=_normalize_vehicle_list(explorer_cfg.get("filter_vehicle")),
                            empty_label="All",
                            search_placeholder="Search rockets…",
                            on_change=lambda _: _on_explorer_change(),
                            btn_classes="min-w-[180px]",
                        )

                        e_ag = ui.select(
                            {"all": "All Agencies", **{a: a for a in opts["agencies"]}},
                            value=explorer_cfg.get("filter_agency", "all"),
                            with_input=True,
                            label="Company / Agency",
                        ).props("outlined dense options-dense input-debounce=0").classes("w-40")

                        e_state = ui.select(
                            {"all": "All Countries", **{s: s for s in opts["states"]}},
                            value=explorer_cfg.get("filter_state", "all"),
                            with_input=True,
                            label="Country",
                        ).props("outlined dense options-dense input-debounce=0").classes("w-36")

                        e_const = ui.select(
                            {
                                "all": "All",
                                "any_mega": "All Megaconstellations",
                                **{c: c for c in opts["constellations"]},
                            },
                            value=explorer_cfg.get("filter_constellation", "all"),
                            label="Constellation",
                        ).props("outlined dense options-dense").classes("w-36")

                    e_cum = ui.switch("Cumulative", value=bool(explorer_cfg.get("cumulative")))
                    e_cum.set_visibility(
                        (explorer_cfg.get("dimension") or "year") in _TIME_DIMENSIONS
                    )
                    e_haste = ui.switch(
                        "Include HASTE", value=bool(explorer_cfg.get("include_haste"))
                    )
                    with e_haste:
                        ui.tooltip("Include Rocket Lab's suborbital HASTE flights alongside Electron")
                    e_haste.set_visibility(_should_show_haste_toggle(explorer_cfg))
                    e_starship_sub = ui.switch(
                        "Include Starship suborbital",
                        value=bool(explorer_cfg.get("include_starship_suborbital")),
                    )
                    with e_starship_sub:
                        ui.tooltip("Include Starship Flights 1–13 (suborbital test flights before Flight 14)")
                    e_starship_sub.set_visibility(_should_show_starship_sub_toggle(explorer_cfg))
                    e_split = ui.switch(
                        "Success / Failure",
                        value=bool(explorer_cfg.get("split_outcome")),
                    )
                    with e_split:
                        ui.tooltip("Stack successful launches (green) and failures (red)")
                    e_split.set_visibility(_should_show_split_outcome_toggle(explorer_cfg))
                    e_active = ui.switch(
                        "Active sats only", value=bool(explorer_cfg.get("active_only"))
                    )
                    with e_active:
                        ui.tooltip("Only count satellites currently active in orbit")
                    e_active.set_visibility(
                        (explorer_cfg.get("metric") or "distinct_launches")
                        not in _LAUNCH_ONLY_METRICS
                    )
                    is_rel_now = (explorer_cfg.get("dimension") or "year") == "years_since_first"
                    e_yfrom.set_visibility(not is_rel_now)
                    e_yto.set_visibility(not is_rel_now)

                    def _reset_explorer_filters() -> None:
                        e_cmp_by.set_value("none")
                        e_cmp_vals.set_value([], silent=True)
                        e_veh.set_value([], silent=True)
                        e_ag.set_value("all")
                        e_state.set_value("all")
                        e_const.set_value("all")
                        e_cum.set_value(False)
                        e_haste.set_value(False)
                        e_starship_sub.set_value(False)
                        e_split.set_value(False)
                        e_active.set_value(False)
                        _on_explorer_change()

                    ui.button(
                        "Reset Filters",
                        icon="filter_alt_off",
                        on_click=_reset_explorer_filters,
                    ).props("flat dense no-caps size=sm color=grey-4").classes("ml-auto")

            # 2. Live Chart Card (directly below controls)
            chart_box = ui.column().classes("w-full")

            def _replot_explorer() -> None:
                chart_box.clear()
                res = _cached_query_statistics(explorer_cfg)
                total_v, peak_v = _compute_kpis(explorer_cfg, res)

                with chart_box:
                    with ui.card().classes("w-full p-4 gap-3 border border-sky-500/30"):
                        with ui.row().classes(
                            "w-full items-center justify-between gap-3 flex-nowrap"
                        ):
                            with ui.column().classes("gap-0.5 min-w-0 flex-1 overflow-hidden"):
                                title_txt = explorer_cfg.get("title") or "Quick Chart"
                                ui.label(title_txt).classes(
                                    "text-lg font-bold w-full truncate"
                                ).props(f'title="{title_txt.replace(chr(34), chr(39))}"')
                            with ui.row().classes("items-center gap-2 shrink-0 flex-nowrap"):
                                ui.badge(
                                    f"{'Latest Total' if explorer_cfg.get('cumulative') else 'Total'}: {total_v:,.0f}",
                                    color="primary",
                                ).classes("text-xs font-mono px-2 py-1")
                                ui.badge(f"Peak: {peak_v:,.0f}", color="teal").classes(
                                    "text-xs font-mono px-2 py-1"
                                )
                                ui.button(
                                    "Fullscreen",
                                    icon="open_in_full",
                                    on_click=lambda: _open_fullscreen(copy.deepcopy(explorer_cfg)),
                                ).props("outline dense no-caps color=sky")
                                ui.button(
                                    "Pin to Modules",
                                    icon="push_pin",
                                    on_click=_pin_explorer_to_modules,
                                ).props("color=primary unelevated dense no-caps")

                        if not res["labels"]:
                            ui.label(
                                "No data matches these settings — try adjusting filters or selecting items to compare."
                            ).classes("text-sm opacity-60 py-16 text-center w-full")
                        else:
                            ui.echart(
                                _build_echart_option(explorer_cfg, res),
                                on_point_click=lambda e, c=copy.deepcopy(explorer_cfg): _handle_point_click(c, e),
                            ).classes("w-full h-[380px]")

            def _on_dim_change() -> None:
                new_dim = e_dim.value or "year"
                cur_chart = e_chart.value or "bar"
                is_time = new_dim in _TIME_DIMENSIONS
                if not is_time and cur_chart in ("line", "area"):
                    e_chart.set_value("bar")
                elif is_time and cur_chart in ("pie", "donut", "horizontal_bar"):
                    e_chart.set_value("line" if (e_cmp_by.value or "none") != "none" else "bar")
                e_cum.set_visibility(is_time)
                if not is_time and e_cum.value:
                    e_cum.set_value(False)
                is_rel = new_dim == "years_since_first"
                e_yfrom.set_visibility(not is_rel)
                e_yto.set_visibility(not is_rel)
                _on_explorer_change()

            def _on_metric_change() -> None:
                met = e_met.value or "distinct_launches"
                show_active = met not in _LAUNCH_ONLY_METRICS
                e_active.set_visibility(show_active)
                if not show_active and e_active.value:
                    e_active.set_value(False)
                _on_explorer_change()

            ex_title_state = {"setting": False, "manual": False}

            def _on_explorer_change(_from_title: bool = False) -> None:
                if _from_title:
                    if ex_title_state["setting"]:
                        return
                    raw_t = (e_title.value or "").strip()
                    ex_title_state["manual"] = bool(raw_t)
                    explorer_cfg["title"] = raw_t or _generate_auto_title(explorer_cfg)
                    _replot_explorer()
                    return

                explorer_cfg["chart_type"] = e_chart.value or "bar"
                explorer_cfg["dimension"] = e_dim.value or "year"
                explorer_cfg["metric"] = e_met.value or "distinct_launches"
                explorer_cfg["year_from"] = int(e_yfrom.value or 2000)
                explorer_cfg["year_to"] = int(e_yto.value or 2026)
                explorer_cfg["compare_by"] = e_cmp_by.value or "none"
                explorer_cfg["compare_values"] = e_cmp_vals.get_value()
                explorer_cfg["filter_vehicle"] = _vehicle_list_to_cfg(e_veh.get_value())
                explorer_cfg["filter_agency"] = e_ag.value or "all"
                explorer_cfg["filter_state"] = e_state.value or "all"
                explorer_cfg["filter_constellation"] = e_const.value or "all"
                explorer_cfg["cumulative"] = bool(e_cum.value)
                explorer_cfg["include_haste"] = (
                    bool(e_haste.value)
                    if _should_show_haste_toggle(explorer_cfg)
                    else False
                )
                e_haste.set_visibility(_should_show_haste_toggle(explorer_cfg))
                explorer_cfg["include_starship_suborbital"] = (
                    bool(e_starship_sub.value)
                    if _should_show_starship_sub_toggle(explorer_cfg)
                    else False
                )
                e_starship_sub.set_visibility(_should_show_starship_sub_toggle(explorer_cfg))
                explorer_cfg["split_outcome"] = (
                    bool(e_split.value)
                    if _should_show_split_outcome_toggle(explorer_cfg)
                    else False
                )
                e_split.set_visibility(_should_show_split_outcome_toggle(explorer_cfg))
                explorer_cfg["active_only"] = (
                    bool(e_active.value)
                    if explorer_cfg["metric"] not in _LAUNCH_ONLY_METRICS
                    else False
                )
                if not ex_title_state["manual"]:
                    auto_t = _generate_auto_title(explorer_cfg)
                    ex_title_state["setting"] = True
                    e_title.set_value(auto_t)
                    ex_title_state["setting"] = False
                    explorer_cfg["title"] = auto_t
                else:
                    explorer_cfg["title"] = (e_title.value or "").strip() or _generate_auto_title(explorer_cfg)
                _replot_explorer()

            def _on_compare_mode_change() -> None:
                mode = e_cmp_by.value or "none"
                explorer_cfg["compare_by"] = mode
                new_opts = _compare_options_for_mode(mode, opts)
                e_cmp_vals.set_options(new_opts, selected=(new_opts[:3] if mode != "none" else []))
                e_cmp_vals.set_visibility(mode != "none")
                e_cmp_country.set_visibility(mode in ("agency", "launch_vehicle"))
                single_filter_row.set_visibility(mode == "none")
                if mode != "none":
                    e_veh.set_value([])
                    e_ag.set_value("all")
                    e_state.set_value("all")
                    e_const.set_value("all")
                _on_explorer_change()

            e_title.on_value_change(lambda _: _on_explorer_change(_from_title=True))
            e_chart.on_value_change(lambda _: _on_explorer_change())
            e_dim.on_value_change(lambda _: _on_dim_change())
            e_met.on_value_change(lambda _: _on_metric_change())
            e_yfrom.on_value_change(lambda _: _on_explorer_change())
            e_yto.on_value_change(lambda _: _on_explorer_change())
            e_cmp_by.on_value_change(lambda _: _on_compare_mode_change())
            e_ag.on_value_change(lambda _: _on_explorer_change())
            e_state.on_value_change(lambda _: _on_explorer_change())
            e_const.on_value_change(lambda _: _on_explorer_change())
            e_cum.on_value_change(lambda _: _on_explorer_change())
            e_haste.on_value_change(lambda _: _on_explorer_change())
            e_starship_sub.on_value_change(lambda _: _on_explorer_change())
            e_split.on_value_change(lambda _: _on_explorer_change())
            e_active.on_value_change(lambda _: _on_explorer_change())

            _replot_explorer()

        def _render_workspace() -> None:
            is_mod_mode = page_state["mode"] == "modules"
            mod_actions_row.set_visibility(is_mod_mode)
            _render_hidden_tray()
            workspace_container.clear()
            with workspace_container:
                if is_mod_mode:
                    _render_modules_view()
                else:
                    _render_explorer_view()

        async def _sync_data() -> None:
            sync_btn.disable()
            sync_btn.set_text("Syncing…")
            try:
                res = await run_gcat_sync_now()
                if res["ok"]:
                    ui.notify(
                        f"Synced GCAT catalog & launch history ({res['count']:,} objects).",
                        type="positive",
                    )
                else:
                    ui.notify(f"Sync failed/offline: {res['error']}", type="warning")
                _render_workspace()
            finally:
                sync_btn.set_text("Sync Data")
                sync_btn.enable()

        sync_btn.on_click(_sync_data)
        _render_workspace()

    if register_route:
        ui.page("/statistics")(statistics_page)
    return statistics_page
