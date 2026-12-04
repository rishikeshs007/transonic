#!/usr/bin/env python3
"""Collect and classify aerospace vacancies published in India.

Sources include Indian employer/recruitment pages, supported public ATS feeds,
Adzuna's India job API, and optional Indian job-board API connectors.
No authenticated or direct LinkedIn/Indeed/Naukri scraping is performed.
"""
from __future__ import annotations

import hashlib
import html
import json
import logging
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

import requests

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CONFIG = ROOT / "config"
LOG = logging.getLogger("transonic")
SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "Transonic-India-Aerospace-Index/0.2 (+public vacancy index; contact via repository)",
    "Accept": "application/json, application/ld+json;q=0.9, */*;q=0.8",
})

CATEGORY_TERMS: dict[str, tuple[str, ...]] = {
    "Guidance, Navigation & Control": (
        "guidance", "navigation", "gnc", "g&c", "flight control", "flight controls",
        "flight dynamics", "autopilot", "attitude control", "control systems", "control engineer",
    ),
    "Propulsion & Power": (
        "propulsion", "rocket engine", "turbomachinery", "combustion", "thruster",
        "engine test", "engine systems", "power systems", "electric propulsion",
    ),
    "Aerodynamics & Flight Sciences": (
        "aerodynamic", "aerodynamics", "flight sciences", "computational fluid",
        "cfd", "wind tunnel", "fluid dynamics", "loads and performance",
    ),
    "Avionics & Embedded Systems": (
        "avionics", "embedded", "firmware", "fpga", "electronics engineer", "pcb",
        "rtos", "do-178", "flight software", "hardware engineer",
    ),
    "Structures & Materials": (
        "structures", "structural", "stress engineer", "finite element", "fea",
        "composites", "materials engineer", "mechanical design", "nastran",
    ),
    "Spacecraft & Satellite Systems": (
        "satellite", "spacecraft", "payload", "space systems", "satcom", "earth observation",
        "mission systems", "rf systems", "ground segment",
    ),
    "Autonomy & Aerospace Software": (
        "autonomy", "autonomous", "robotics", "machine learning", "computer vision",
        "software engineer", "simulation software", "perception", "artificial intelligence",
    ),
    "Manufacturing, Integration & Test": (
        "manufacturing", "production engineer", "integration and test", "integration engineer",
        "test engineer", "quality engineer", "assembly", "industrialisation", "ndt",
    ),
    "Mission & Flight Operations": (
        "mission operations", "flight operations", "launch operations", "mission control",
        "range operations", "ground operations", "mission operator",
    ),
    "Systems Engineering": (
        "systems engineer", "systems engineering", "system architecture", "requirements",
        "verification", "validation", "ivv", "systems integration",
    ),
    "Propellant & Materials Research": (
        "propellant chemistry", "propellant formulation", "surface treatment", "passivation",
        "corrosion science", "catalyst research", "polymer research", "elastomer",
        "materials compatibility", "electrochemistry", "heterogeneous catalysis",
    ),
    "Instrumentation & Test Engineering": (
        "instrumentation", "data acquisition", "daq architecture", "test facility",
        "sensor calibration", "labview", "scada", "valve actuation", "test rig",
    ),
}

AEROSPACE_TERMS = (
    "aerospace", "aeronautic", "aviation", "aircraft", "airframe", "avionics", "propulsion",
    "satellite", "spacecraft", "space vehicle", "launch vehicle", "rocket", "orbital",
    "flight control", "flight dynamics", "aerodynamic", "uav", "uas", "drone",
    "defence aerospace", "defense aerospace", "space systems", "payload engineer",
    "mission operations", "airworthiness", "turbofan", "turbine engine", "space launch",
)

SKILL_TERMS = [
    "MATLAB", "Simulink", "Python", "C++", "C", "Embedded C", "ROS 2", "Linux",
    "DO-178C", "ARP4754A", "STK", "CATIA", "Siemens NX", "SolidWorks", "ANSYS",
    "Nastran", "OpenFOAM", "CFD", "FEA", "FPGA", "Verilog", "VHDL", "RTOS",
    "CAN bus", "Ethernet", "PCB design", "GNSS", "RF", "GD&T", "CAD", "AIT",
    "systems engineering", "requirements management", "LabVIEW", "Git", "Agile",
    "AS9100D", "pressure vessel design", "AIAA S-080/081", "ASME BPVC",
    "instrumentation", "data acquisition", "SCADA", "PLC", "XPS", "EIS", "SEM/EDS",
    "catalyst synthesis", "BET", "TGA", "FTIR", "elastomers", "polymer coating",
]

COUNTRY_ALIASES = {
    "united states": "United States", "usa": "United States", "us": "United States",
    "united kingdom": "United Kingdom", "uk": "United Kingdom", "great britain": "United Kingdom",
    "india": "India", "in": "India", "bharat": "India", "germany": "Germany", "france": "France", "italy": "Italy",
    "canada": "Canada", "australia": "Australia", "netherlands": "Netherlands",
    "spain": "Spain", "sweden": "Sweden", "switzerland": "Switzerland", "japan": "Japan",
    "singapore": "Singapore", "new zealand": "New Zealand", "poland": "Poland",
    "israel": "Israel", "uae": "United Arab Emirates", "united arab emirates": "United Arab Emirates",
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso_now() -> str:
    return utc_now().isoformat().replace("+00:00", "Z")


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        LOG.warning("Could not read %s: %s", path, exc)
        return default


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def request_json(url: str, params: dict[str, Any] | None = None, timeout: int = 25) -> Any:
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            response = SESSION.get(url, params=params, timeout=timeout)
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
            if attempt < 1:
                time.sleep(1.0)
    parts = urlsplit(url)
    safe_endpoint = f"{parts.netloc}{parts.path}"
    raise RuntimeError(f"GET {safe_endpoint} failed ({type(last_error).__name__})")


def strip_markup(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        value = " ".join(map(str, value))
    if isinstance(value, dict):
        value = value.get("text") or value.get("name") or value.get("value") or ""
    value = html.unescape(str(value))
    value = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", value)
    value = re.sub(r"(?s)<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def pick(raw: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = raw.get(key)
        if value not in (None, "", [], {}):
            return value
    return None


def parse_date(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        # Handle common millisecond and second Unix timestamps.
        timestamp = value / 1000 if value > 10_000_000_000 else value
        try:
            return datetime.fromtimestamp(timestamp, timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        except (ValueError, OSError, OverflowError):
            return None
    value = str(value).strip()
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            parsed = datetime.strptime(value[:30], fmt).replace(tzinfo=timezone.utc)
            return parsed.isoformat().replace("+00:00", "Z")
        except ValueError:
            continue
    return None


def object_name(value: Any) -> str:
    if isinstance(value, dict):
        return strip_markup(pick(value, "name", "legalName", "displayName", "display_name", "value"))
    return strip_markup(value)


def location_details(raw: dict[str, Any]) -> tuple[str, str | None]:
    value = pick(raw, "location", "locations", "jobLocation", "workplace", "address")
    if isinstance(value, list):
        value = value[0] if value else ""
    country = strip_markup(pick(raw, "country", "location_country", "countryName")) or ""
    if isinstance(value, dict):
        address = value.get("address") if isinstance(value.get("address"), dict) else value
        parts = [strip_markup(address.get(k)) for k in ("addressLocality", "addressRegion", "postalCode", "addressCountry")]
        parts = [p for p in parts if p]
        text_value = ", ".join(dict.fromkeys(parts)) or strip_markup(pick(value, "name", "displayName", "display_name", "label"))
        country = country or strip_markup(address.get("addressCountry"))
        if not country and isinstance(value.get("area"), list) and value["area"]:
            country = strip_markup(value["area"][0])
        if not country and isinstance(value.get("address"), dict):
            country = strip_markup(value["address"].get("addressCountry"))
    else:
        text_value = strip_markup(value)
    normalized_country = None
    lower = country.lower()
    for alias, proper in COUNTRY_ALIASES.items():
        if alias in lower:
            normalized_country = proper
            break
    if not normalized_country and text_value:
        lower_location = text_value.lower()
        for alias, proper in COUNTRY_ALIASES.items():
            if re.search(rf"\b{re.escape(alias)}\b", lower_location):
                normalized_country = proper
                break
    if not normalized_country:
        normalized_country = country or None
    return text_value or "Location not specified", normalized_country


def normalize_url(value: Any) -> str:
    if isinstance(value, dict):
        value = value.get("url") or value.get("href") or value.get("uri")
    url = strip_markup(value)
    if not url:
        return ""
    if url.startswith("//"):
        url = "https:" + url
    if not url.startswith(("http://", "https://")):
        return ""
    parts = urlsplit(url)
    # Preserve identifiers used by common job boards; remove analytics/tracking parameters.
    keep = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if not (k.lower().startswith("utm_") or k.lower() in {"fbclid", "gclid", "mc_cid", "mc_eid", "trk", "trackingid"})]
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path.rstrip("/"), urlencode(keep), ""))


def canonical_id(url: str, company: str, title: str, location: str) -> str:
    # Prefer a cross-source fingerprint so the same vacancy found on an ATS and
    # an aggregator is represented once. Requisition IDs can be added later
    # for employers with genuinely parallel roles sharing title and location.
    normalized = [re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", part.lower())).strip()
                  for part in (company, title, location)]
    key = "|".join(normalized) or url
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:18]


def infer_seniority(title: str, description: str) -> str:
    text = f"{title} {description[:1600]}".lower()
    if re.search(r"\b(intern|internship|co-op|industrial placement)\b", text):
        return "Internship"
    if re.search(r"\b(graduate|new grad|early career|entry.level|junior|trainee|apprentice)\b", text):
        return "Graduate / Entry level"
    if re.search(r"\b(chief|vice president|vp |director|head of)\b", title.lower()):
        return "Director / Executive"
    if re.search(r"\b(principal|staff|fellow|distinguished)\b", title.lower()):
        return "Principal / Staff"
    if re.search(r"\b(lead|manager|supervisor)\b", title.lower()):
        return "Lead / Manager"
    if re.search(r"\b(senior| sr\.?\b)\b", title.lower()):
        return "Senior"
    return "Not specified"


def infer_arrangement(raw: dict[str, Any], description: str) -> str | None:
    candidate = strip_markup(pick(raw, "workArrangement", "work_arrangement", "workplaceType", "remoteType", "arrangement")).lower()
    text_value = f"{candidate} {description[:1800]}".lower()
    if "hybrid" in text_value:
        return "Hybrid"
    if "remote" in text_value:
        return "Remote"
    if any(x in text_value for x in ("on-site", "onsite", "in office", "on site")):
        return "On-site"
    return None


def extract_skills(text_value: str) -> list[str]:
    lower = text_value.lower()
    found = []
    for skill in SKILL_TERMS:
        pattern = re.escape(skill.lower())
        if re.search(rf"(?<![a-z0-9]){pattern}(?![a-z0-9])", lower):
            found.append(skill)
    return found[:8]


def classify_categories(title: str, description: str, industry: str) -> list[str]:
    full_text = f"{title} {description[:6000]} {industry}".lower()
    scores: list[tuple[int, str]] = []
    for category, terms in CATEGORY_TERMS.items():
        score = sum(1 for term in terms if term in full_text)
        if score:
            scores.append((score, category))
    scores.sort(key=lambda item: (-item[0], list(CATEGORY_TERMS).index(item[1])))
    if not scores:
        title_lower = title.lower()
        if re.search(r"\b(finance|accounting|human resources|recruiter|talent|legal|marketing|sales|business development|communications)\b", title_lower):
            return ["Corporate & Commercial"]
        if re.search(r"\b(procurement|supply chain|contracts|programme|program manager|project manager|logistics)\b", title_lower):
            return ["Programmes & Supply Chain"]
        if re.search(r"\b(operations|maintenance|facilities|safety|security|administrator)\b", title_lower):
            return ["Operations & Support"]
        if re.search(r"\b(engineer|engineering|scientist|technician|test|research|technical)\b", title_lower):
            return ["Aerospace Engineering"]
        return ["Other Aerospace Roles"]
    selected = [category for _, category in scores[:2]]
    return selected


def is_aerospace_relevant(title: str, company: str, description: str, industry: str, aliases: set[str]) -> bool:
    company_lookup = company.casefold().strip()
    if (company_lookup in aliases or company_key(company) in aliases) and re.search(r"\b(engineer|engineering|technician|technical|test|flight|software|firmware|hardware|manufacturing|quality|scientist|researcher|designer|robotics|mission|systems|avionics|propulsion|intern)\b", title.lower()):
        return True
    industry_lower = industry.lower()
    if any(term in industry_lower for term in ("aerospace", "aviation", "space", "aeronaut", "defence", "defense")):
        return True
    title_lower = title.lower()
    # For description-only matches require a technical aerospace term, not generic "space".
    if any(term in title_lower for term in AEROSPACE_TERMS):
        return True
    desc = description.lower()
    technical_terms = [term for term in AEROSPACE_TERMS if term not in {"uav", "uas", "drone"}]
    return sum(1 for term in technical_terms if term in desc) >= 2 or any(
        term in desc for term in ("aerospace engineer", "airworthiness", "flight control system", "satellite payload", "launch vehicle")
    )


def company_key(value: Any) -> str:
    """Normalise common legal suffixes so board variants map to one employer."""
    text_value = re.sub(r"[^a-z0-9]+", " ", strip_markup(value).casefold()).strip()
    suffixes = {"private", "pvt", "limited", "ltd", "inc", "incorporated", "llp", "llc", "plc"}
    tokens = text_value.split()
    while tokens and tokens[-1] in suffixes:
        tokens.pop()
    if len(tokens) >= 2 and tokens[-2:] in (["private", "limited"], ["pvt", "ltd"]):
        tokens = tokens[:-2]
    return " ".join(tokens)


def discover_company_aliases(companies_config: dict[str, Any]) -> set[str]:
    aliases: set[str] = set()
    for company in companies_config.get("companies", []):
        values = [company.get("name", ""), *company.get("aliases", [])]
        for value in values:
            raw = strip_markup(value).casefold()
            key = company_key(value)
            if raw:
                aliases.add(raw)
            if key:
                aliases.add(key)
    return aliases


def canonical_company_name(value: Any, companies_config: dict[str, Any]) -> str:
    key = company_key(value)
    if not key:
        return strip_markup(value)
    for item in companies_config.get("companies", []):
        candidates = [item.get("name", ""), *item.get("aliases", [])]
        if any(key == company_key(candidate) for candidate in candidates):
            return strip_markup(item.get("name")) or strip_markup(value)
    return strip_markup(value)


def get_first_list(payload: Any) -> list[dict[str, Any]]:
    """Extract job-like objects from several common feed envelopes."""
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if not isinstance(payload, dict):
        return []
    for key in ("jobs", "results", "items", "listings", "data", "records", "postings"):
        value = payload.get(key)
        if isinstance(value, list):
            return [x for x in value if isinstance(x, dict)]
        if isinstance(value, dict):
            nested = get_first_list(value)
            if nested:
                return nested
    # Some schema feeds wrap each JobPosting in an @graph list.
    graph = payload.get("@graph")
    if isinstance(graph, list):
        return [x for x in graph if isinstance(x, dict)]
    # Last-resort: treat a single object as one job if it has a title-like field.
    if pick(payload, "title", "name", "jobTitle"):
        return [payload]
    return []


def summarize_public_jd(description: str) -> tuple[str, list[str], str]:
    """Create a conservative JD summary from visible employer text only.

    Returns (summary, bullets, status). If the source exposes only a title/card,
    the summary stays empty and the UI explicitly labels the JD unavailable.
    """
    if not description:
        return "", [], "title_only"

    raw_text = str(description)
    soup = BeautifulSoup(raw_text, "html.parser") if "<" in raw_text and ">" in raw_text else None
    bullets: list[str] = []
    if soup:
        for item in soup.find_all("li"):
            candidate = strip_markup(item.get_text(" ", strip=True))
            if len(candidate) >= 28 and candidate not in bullets:
                bullets.append(candidate)
            if len(bullets) >= 4:
                break
    plain = strip_markup(raw_text)
    # Career-card metadata is not part of the job description.
    plain = re.sub(r"^(?:full[ -]?time|part[ -]?time|internship|contract)\s+", "", plain, flags=re.I)
    plain = re.sub(r"^[A-Z][A-Za-z .'-]{2,35},\s*(?:India|Maharashtra|Karnataka|Telangana)\s+", "", plain, flags=re.I)
    plain = re.sub(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", "", plain)

    # Prefer a role objective / overview and stop before the requirement dump.
    section_match = re.search(
        r"(?:Role Objective|Role Overview|Job Summary|About the Role|The Opportunity)\s*[:：]?\s*(.*)",
        plain, re.I,
    )
    if section_match:
        plain = section_match.group(1).strip()
    plain = re.split(
        r"\b(?:Key Responsibilities|Responsibilities|Experience & Background|Experience Requirements|Qualifications|Ideal Candidate Profile|What We Offer)\b",
        plain, maxsplit=1, flags=re.I,
    )[0].strip()
    plain = re.sub(r"\s+", " ", plain).strip(" ·•-–—")
    # Exclude fragments that are clearly only navigation or employer boilerplate.
    if len(plain) < 70:
        plain = re.sub(r"\s+", " ", strip_markup(raw_text)).strip()

    if len(plain) < 70:
        return "", bullets, "role_index" if len(strip_markup(raw_text)) > 25 else "title_only"

    sentences = re.split(r"(?<=[.!?])\s+", plain)
    summary = " ".join(sentences[:2]).strip()
    if len(summary) > 440:
        summary = summary[:437].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"
    # A role overview should be a useful summary, not merely an employer tagline.
    if len(summary) < 70:
        summary = plain[:320].rsplit(" ", 1)[0]
    bullets = bullets[:3]
    return summary, bullets, "full_summary"


def normalize_job(
    raw: dict[str, Any],
    source: str,
    source_type: str,
    aliases: set[str],
    company_fallback: str | None = None,
    *,
    country_default: str | None = None,
    india_only: bool = False,
    source_page_url: str | None = None,
) -> dict[str, Any] | None:
    title = strip_markup(pick(raw, "title", "jobTitle", "name", "position"))
    organization = pick(raw, "company", "companyName", "hiringOrganization", "employer", "organization")
    company = object_name(organization) or strip_markup(company_fallback)
    if not title or not company:
        return None
    # Reject scraped ordinal artifacts and marketing slogans; these are not vacancies.
    if re.fullmatch(r"\s*(?:job\s*)?\d+[.)]?\s*", title, re.I):
        return None
    if title.casefold().strip(" .!—–-") in {"build fast test faster", "build fast, test faster", "test faster"}:
        return None
    if len(title) < 4 or len(title) > 180:
        return None
    location, country = location_details(raw)
    if not country and country_default:
        country = country_default
    if india_only and (country or "").casefold() != "india":
        return None
    raw_description = pick(raw, "description", "content", "jobDescription", "summary", "excerpt")
    description = strip_markup(raw_description)
    jd_summary, jd_bullets, jd_status = summarize_public_jd(raw_description if raw_description is not None else description)
    industry_value = pick(raw, "industry", "sector", "category")
    industry = object_name(industry_value) if isinstance(industry_value, dict) else strip_markup(industry_value)
    url = normalize_url(pick(raw, "applyUrl", "apply_url", "apply_link", "applicationUrl", "application_url", "absolute_url", "jobUrl", "job_url", "redirect_url", "url", "canonical_url", "hostedUrl", "link"))
    if not url and source_page_url:
        url = normalize_url(source_page_url)
    if not url:
        return None
    if not is_aerospace_relevant(title, company, description, industry, aliases):
        return None
    categories = classify_categories(title, description, industry)
    skills = extract_skills(f"{title} {description}")
    posted = parse_date(pick(raw, "datePosted", "date_posted", "postedAt", "publishedAt", "published_at", "createdAt", "created_at", "firstPublished", "created"))
    deadline = parse_date(pick(raw, "validThrough", "valid_through", "application_deadline", "closing_date", "last_date"))
    if deadline:
        try:
            if datetime.fromisoformat(deadline.replace("Z", "+00:00")).date() < utc_now().date():
                return None
        except ValueError:
            pass
    employment = pick(raw, "employmentType", "employment_type", "commitment", "type", "job_type")
    if isinstance(employment, list):
        employment = ", ".join(str(x) for x in employment)
    elif isinstance(employment, dict):
        employment = object_name(employment)
    arrangement = infer_arrangement(raw, description)
    seniority = infer_seniority(title, description)
    job_id = canonical_id(url, company, title, location)
    return {
        "id": job_id,
        "title": title,
        "company": company,
        "location": location,
        "location_country": country,
        "region": location if location and location != "Location not specified" else (country or "Other / not specified"),
        "categories": categories,
        "category": categories[0],
        "skills": skills,
        "seniority": seniority,
        "employment_type": strip_markup(employment) or None,
        "work_arrangement": arrangement,
        "date_posted": posted,
        "application_deadline": deadline,
        "requisition_id": strip_markup(pick(raw, "requisitionId", "requisition_id", "job_id", "Job_ID", "Posting_ID", "id")) or None,
        "url": url,
        "source_page": source_page_url or None,
        "verification_status": (
            "employer / official source"
            if any(marker in source_type.lower() for marker in ("official", "government", "company ats"))
            else "third-party listing — verify employer posting"
        ),
        "source": source,
        "source_type": source_type,
        "industry": industry or None,
        "description_excerpt": description[:320] if description else "",
        "jd_summary": jd_summary,
        "jd_bullets": jd_bullets,
        "jd_status": jd_status,
    }


def request_text(url: str, timeout: int = 25) -> str:
    """Fetch a public HTML page once, with bounded retries and a clear error."""
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            response = SESSION.get(url, timeout=timeout)
            response.raise_for_status()
            return response.text
        except requests.RequestException as exc:
            last_error = exc
            if attempt < 1:
                time.sleep(1.0)
    parts = urlsplit(url)
    raise RuntimeError(f"GET {parts.netloc}{parts.path} failed ({type(last_error).__name__})")


def flatten_jsonld(value: Any) -> list[dict[str, Any]]:
    """Return every JobPosting object in a JSON-LD tree."""
    found: list[dict[str, Any]] = []
    if isinstance(value, list):
        for item in value:
            found.extend(flatten_jsonld(item))
    elif isinstance(value, dict):
        kind = value.get("@type", [])
        kinds = [kind] if isinstance(kind, str) else kind
        if any(str(item).casefold() == "jobposting" for item in kinds or []):
            found.append(value)
        for key, child in value.items():
            if key not in {"@context", "@type"}:
                found.extend(flatten_jsonld(child))
    return found


def extract_jsonld_jobs(soup: BeautifulSoup) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for script in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
        raw = script.string or script.get_text(" ", strip=True)
        if not raw:
            continue
        try:
            payload = json.loads(raw.strip())
        except json.JSONDecodeError:
            continue
        rows.extend(flatten_jsonld(payload))
    return rows


def normalized_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def find_header_index(headers: list[str], aliases: tuple[str, ...]) -> int | None:
    normalized = [normalized_header(item) for item in headers]
    for alias in aliases:
        target = normalized_header(alias)
        for index, header in enumerate(normalized):
            if header == target or target in header or header in target:
                return index
    return None


def parse_html_table_rows(soup: BeautifulSoup, source: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse employer/recruitment tables by header meaning, not fixed row positions."""
    result: list[dict[str, Any]] = []
    aliases = {
        "title": ("post", "designation", "job title", "position", "vacancy", "name of post", "job opening"),
        "location": ("location", "place of posting", "unit", "division"),
        "date_posted": ("opening date", "issue date", "date of advertisement", "posted on", "advertisement date"),
        "deadline": ("last date of submission", "last date", "due date", "closing date", "application end date"),
        "experience": ("experience", "work experience"),
        "department": ("department", "discipline", "functional area", "group"),
        "job_id": ("job id", "requisition id", "advertisement number", "advt no", "reference number"),
        "industry": ("industry type", "industry"),
    }
    configured_aliases = source.get("header_aliases", {})
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        header_candidates = []
        for candidate in rows[:8]:
            cells = candidate.find_all(["th", "td"])
            if not cells:
                continue
            headers_try = [cell.get_text(" ", strip=True) for cell in cells]
            score = 0
            for field, defaults in aliases.items():
                options = tuple(configured_aliases.get(field, [])) + defaults
                if find_header_index(headers_try, options) is not None:
                    score += 2 if field == "title" else 1
            score += min(2, len(candidate.find_all("th")))
            header_candidates.append((score, candidate, headers_try))
        if not header_candidates:
            continue
        score, header_row, headers = max(header_candidates, key=lambda item: item[0])
        if score < 2:
            continue
        indices: dict[str, int] = {}
        for field, defaults in aliases.items():
            options = tuple(configured_aliases.get(field, [])) + defaults
            index = find_header_index(headers, options)
            if index is not None:
                indices[field] = index
        if "title" not in indices:
            continue
        for row in rows:
            if row is header_row:
                continue
            cells = row.find_all(["td", "th"])
            if len(cells) <= indices["title"]:
                continue
            values = [cell.get_text(" ", strip=True) for cell in cells]
            title = values[indices["title"]].strip()
            if not title or normalized_header(title) in {"post", "designation", "job title", "position"}:
                continue
            row_text = " ".join(values)
            if any(re.search(pattern, row_text, re.I) for pattern in source.get("exclude_patterns", [
                r"\b(short.?listed|selected candidates?|result|corrigendum|addendum|admit card|interview schedule)\b"
            ])):
                continue
            def field_value(name: str) -> str:
                idx = indices.get(name)
                return values[idx].strip() if idx is not None and idx < len(values) else ""
            link = ""
            for cell in cells:
                anchor = cell.find("a", href=True)
                if anchor:
                    link = urljoin(source["url"], anchor["href"])
                    break
            row_description = " | ".join(x for x in [
                field_value("department"), field_value("experience"), field_value("industry"),
                f"Reference: {field_value('job_id')}" if field_value("job_id") else "",
            ] if x)
            raw = {
                "title": title,
                "company": source.get("company"),
                "location": field_value("location") or source.get("location_default", "India"),
                "country": "India",
                "datePosted": field_value("date_posted"),
                "validThrough": field_value("deadline"),
                "description": row_description,
                "industry": source.get("industry", "Aerospace and Defence"),
                "url": link or source["url"],
                "job_id": field_value("job_id"),
                "employmentType": source.get("employment_type", "Not specified"),
            }
            result.append(raw)
    return result


def parse_role_headings(soup: BeautifulSoup, source: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse public career pages that render each vacancy as a role heading."""
    rows: list[dict[str, Any]] = []
    role_words = re.compile(
        r"\b(engineer|developer|strategist|scientist|technician|operator|designer|analyst|specialist|manager|intern|research|test|avionics|propulsion|electronics|mechanical|software|systems|procurement|quality|operations|technologist|lead|associate|architect|welding|composites|manufacturing)\b",
        re.I,
    )
    skip = {"careers", "job openings", "would you like to be part of the team", "open positions", "view open roles", "apply now"}
    for heading in soup.find_all(["h2", "h3", "h4"]):
        title = heading.get_text(" ", strip=True)
        if (not title or normalized_header(title) in skip or not role_words.search(title)
                or re.fullmatch(r"\s*\d+[.)]?\s*", title)
                or title.casefold().strip(" .!—–-") in {"build fast test faster", "build fast, test faster"}):
            continue
        context: list[str] = []
        for sibling in heading.next_elements:
            sibling_name = getattr(sibling, "name", None)
            if sibling_name in {"h2", "h3", "h4"}:
                # Role pages commonly use h4 subheadings (Role Objective,
                # Responsibilities, Qualifications) inside one vacancy card.
                # Stop only at the next role-like heading, not at those sections.
                next_heading = sibling.get_text(" ", strip=True)
                if role_words.search(next_heading) and normalized_header(next_heading) not in skip:
                    break
                if next_heading:
                    context.append(next_heading)
                continue
            if sibling_name in {"script", "style"}:
                continue
            # Only consume text nodes; reading parent .get_text() duplicates whole cards.
            if sibling_name is None:
                text_value = strip_markup(str(sibling))
                if text_value and (not context or context[-1] != text_value):
                    context.append(text_value)
            if len(" ".join(context)) > 3000:
                break
        details = " ".join(context)
        location_match = re.search(r"([A-Z][A-Za-z .'-]+,\s*India)", details)
        if not location_match:
            location_city = re.search(
                r"\bLocation\s*:?\s*([A-Z][A-Za-z .'-]+?)(?=\s+(?:Apply(?: now)?|Experience)\b|$)",
                details,
                re.I,
            )
            location_text = f"{location_city.group(1).strip()}, India" if location_city else source.get("location_default", "India")
        else:
            location_text = location_match.group(1)
        experience_match = re.search(r"\bExperience\s*:?\s*([0-9+./ -]+(?:years?|yrs?))", details, re.I)
        type_match = re.search(r"\b(full[ -]?time|part[ -]?time|internship|contract)\b", details, re.I)
        apply_anchor = heading.find_next("a", href=True)
        apply_url = urljoin(source["url"], apply_anchor["href"]) if apply_anchor else source["url"]
        description = details[:3000]
        if experience_match:
            description += f" Experience required: {experience_match.group(1).strip()}."
        rows.append({
            "title": title,
            "company": source.get("company"),
            "location": location_text,
            "country": "India",
            "description": description,
            "experienceRequirements": experience_match.group(1).strip() if experience_match else None,
            "employmentType": type_match.group(1) if type_match else None,
            "industry": source.get("industry", "Aerospace and Space"),
            "url": apply_url,
        })
    # A role heading may have nested heading children; keep only unique title/location pairs.
    unique: dict[tuple[str, str], dict[str, Any]] = {}
    for item in rows:
        unique[(item["title"].casefold(), item["location"].casefold())] = item
    return list(unique.values())


def parse_zoho_recruit_jobs(soup: BeautifulSoup) -> list[dict[str, Any]]:
    """Read the public postings embedded in a Zoho Recruit careers page, if present."""
    candidates = []
    hidden = soup.find(id="jobs") or soup.find("input", attrs={"name": re.compile(r"^jobs$", re.I)})
    if hidden and hidden.get("value"):
        candidates.append(hidden.get("value"))
    for script in soup.find_all("script"):
        content = script.string or script.get_text(" ", strip=True)
        if content and "Posting_Title" in content and "Date_Opened" in content:
            match = re.search(r"(?:var\s+jobs\s*=\s*|jobs\s*=\s*)('[^']*'|\".*?\")\s*;", content, re.S)
            if match:
                candidates.append(match.group(1)[1:-1])
    for candidate in candidates:
        try:
            decoded = html.unescape(str(candidate))
            data = json.loads(decoded)
            if isinstance(data, str):
                data = json.loads(data)
            if not isinstance(data, list):
                continue
            output = []
            for item in data:
                if not isinstance(item, dict):
                    continue
                output.append({
                    "title": item.get("Posting_Title"),
                    "company": item.get("Company_Name") or item.get("Account_Name"),
                    "location": ", ".join(str(item.get(k)) for k in ("City", "State", "Country") if item.get(k)),
                    "country": item.get("Country"),
                    "datePosted": item.get("Date_Opened"),
                    "description": item.get("Job_Description") or item.get("Job_Summary"),
                    "employmentType": item.get("Job_Type"),
                    "url": item.get("Career_Page_URL") or item.get("$url"),
                    "job_id": item.get("id") or item.get("Job_Opening_ID"),
                    "industry": "Aerospace and Defence",
                })
            if output:
                return output
        except (json.JSONDecodeError, TypeError):
            continue
    return []


def parse_kula_rss(payload: str, company: str, source_url: str) -> list[dict[str, Any]]:
    """Parse the public RSS feed exposed by Kula-hosted career pages."""
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(payload)
    except ET.ParseError as exc:
        raise RuntimeError("Kula RSS returned invalid XML") from exc
    rows: list[dict[str, Any]] = []
    # RSS 2.0 and Atom are both handled because feed providers can change format.
    for item in root.findall('.//item'):
        def find_text(*names: str) -> str:
            for name in names:
                element = item.find(name)
                if element is not None and element.text:
                    return element.text.strip()
            return ""
        rows.append({
            "title": find_text("title"), "company": company,
            "description": find_text("description"),
            "url": find_text("link", "guid") or source_url,
            "datePosted": find_text("pubDate", "published", "updated"),
            "location": "India", "country": "India", "industry": "Space and Aerospace",
        })
    if not rows:
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        for item in root.findall('.//atom:entry', ns):
            def atom_text(name: str) -> str:
                element = item.find(f"atom:{name}", ns)
                return (element.text or "").strip() if element is not None else ""
            link = item.find("atom:link", ns)
            rows.append({
                "title": atom_text("title"), "company": company,
                "description": atom_text("content") or atom_text("summary"),
                "url": (link.get("href") if link is not None else "") or source_url,
                "datePosted": atom_text("published") or atom_text("updated"),
                "location": "India", "country": "India", "industry": "Space and Aerospace",
            })
    return rows


def collect_keka_source(source: dict[str, Any], aliases: set[str], timeout: int) -> list[dict[str, Any]]:
    """Read the public Keka career embed feed; no private Hire API token is used."""
    page_url = source["url"]
    page_text = request_text(page_url, timeout=timeout)
    match = re.search(r"/ats/documents/([0-9a-fA-F-]{20,})/careerportal", page_text, re.I)
    if not match:
        match = re.search(r"(?:careerPortalId|career_portal_id|embedJobsId)[\"'\s:=]+([0-9a-fA-F-]{20,})", page_text, re.I)
    if not match:
        raise RuntimeError("Could not identify the public Keka career-feed identifier")
    tenant = urlsplit(page_url)
    feed_url = f"{tenant.scheme}://{tenant.netloc}/careers/api/embedjobs/default/active/{match.group(1)}"
    payload = request_json(feed_url, timeout=timeout)
    records = get_first_list(payload)
    jobs: list[dict[str, Any]] = []
    for record in records:
        locations = pick(record, "locations", "jobLocations", "location", "workLocation")
        location_text = "India"
        country = "India"
        if isinstance(locations, list) and locations:
            loc = locations[0]
            if isinstance(loc, dict):
                location_text = ", ".join(filter(None, [strip_markup(pick(loc, "city", "name", "locationName")), strip_markup(pick(loc, "state", "stateName")), strip_markup(pick(loc, "country", "countryName"))])) or "India"
                country = strip_markup(pick(loc, "country", "countryName")) or "India"
            else:
                location_text = strip_markup(loc)
        raw = {
            "title": pick(record, "title", "jobTitle", "name"),
            "company": source.get("company"),
            "location": location_text,
            "country": country,
            "datePosted": pick(record, "postedAt", "publishedOn", "createdOn", "createdAt"),
            "description": pick(record, "description", "jobDescription", "jobSummary"),
            "employmentType": pick(record, "jobType", "employmentType", "type"),
            "experienceRequirements": pick(record, "experience", "experienceRange"),
            "url": pick(record, "jobUrl", "url", "careerPortalUrl") or urljoin(page_url, f"jobdetails/{pick(record, 'id', 'jobId') or ''}"),
            "industry": source.get("industry", "Aerospace and Space"),
            "job_id": pick(record, "id", "jobId", "requisitionIdentifier"),
        }
        job = normalize_job(raw, source.get("source_label", "Keka careers"), source.get("source_type", "official company ATS"), aliases,
                            source.get("company"), country_default="India", india_only=True, source_page_url=page_url)
        if job:
            jobs.append(job)
    return jobs


def collect_india_web_sources(config: dict[str, Any], aliases: set[str], timeout: int) -> tuple[list[dict[str, Any]], int, list[str], set[str]]:
    jobs: list[dict[str, Any]] = []
    successes = 0
    errors: list[str] = []
    complete_companies: set[str] = set()
    for source in config.get("india_web_sources", []):
        if not source.get("enabled", True):
            continue
        try:
            source_url = source["url"]
            parser = str(source.get("parser", "jsonld")).lower()
            if parser == "kula_rss":
                feed_url = source.get("feed_url") or source_url.rstrip("/") + "/feed"
                raw_rows = parse_kula_rss(request_text(feed_url, timeout=timeout), source.get("company", ""), feed_url)
                # Treat the feed as complete only after it yields at least one valid role.
                # An empty/malformed response must not erase the previously checked snapshot.
            else:
                soup = BeautifulSoup(request_text(source_url, timeout=timeout), "html.parser")
                raw_rows: list[dict[str, Any]] = []
                if parser in {"jsonld", "auto", "pixxel", "aereo"}:
                    raw_rows.extend(extract_jsonld_jobs(soup))
                if parser in {"table", "auto"}:
                    raw_rows.extend(parse_html_table_rows(soup, source))
                if parser in {"role_headings", "pixxel", "kula", "aereo", "zoho_recruit"}:
                    raw_rows.extend(parse_role_headings(soup, source))
                if parser == "zoho_recruit":
                    zoho_rows = parse_zoho_recruit_jobs(soup)
                    if zoho_rows:
                        raw_rows = zoho_rows + raw_rows
                if parser == "pixxel":
                    # Pixxel loads the job index in an iframe; inspect public iframe URLs without executing JS.
                    for frame in soup.find_all("iframe", src=True):
                        frame_url = urljoin(source_url, frame.get("src", ""))
                        if not frame_url.startswith(("https://", "http://")):
                            continue
                        try:
                            frame_soup = BeautifulSoup(request_text(frame_url, timeout=timeout), "html.parser")
                            raw_rows.extend(extract_jsonld_jobs(frame_soup))
                            raw_rows.extend(parse_role_headings(frame_soup, {**source, "url": frame_url}))
                        except Exception as frame_exc:
                            LOG.info("Pixxel iframe source not readable (%s)", type(frame_exc).__name__)
                # Remove numeric/empty titles before normalization.
            normalized_rows = []
            seen = set()
            for raw in raw_rows:
                title = strip_markup(pick(raw, "title", "jobTitle", "name"))
                key = (title.casefold(), strip_markup(pick(raw, "location", "jobLocation")).casefold())
                if not title or key in seen:
                    continue
                seen.add(key)
                row = normalize_job(
                    raw,
                    source.get("source_label", source.get("company", "Employer")),
                    source.get("source_type", "official company careers page"),
                    aliases,
                    source.get("company"),
                    country_default=source.get("country_default", "India"),
                    india_only=True,
                    source_page_url=source_url,
                )
                if row:
                    normalized_rows.append(row)
            successes += 1
            LOG.info("India source %s (%s) returned %s relevant India roles", source.get("company"), parser, len(normalized_rows))
            jobs.extend(normalized_rows)
            if normalized_rows and (source.get("complete_feed") or parser == "kula_rss"):
                complete_companies.add(source.get("company", ""))
            time.sleep(float(config.get("collection", {}).get("source_delay_seconds", 0.6)))
        except Exception as exc:
            errors.append(f"India source error ({source.get('company', 'employer')}): {exc}")
            LOG.warning(errors[-1])
    return jobs, successes, errors, complete_companies


def collect_greenhouse(source: dict[str, Any], aliases: set[str], timeout: int) -> list[dict[str, Any]]:
    token = strip_markup(source.get("board_token"))
    if not token:
        return []
    url = f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs"
    payload = request_json(url, params={"content": "true"}, timeout=timeout)
    records = get_first_list(payload)
    return list(filter(None, (normalize_job(raw, "Greenhouse", "company ATS · Greenhouse", aliases, source.get("company"), country_default=source.get("country_default", "India"), india_only=True, source_page_url=source.get("url")) for raw in records)))


def collect_lever(source: dict[str, Any], aliases: set[str], timeout: int) -> list[dict[str, Any]]:
    site = strip_markup(source.get("site"))
    if not site:
        return []
    region = str(source.get("region", "global")).lower()
    host = "https://api.eu.lever.co" if region == "eu" else "https://api.lever.co"
    payload = request_json(f"{host}/v0/postings/{site}", params={"mode": "json"}, timeout=timeout)
    return list(filter(None, (normalize_job(raw, "Lever", "company ATS · Lever", aliases, source.get("company"), country_default=source.get("country_default", "India"), india_only=True, source_page_url=source.get("url")) for raw in get_first_list(payload))))


def collect_ashby(source: dict[str, Any], aliases: set[str], timeout: int) -> list[dict[str, Any]]:
    board = strip_markup(source.get("board"))
    if not board:
        return []
    payload = request_json(f"https://api.ashbyhq.com/posting-api/job-board/{board}", params={"includeCompensation": "false"}, timeout=timeout)
    records = get_first_list(payload)
    records = [record for record in records if record.get("isListed", True)]
    return list(filter(None, (normalize_job(raw, "Ashby", "company ATS · Ashby", aliases, source.get("company"), country_default=source.get("country_default", "India"), india_only=True, source_page_url=source.get("url")) for raw in records)))



def collect_adzuna(config: dict[str, Any], companies_config: dict[str, Any], aliases: set[str], timeout: int) -> tuple[list[dict[str, Any]], int, list[str]]:
    """Optional India job API: broad role terms plus a rotating company watchlist."""
    app_id = os.getenv("ADZUNA_APP_ID", "").strip()
    app_key = os.getenv("ADZUNA_APP_KEY", "").strip()
    settings = config.get("adzuna", {})
    if not settings.get("enabled", False) or not app_id or not app_key:
        return [], 0, []
    jobs: list[dict[str, Any]] = []
    successes = 0
    errors: list[str] = []
    # India-only edition. Search technical role terms on every run.
    queries: list[tuple[str, dict[str, Any] | None]] = [
        (str(query), None) for query in settings.get("queries", [])
    ]
    companies = [item for item in companies_config.get("companies", []) if item.get("include_in_company_search", True)]
    batch_size = max(1, int(settings.get("company_search_batch_size", 6)))
    if companies:
        day_number = utc_now().date().toordinal()
        start_index = (day_number * batch_size) % len(companies)
        batch = [companies[(start_index + offset) % len(companies)] for offset in range(min(batch_size, len(companies)))]
        for company in batch:
            company_name = strip_markup(company.get("name"))
            if company_name:
                queries.append((company_name, company))
    per_page = int(settings.get("results_per_page", 30))
    for query, target_company in queries:
        url = "https://api.adzuna.com/v1/api/jobs/in/search/1"
        params = {
            "app_id": app_id,
            "app_key": app_key,
            "results_per_page": per_page,
            "what": query,
            "sort_by": "date",
            "content-type": "application/json",
        }
        try:
            payload = request_json(url, params=params, timeout=timeout)
            records = get_first_list(payload)
            successes += 1
            target_names = []
            if target_company:
                target_names = [target_company.get("name", ""), *target_company.get("aliases", [])]
                target_keys = {company_key(value) for value in target_names if company_key(value)}
            else:
                target_keys = set()
            normalised: list[dict[str, Any]] = []
            for raw in records:
                raw_company = object_name(pick(raw, "company", "companyName", "employer"))
                if target_keys and company_key(raw_company) not in target_keys:
                    continue
                job = normalize_job(
                    raw, "Adzuna India", "third-party job API · Adzuna", aliases,
                    country_default="India", india_only=True,
                )
                if job:
                    normalised.append(job)
            jobs.extend(normalised)
            label = f"company {target_company.get('name')}" if target_company else f"role '{query}'"
            LOG.info("Adzuna India %s returned %s matching aerospace records", label, len(normalised))
            time.sleep(0.35)
        except Exception as exc:
            label = target_company.get("name") if target_company else query
            errors.append(f"Adzuna error ({label}): {exc}")
            LOG.warning(errors[-1])
    return jobs, successes, errors


def collect_india_board_feed(config: dict[str, Any], aliases: set[str], timeout: int) -> tuple[list[dict[str, Any]], int, list[str]]:
    """Optional Apify actor feed spanning selected Indian job boards.

    This connector is disabled by default because it is pay-per-result and
    community-maintained. The configured per-board spend cap is sent to the actor.
    """
    settings = config.get("india_board_feed", {})
    token = os.getenv("APIFY_API_TOKEN", "").strip()
    if not settings.get("enabled", False) or not token:
        return [], 0, []

    actor_id = str(settings.get("actor_id", "data_daemon~india-jobs-feed"))
    actor_input = {
        "keywords": settings.get("keywords", []),
        "boards": settings.get("boards", ["naukri", "foundit", "hirist"]),
        "locations": [],
        "postedWithinDays": int(settings.get("posted_within_days", 14)),
        "maxJobsPerBoard": int(settings.get("max_jobs_per_board", 30)),
        "includeDescription": bool(settings.get("include_description", True)),
        "dedupeAcrossBoards": bool(settings.get("dedupe_across_boards", True)),
        "onlyNewSinceLastRun": False,
        "maxCostPerBoardUsd": float(settings.get("max_cost_per_board_usd", 0.10)),
        "maxConcurrentBoards": int(settings.get("max_concurrent_boards", 3)),
    }
    actor_url = f"https://api.apify.com/v2/acts/{actor_id}/runs"
    try:
        response = SESSION.post(
            actor_url,
            params={"token": token, "waitForFinish": 300},
            json=actor_input,
            timeout=max(timeout, 330),
        )
        response.raise_for_status()
        payload = response.json()
        run = payload.get("data", payload)
        run_id = run.get("id")
        status = run.get("status")
        deadline = time.monotonic() + 600
        while run_id and status not in {"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"} and time.monotonic() < deadline:
            time.sleep(5)
            status_response = SESSION.get(
                f"https://api.apify.com/v2/actor-runs/{run_id}",
                params={"token": token},
                timeout=max(timeout, 30),
            )
            status_response.raise_for_status()
            status_payload = status_response.json()
            run = status_payload.get("data", status_payload)
            status = run.get("status")
        if status != "SUCCEEDED":
            raise RuntimeError(f"Apify actor did not succeed (status={status or 'unknown'})")
        dataset_id = run.get("defaultDatasetId")
        if not dataset_id:
            raise RuntimeError("Apify actor succeeded without a dataset ID")
        data_response = SESSION.get(
            f"https://api.apify.com/v2/datasets/{dataset_id}/items",
            params={"token": token, "clean": "true", "format": "json"},
            timeout=max(timeout, 60),
        )
        data_response.raise_for_status()
        records = get_first_list(data_response.json())
        jobs = []
        for raw in records:
            board = strip_markup(raw.get("boardName") or raw.get("board") or "India job board")
            raw_job = {
                "title": raw.get("title"),
                "company": raw.get("company"),
                "location": raw.get("locations") or raw.get("location") or "India",
                "country": "India",
                "datePosted": raw.get("postedAt"),
                "description": raw.get("description") or "",
                "employmentType": raw.get("employmentType"),
                "workArrangement": raw.get("workMode"),
                "url": raw.get("applyUrl") or raw.get("url"),
                "industry": raw.get("industry") or "",
                "job_id": raw.get("id") or raw.get("boardJobId"),
            }
            job = normalize_job(
                raw_job,
                f"India Job Feed · {board}",
                f"third-party job-board feed · {board}",
                aliases,
                raw_job.get("company"),
                country_default="India",
                india_only=True,
                source_page_url=raw_job.get("url"),
            )
            if job:
                job["external_board"] = board
                job["aggregator_source"] = "Apify India Jobs Feed"
                jobs.append(job)
        LOG.info("India multi-board feed returned %s relevant roles across %s boards", len(jobs), len(actor_input["boards"]))
        return jobs, 1, []
    except Exception as exc:
        error = f"India multi-board feed error: {type(exc).__name__}: {exc}"
        LOG.warning(error)
        return [], 0, [error]

def collect_workable(source: dict[str, Any], aliases: set[str], timeout: int) -> list[dict[str, Any]]:
    """Collect published jobs from Workable's public account careers endpoint."""
    account = strip_markup(source.get("account"))
    if not account:
        raise RuntimeError("Workable source has no account slug")
    endpoint = source.get("api_url") or f"https://www.workable.com/api/accounts/{account}?details=true"
    payload = request_json(endpoint, timeout=timeout)
    records = get_first_list(payload)
    jobs: list[dict[str, Any]] = []
    for record in records:
        # Workable's public account endpoint exposes only published jobs.
        state = str(pick(record, "state", "status") or "published").casefold()
        if state not in {"published", "open", "active"}:
            continue
        location_value = pick(record, "location", "locations")
        country = "India"
        location = "India"
        if isinstance(location_value, list) and location_value:
            place = location_value[0]
            if isinstance(place, dict):
                city = strip_markup(pick(place, "city", "name"))
                region = strip_markup(pick(place, "region", "state"))
                country = strip_markup(pick(place, "country", "country_name")) or "India"
                location = ", ".join(part for part in [city, region, country] if part)
            else:
                location = strip_markup(place)
        elif isinstance(location_value, dict):
            country = strip_markup(pick(location_value, "country", "country_name")) or "India"
            location = ", ".join(part for part in [strip_markup(pick(location_value, "city", "name")), strip_markup(pick(location_value, "region", "state")), country] if part)
        description_parts = [pick(record, key) for key in ("description", "requirements", "benefits", "additional")]
        description = " ".join(strip_markup(part) for part in description_parts if part)
        raw = {
            "title": pick(record, "title", "name"), "company": source.get("company"),
            "location": location, "country": country,
            "datePosted": pick(record, "published_on", "published_at", "created_at", "createdAt"),
            "description": description,
            "employmentType": pick(record, "employment_type", "type", "employmentType"),
            "workArrangement": "Remote" if record.get("telecommuting") else None,
            "url": pick(record, "url", "application_url", "shortlink", "job_url") or source.get("url"),
            "industry": source.get("industry", "Aerospace and Space"),
            "job_id": pick(record, "shortcode", "id", "code"),
        }
        job = normalize_job(raw, source.get("source_label", "Workable ATS"), "official company ATS · Workable", aliases,
                            source.get("company"), country_default="India", india_only=True, source_page_url=source.get("url"))
        if job:
            jobs.append(job)
    return jobs


def collect_direct_sources(config: dict[str, Any], aliases: set[str], timeout: int) -> tuple[list[dict[str, Any]], int, list[str], set[str]]:
    result: list[dict[str, Any]] = []
    successes = 0
    errors: list[str] = []
    complete_companies: set[str] = set()
    handlers = {"greenhouse": collect_greenhouse, "lever": collect_lever, "ashby": collect_ashby, "workable": collect_workable, "keka": collect_keka_source}
    for source in config.get("direct_sources", []):
        if not source.get("enabled", True):
            continue
        ats = str(source.get("ats", "")).lower()
        handler = handlers.get(ats)
        if not handler:
            errors.append(f"Unknown direct source type: {ats}")
            continue
        try:
            rows = handler(source, aliases, timeout)
            successes += 1
            # Empty responses may mean an ATS schema/rate-limit issue. Only a non-empty
            # successful feed is allowed to replace that employer's previous snapshot.
            if rows and source.get("complete_feed", ats in {"workable", "keka"}):
                complete_companies.add(source.get("company", ""))
            LOG.info("%s source for %s returned %s relevant roles", ats, source.get("company", "company"), len(rows))
            result.extend(rows)
        except Exception as exc:
            errors.append(f"{ats} source error ({source.get('company', 'company')}): {exc}")
            LOG.warning(errors[-1])
    return result, successes, errors, complete_companies



def deduplicate(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge same-company/title records and retain the strongest source plus JD context."""
    def priority(job: dict[str, Any]) -> int:
        kind = str(job.get("source_type", "")).lower()
        if "official" in kind or "company ats" in kind:
            return 0
        if "adzuna" in kind or "job-board feed" in kind:
            return 2
        return 3

    merged: dict[str, dict[str, Any]] = {}
    title_index: dict[tuple[str, str], str] = {}
    for job in jobs:
        title = strip_markup(job.get("title"))
        if not title or re.fullmatch(r"\s*\d+[.)]?\s*", title):
            continue
        company_title = (re.sub(r"\W+", " ", job.get("company", "").casefold()).strip(),
                         re.sub(r"\W+", " ", title.casefold()).strip())
        id_key = job.get("id") or canonical_id(job.get("url", ""), job.get("company", ""), title, job.get("location", ""))
        target_key = title_index.get(company_title, id_key)
        existing = merged.get(target_key)
        if existing is None:
            merged[target_key] = dict(job)
            title_index[company_title] = target_key
            continue

        incoming_wins = priority(job) < priority(existing)
        winner, other = (job, existing) if incoming_wins else (existing, job)
        combined = {**other, **winner}
        if not winner.get("bootstrap_seed"):
            combined.pop("bootstrap_seed", None)
        # Keep rich/curated JD text when a live feed only provides the card metadata.
        for field in ("jd_summary", "jd_bullets", "description_excerpt", "skills", "categories", "source_note", "experience_note"):
            if not combined.get(field) and other.get(field):
                combined[field] = other[field]
        if not combined.get("jd_url") and other.get("jd_url"):
            combined["jd_url"] = other["jd_url"]
        merged[target_key] = combined
        title_index[company_title] = target_key
    return list(merged.values())


def build_snapshot(jobs: list[dict[str, Any]], history: list[dict[str, Any]], now: datetime) -> dict[str, Any]:
    category_counts = Counter(job.get("category") or (job.get("categories") or ["Systems Engineering"])[0] for job in jobs)
    categories = [{"name": name, "count": count} for name, count in category_counts.most_common()]
    skill_counts = Counter(skill for job in jobs for skill in job.get("skills", []))
    regions = Counter(job.get("region", "Other / not specified") for job in jobs)
    companies = Counter(job.get("company", "Unknown") for job in jobs)
    day_key = now.date().isoformat()
    previous = None
    target_date = (now.date() - timedelta(days=7)).isoformat()
    for item in reversed(history):
        if item.get("date", "") <= target_date:
            previous = item
            break
    note = "This is the first baseline. Daily snapshots will make week-on-week signals more useful." 
    if previous:
        old_categories = previous.get("categories", {})
        changes = []
        for name, count in category_counts.items():
            old_count = int(old_categories.get(name, 0))
            delta = count - old_count
            if old_count > 0 and abs(delta) >= 2:
                changes.append((abs(delta), name, delta, old_count))
        if changes:
            _, name, delta, old_count = sorted(changes, reverse=True)[0]
            direction = "up" if delta > 0 else "down"
            pct = round(abs(delta) / max(old_count, 1) * 100)
            note = f"Within this index, {name} listings are {direction} {abs(delta)} ({pct}%) compared with the closest available snapshot from at least seven days ago."
        else:
            note = "The discipline mix is broadly stable against the closest available snapshot from at least seven days ago."
    return {
        "date": day_key,
        "active_roles": len(jobs),
        "categories": dict(category_counts),
        "regions": dict(regions),
        "companies": dict(companies),
        "top_skills": dict(skill_counts.most_common(12)),
    }, {
        "categories": categories,
        "top_skills": [{"name": name, "count": count} for name, count in skill_counts.most_common(8)],
        "top_regions": [{"name": name, "count": count} for name, count in regions.most_common(6)],
        "top_companies": [{"name": name, "count": count} for name, count in companies.most_common(8)],
        "trend": {"note": note},
    }


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    DATA.mkdir(parents=True, exist_ok=True)
    config = read_json(CONFIG / "sources.json", {})
    companies_config = read_json(CONFIG / "companies.json", {"companies": []})
    aliases = discover_company_aliases(companies_config)
    now = utc_now()
    collection = config.get("collection", {})
    timeout = int(collection.get("request_timeout_seconds", 25))
    max_age_days = int(collection.get("max_age_days", 120))

    collected: list[dict[str, Any]] = []
    errors: list[str] = []
    india_jobs, india_successes, india_errors, india_complete = collect_india_web_sources(config, aliases, timeout)
    adzuna_jobs, adzuna_successes, adzuna_errors = collect_adzuna(config, companies_config, aliases, timeout)
    board_jobs, board_successes, board_errors = collect_india_board_feed(config, aliases, timeout)
    direct_jobs, direct_successes, direct_errors, direct_complete = collect_direct_sources(config, aliases, timeout)
    collected.extend(india_jobs)
    collected.extend(adzuna_jobs)
    collected.extend(board_jobs)
    collected.extend(direct_jobs)
    # Map aliases and legal-suffix variants to a single curated employer name.
    allowed_companies = {strip_markup(item.get("name")) for item in companies_config.get("companies", [])}
    for item in collected:
        item["company"] = canonical_company_name(item.get("company"), companies_config)
    collected = [item for item in collected if item.get("company") in allowed_companies]
    complete_companies = {canonical_company_name(name, companies_config) for name in (india_complete | direct_complete) if name}
    errors.extend(india_errors + adzuna_errors + board_errors + direct_errors)
    successful_sources = india_successes + adzuna_successes + board_successes + direct_successes

    archive = read_json(DATA / "archive.json", {"jobs": {}})
    archive_jobs: dict[str, dict[str, Any]] = archive.get("jobs", {}) if isinstance(archive, dict) else {}
    previous_data = read_json(DATA / "jobs.json", {"jobs": []})
    previous_jobs = previous_data.get("jobs", []) if isinstance(previous_data, dict) else []
    bootstrap_data = read_json(DATA / "bootstrap_jobs.json", {"jobs": []})
    bootstrap_jobs = bootstrap_data.get("jobs", []) if isinstance(bootstrap_data, dict) else []
    bootstrap_days = int(collection.get("bootstrap_max_age_days", 14))
    bootstrap_cutoff = now - timedelta(days=bootstrap_days)
    valid_bootstrap = []
    for record in bootstrap_jobs:
        checked_at = record.get("snapshot_checked_at") or record.get("first_seen_at")
        try:
            checked_dt = datetime.fromisoformat(checked_at.replace("Z", "+00:00")) if checked_at else None
        except (ValueError, AttributeError):
            checked_dt = None
        company_name = canonical_company_name(record.get("company"), companies_config)
        if company_name in allowed_companies and checked_dt and checked_dt >= bootstrap_cutoff:
            valid_bootstrap.append(dict(record))

    used_fallback = successful_sources == 0 or (len(collected) == 0 and not previous_jobs and not valid_bootstrap)
    if used_fallback:
        reason = "all sources failed or returned no usable roles"
        LOG.warning("%s. Keeping the last verified index.", reason.capitalize())
        live_candidates = [dict(record) for record in previous_jobs] or valid_bootstrap
    else:
        # A complete public ATS feed is authoritative for that employer and replaces its old entries.
        # Unconfirmed bootstrap listings are kept for a short integration window, then removed unless
        # a live source has independently rediscovered the same company/title.
        collected_keys = {
            (re.sub(r"\W+", " ", str(record.get("company", "")).casefold()).strip(),
             re.sub(r"\W+", " ", str(record.get("title", "")).casefold()).strip())
            for record in collected
        }
        def retain_unconfirmed(record: dict[str, Any]) -> bool:
            if not record.get("bootstrap_seed"):
                return True
            key = (re.sub(r"\W+", " ", str(record.get("company", "")).casefold()).strip(),
                   re.sub(r"\W+", " ", str(record.get("title", "")).casefold()).strip())
            if key in collected_keys:
                return False  # live copy will carry the role forward
            checked_at = record.get("snapshot_checked_at") or record.get("first_seen_at")
            try:
                checked_dt = datetime.fromisoformat(checked_at.replace("Z", "+00:00")) if checked_at else None
            except (ValueError, AttributeError):
                checked_dt = None
            return bool(checked_dt and checked_dt >= bootstrap_cutoff)

        retained_previous = [
            dict(record) for record in previous_jobs
            if record.get("company") not in complete_companies and retain_unconfirmed(record)
        ]
        retained_bootstrap = [
            record for record in valid_bootstrap
            if record.get("company") not in complete_companies and retain_unconfirmed(record)
        ]
        live_candidates = collected + retained_previous + retained_bootstrap
    live_jobs = deduplicate(live_candidates)
    data_refreshed = successful_sources > 0 and not used_fallback

    cutoff = now - timedelta(days=max_age_days)
    previous_first_seen = {job.get("id"): job.get("first_seen_at") for job in previous_jobs if job.get("id")}

    for job in live_jobs:
        old_record = archive_jobs.get(job["id"], {})
        first_seen = old_record.get("first_seen_at") or previous_first_seen.get(job["id"]) or iso_now()
        job["first_seen_at"] = first_seen
        job["last_seen_at"] = old_record.get("last_seen_at") or job.get("last_seen_at") or iso_now() if used_fallback else iso_now()
        job["is_new"] = False
        try:
            parsed_posted = datetime.fromisoformat(job["date_posted"].replace("Z", "+00:00")) if job.get("date_posted") else None
            if parsed_posted and parsed_posted < cutoff:
                # Old still-open roles remain indexed, but are visually dated by their actual posting date.
                job["older_listing"] = True
        except (ValueError, TypeError):
            pass
        first_dt = datetime.fromisoformat(first_seen.replace("Z", "+00:00"))
        job["is_new"] = timedelta(0) <= (now - first_dt) <= timedelta(hours=24)
        cats = job.get("categories", ["Systems Engineering"])
        skill_text = ", ".join(job.get("skills", [])[:4])
        job["analysis"] = (
            f"Classified under {' and '.join(cats[:2])}." +
            (f" Listing mentions {skill_text}." if skill_text else "")
        )
        archive_jobs[job["id"]] = {**old_record, **job}

    # Keep current results ordered by the employer's publication date, then first detection date.
    live_jobs.sort(key=lambda job: job.get("date_posted") or job.get("first_seen_at") or "", reverse=True)
    live_jobs = [job for job in live_jobs if canonical_company_name(job.get("company"), companies_config) in allowed_companies][:1500]

    history = read_json(DATA / "history.json", [])
    if not isinstance(history, list):
        history = []
    snapshot, analytics = build_snapshot(live_jobs, history, now)
    if data_refreshed:
        if history and history[-1].get("date") == snapshot["date"]:
            history[-1] = snapshot
        else:
            history.append(snapshot)
        history_days = int(collection.get("history_days", 180))
        history = history[-history_days:]

    companies_count = len(companies_config.get("companies", []))
    # Include companies found in the data, even when they are not yet on the curated watchlist.
    detected_companies = len({job.get("company", "").casefold() for job in live_jobs if job.get("company")})
    first_seen_recent = sum(1 for job in live_jobs if job.get("first_seen_at") and timedelta(0) <= now - datetime.fromisoformat(job["first_seen_at"].replace("Z", "+00:00")) <= timedelta(hours=24))
    summary = {
        "updated_at": iso_now() if data_refreshed else read_json(DATA / "summary.json", {}).get("updated_at"),
        "metrics": {
            "active_roles": len(live_jobs),
            "new_today": first_seen_recent,
            "companies": max(companies_count, detected_companies),
            "tracked_companies": companies_count,
            "successful_source_calls": successful_sources,
            "source_errors": len(errors),
        },
        **analytics,
        "coverage": "India · selected aerospace startups",
        "snapshot_checked_at": iso_now() if data_refreshed else read_json(DATA / "summary.json", {}).get("snapshot_checked_at"),
        "sources": {
            "official_india_sources": [item.get("source_label", item.get("company")) for item in config.get("india_web_sources", []) if item.get("enabled", True)],
            "adzuna_enabled": bool(os.getenv("ADZUNA_APP_ID") and os.getenv("ADZUNA_APP_KEY")),
            "india_board_feed_enabled": bool(config.get("india_board_feed", {}).get("enabled", False) and os.getenv("APIFY_API_TOKEN")),
            "india_board_feed_boards": config.get("india_board_feed", {}).get("boards", []),
            "direct_ats": [item.get("ats", "").lower() for item in config.get("direct_sources", []) if item.get("enabled", True)],
            "last_run_ok": data_refreshed,
            "complete_feed_companies": sorted(complete_companies),
            "notes": errors[:8],
        },
        "methodology": "Automated keyword classification of Indian employer and public recruitment listings, plus optional third-party India job-board data. Signals describe the collected index, not the entire labour market.",
    }

    write_json(DATA / "jobs.json", {
        "generated_at": iso_now() if data_refreshed else previous_data.get("generated_at"),
        "snapshot_note": "Ten-company India aerospace startup index. Publication date is distinct from first-seen and source-check dates.",
        "jobs": live_jobs,
    })
    write_json(DATA / "archive.json", {"updated_at": iso_now() if data_refreshed else archive.get("updated_at"), "jobs": archive_jobs})
    write_json(DATA / "history.json", history)
    write_json(DATA / "summary.json", summary)
    LOG.info("Published %s active listings from %s successful source calls (%s errors).", len(live_jobs), successful_sources, len(errors))
    if successful_sources == 0:
        LOG.warning("No source could be reached. The last successful index, if any, has been retained.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
