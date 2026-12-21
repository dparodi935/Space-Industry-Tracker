"""Human-readable name normalization for GCAT/launchlog country and operator codes."""

STATE_NAMES: dict[str, str] = {
    "US": "US",
    "UK": "UK",
    "CN": "China",
    "RU": "Russia",
    "SU": "Soviet Union",
    "F": "France",
    "J": "Japan",
    "IN": "India",
    "NZ": "New Zealand",
    "D": "Germany",
    "I": "Italy",
    "CA": "Canada",
    "KR": "South Korea",
    "KP": "North Korea",
    "E": "Spain",
    "AU": "Australia",
    "IL": "Israel",
    "TR": "Turkey",
    "BR": "Brazil",
    "TW": "Taiwan",
    "FI": "Finland",
    "L": "Luxembourg",
    "UY": "Uruguay",
    "IR": "Iran",
    "AE": "United Arab Emirates",
    "SA": "Saudi Arabia",
    "SE": "Sweden",
    "NO": "Norway",
    "NL": "Netherlands",
    "AR": "Argentina",
    "MX": "Mexico",
    "CH": "Switzerland",
    "BE": "Belgium",
    "PL": "Poland",
    "UA": "Ukraine",
    "KZ": "Kazakhstan",
    "SG": "Singapore",
    "ID": "Indonesia",
    "TH": "Thailand",
    "VN": "Vietnam",
    "EG": "Egypt",
    "ZA": "South Africa",
    "CZ": "Czech Republic",
    "GR": "Greece",
    "PT": "Portugal",
    "AT": "Austria",
    "DK": "Denmark",
    "I-ESA": "European Space Agency",
    "I-EU": "European Union",
    "I-INT": "Intelsat",
    "I-INM": "Inmarsat",
    "I-EUT": "Eutelsat",
    "I-EUM": "EUMETSAT",
    "I-NATO": "NATO",
    "I-ARAB": "Arabsat",
}

OPERATOR_NAMES: dict[str, str] = {
    # Commercial Launch Providers
    "SPX": "SpaceX",
    "SPXS": "SpaceX",
    "RLABN": "Rocket Lab",
    "RLABU": "Rocket Lab",
    "RLAB": "Rocket Lab",
    "ULAL": "United Launch Alliance",
    "ULAB": "United Launch Alliance",
    "ULA": "United Launch Alliance",
    "AE": "Arianespace",
    "BO": "Blue Origin",
    "BLUE": "Blue Origin",
    "FFLY": "Firefly Aerospace",
    "FIREFLY": "Firefly Aerospace",
    "RELA": "Relativity Space",
    "ASTRA": "Astra",
    "ASTRV": "Astra",
    "VO": "Virgin Orbit",
    "GKLS": "GK Launch Services",
    "NGIS": "Northrop Grumman",
    "NG": "Northrop Grumman",
    "OSC": "Orbital Sciences",
    "OSCC": "Orbital Sciences",
    "BLS": "Boeing",
    "MDSSC": "McDonnell Douglas",
    "LMA": "Lockheed Martin",
    "LMC": "Lockheed Martin",
    "GDSS": "General Dynamics",
    "MHI": "Mitsubishi Heavy Industries",
    "AVIO": "Avio",
    "ISAR": "Isar Aerospace",
    "PLD": "PLD Space",
    # Chinese Launch & Space Operators
    "CALT": "China Aerospace (CALT)",
    "SAST": "China Aerospace (SAST)",
    "ZHSH/SAST": "China Aerospace (SAST)",
    "ZHSH": "China Aerospace (SAST)",
    "CASC": "China Aerospace (CASC)",
    "CNSA": "China National Space Administration",
    "EXPACE": "ExPace",
    "ZKYT": "CAS Space",
    "CASS": "CAS Space",
    "GALEN": "Galactic Energy",
    "XIDO": "Galactic Energy",
    "LAND": "LandSpace",
    "LANDSP": "LandSpace",
    "CZHJ": "China Rocket",
    "ORIEN": "Orienspace",
    "TIANB": "Space Pioneer",
    "ISPACE": "i-Space",
    "XJRY": "i-Space",
    "IRSA": "Iranian Space Agency",
    "ZXW": "China SatNet (Guowang)",
    "YUANX": "SpaceSail (Qianfan)",
    "GEESP": "Geespace",
    "CGSTL": "Chang Guang Satellite",
    "CAST": "China Academy of Space Technology",
    "GUOG": "Guodian Gaoke",
    "CENTI": "Centispace",
    # Russian / Soviet Operators
    "RVSN": "Soviet Strategic Rocket Forces",
    "RVSNR": "Russian Strategic Rocket Forces",
    "UNKS": "Soviet Space Forces",
    "VKSR": "Russian Aerospace Forces",
    "VVKO": "Russian Aerospace Defence Forces",
    "VVKOV": "Russian Aerospace Defence Forces",
    "KVR": "Russian Space Forces",
    "FKA": "Roscosmos",
    "ROSK": "Roscosmos",
    "KHRU": "Khrunichev",
    "KHRR": "Khrunichev",
    "ILSK": "International Launch Services",
    "STSM": "Starsem",
    "NPOE": "Energia",
    "GUKOS": "Soviet Space Command",
    "GUKOSR": "Russian Space Command",
    "PVO": "Soviet Air Defence Forces",
    "VMF": "Soviet Navy",
    "PKO": "Russian Space Surveillance",
    # US Government & Agencies
    "GSFC": "NASA Goddard",
    "JSC/MSFC": "NASA Space Shuttle",
    "MSFC": "NASA Marshall",
    "LERC": "NASA Glenn",
    "LARCN": "NASA Langley",
    "KSC": "NASA Kennedy",
    "NASA": "NASA",
    "AFSSD": "US Air Force",
    "SAMSO": "US Air Force",
    "AFSD": "US Air Force",
    "AFBMD": "US Air Force",
    "AFSMC": "US Space Force",
    "USSF": "US Space Force",
    "NRO": "National Reconnaissance Office",
    "NOAA": "NOAA",
    # International Space Agencies
    "ISRO": "Indian Space Research Organisation",
    "JAXA": "Japan Aerospace Exploration Agency",
    "NASDA": "Japan Space Agency (NASDA)",
    "ISAS": "Japan Space Science (ISAS)",
    "ESA": "European Space Agency",
    "CNES": "French Space Agency",
    "KARI": "Korea Aerospace Research Institute",
    "ISA": "Iranian Space Agency",
    "IAI": "Israel Aerospace Industries",
    # Major Satellite Operators
    "KUIP": "Amazon Kuiper",
    "ONEWEB": "OneWeb",
    "IRIDS": "Iridium",
    "PLANET": "Planet Labs",
    "SPIRE": "Spire Global",
}


def normalize_state_name(code: str | None) -> str:
    raw = (code or "").strip()
    if not raw or raw == "-":
        return ""
    return STATE_NAMES.get(raw.upper(), raw)


def normalize_operator_name(code: str | None) -> str:
    raw = (code or "").strip()
    if not raw or raw == "-":
        return ""
    up = raw.upper()
    if up in OPERATOR_NAMES:
        return OPERATOR_NAMES[up]
    # Handle slash-combined codes like "ZHSH/SAST" or "SPX/NASA"
    if "/" in up:
        first = up.split("/")[0].strip()
        if first in OPERATOR_NAMES:
            return OPERATOR_NAMES[first]
    return raw


def resolve_launch_country(
    raw_state: str | None, agency: str | None = None, launch_site: str | None = None
) -> str:
    """Resolve standardized launching country/bloc for launch statistics.

    Conventions:
    - Rocket Lab launches from New Zealand (Mahia) are attributed to 'US'.
    - Guiana Space Centre (CSG, French Guiana), Arianespace, and ESA launches are attributed to 'Europe'.
    """
    ag = normalize_operator_name(agency)
    site = (launch_site or "").strip().upper()
    st = normalize_state_name(raw_state)

    if ag == "Rocket Lab":
        return "US"
    if site == "CSG" or ag in ("Arianespace", "European Space Agency") or st == "European Space Agency":
        return "Europe"
    return st
