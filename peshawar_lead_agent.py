#!/usr/bin/env python3
from dotenv import load_dotenv

load_dotenv()

import argparse
import csv
import os
import re
import sys
from typing import Dict, Iterable, List, Optional, Set
from urllib.parse import urljoin, urlparse

import gspread
from google import genai
from serpapi import GoogleSearch


DEFAULT_TARGET_CITY = "Peshawar, Khyber Pakhtunkhwa, Pakistan"
# SerpApi google_maps uses ll (@lat,lng,zoom) for location targeting.
PESHAWAR_LL = "@34.0151,71.5249,14z"


def get_target_city() -> str:
    return os.getenv("TARGET_CITY", DEFAULT_TARGET_CITY).strip() or DEFAULT_TARGET_CITY
CSV_FIELDS = [
    "place_id",
    "name",
    "phone",
    "email",
    "address",
    "website",
    "rating",
    "reviews",
    "type",
    "category",
    "latitude",
    "longitude",
    "google_maps_url",
    "query",
]

EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
# Skip common false-positive emails/assets.
BAD_EMAIL_PATTERNS = (
    "example.com",
    "domain.com",
    "email.com",
    "wixpress.com",
    "sentry.io",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
)


def load_env() -> None:
    load_dotenv()


def require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise SystemExit(f"Missing {name}. Set it in .env (see .env.example).")
    return value


def build_gemini_query(client: genai.Client, user_query: str) -> str:
    """Use Gemini 2.5 Flash to turn a user request into a concise Google Maps search query."""
    prompt = (
        "You generate Google Maps search queries for lead generation.\n"
        "Return ONLY a short search query (no quotes, no explanation).\n"
        "The search will be locked to Peshawar, Pakistan, so do not include city/country.\n"
        f"User request: {user_query}"
    )
    try:
        resp = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
        )
        text = (resp.text or "").strip()
        # Keep it sane: single line, reasonable length.
        text = " ".join(text.splitlines()).strip()
        if text:
            return text[:120]
    except Exception:
        # Fall back to the raw query if Gemini fails.
        pass
    return user_query.strip()


def fetch_maps_results(api_key: str, query: str, limit: int) -> List[Dict]:
    """Fetch local results from SerpApi Google Maps engine, locked to Peshawar."""
    results: List[Dict] = []
    start = 0
    # SerpApi google_maps commonly returns up to 20 results per page.
    page_size = 20
    while len(results) < limit:
        params = {
            "engine": "google_maps",
            "q": query,
            "ll": PESHAWAR_LL,
            "gl": "pk",
            "hl": "en",
            "api_key": api_key,
            "start": start,
        }
        search = GoogleSearch(params)
        data = search.get_dict()
        if "error" in data:
            raise SystemExit(f"SerpApi error: {data['error']}")
        local_results = data.get("local_results") or []
        if not local_results:
            break
        results.extend(local_results)
        # Stop if there is no next page signal; SerpApi may include pagination/serpapi_pagination.
        pagination = data.get("serpapi_pagination") or {}
        if not pagination.get("next"):
            break
        start += page_size
        # Safety: avoid runaway loops.
        if start > 200:
            break
    return results[:limit]


def is_peshawar_address(address: Optional[str]) -> bool:
    if not address:
        return False
    return "peshawar" in address.lower()


def normalize_phone(phone: Optional[str]) -> str:
    if not phone:
        return ""
    digits = re.sub(r"\D", "", str(phone))
    # Keep last 10-12 digits for comparison; fall back to collapsed text.
    if len(digits) >= 10:
        return digits[-12:]
    return " ".join(str(phone).split()).lower()


def normalize_website(url: Optional[str]) -> str:
    if not url:
        return ""
    url = str(url).strip()
    if not url:
        return ""
    if not urlparse(url).scheme:
        url = "https://" + url
    return url


def normalize_email(email: Optional[str]) -> str:
    if not email:
        return ""
    return str(email).strip().lower()


def normalize_name_address(name: Optional[str], address: Optional[str]) -> str:
    name_n = re.sub(r"[^a-z0-9]+", " ", str(name or "").lower()).strip()
    addr_n = re.sub(r"[^a-z0-9]+", " ", str(address or "").lower()).strip()
    name_n = " ".join(name_n.split())
    addr_n = " ".join(addr_n.split())
    return f"{name_n} | {addr_n}".strip(" |")


def lead_has_required_fields(lead: Dict) -> bool:
    """Both phone AND email are required."""
    return bool(normalize_phone(lead.get("phone"))) and bool(normalize_email(lead.get("email")))


def lead_identity_keys(lead: Dict) -> Dict[str, str]:
    return {
        "place_id": str(lead.get("place_id") or "").strip(),
        "phone": normalize_phone(lead.get("phone")),
        "email": normalize_email(lead.get("email")),
        "name_address": normalize_name_address(lead.get("name"), lead.get("address")),
    }


def is_duplicate_lead(lead: Dict, seen: Dict[str, Set[str]]) -> bool:
    keys = lead_identity_keys(lead)
    return any(keys[k] and keys[k] in seen.get(k, set()) for k in ("place_id", "phone", "email", "name_address"))


def remember_lead(lead: Dict, seen: Dict[str, Set[str]]) -> None:
    keys = lead_identity_keys(lead)
    for k, v in keys.items():
        if v:
            seen.setdefault(k, set()).add(v)


def fetch_page(url: str, timeout: int = 10) -> str:
    """Fetch a page as text. Returns empty string on any failure."""
    try:
        import urllib.request

        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; PeshawarLeadFinder/1.0; +https://localhost)"
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            content_type = (resp.headers.get("Content-Type") or "").lower()
            if "text/html" not in content_type and "text/plain" not in content_type and "application/xhtml" not in content_type:
                # Still try to read small responses that may be HTML without proper header.
                pass
            raw = resp.read(300000)  # cap read size
            charset = resp.headers.get_content_charset() or "utf-8"
            try:
                return raw.decode(charset, errors="ignore")
            except Exception:
                return raw.decode("utf-8", errors="ignore")
    except Exception:
        return ""


def extract_emails_from_html(html: str) -> List[str]:
    if not html:
        return []
    # Also catch mailto: links.
    candidates = EMAIL_RE.findall(html)
    seen: Set[str] = set()
    out: List[str] = []
    for email in candidates:
        clean = email.strip().strip(".").lower()
        if not clean or clean in seen:
            continue
        if any(bad in clean for bad in BAD_EMAIL_PATTERNS):
            continue
        # Basic sanity: local part and domain
        if "@" not in clean or clean.startswith("@"):
            continue
        seen.add(clean)
        out.append(clean)
    return out


def find_contact_links(base_url: str, html: str) -> List[str]:
    """Find likely contact page URLs from homepage HTML."""
    if not html:
        return []
    hrefs = re.findall(r"""href\s*=\s*["']([^"']+)["']""", html, re.IGNORECASE)
    links: List[str] = []
    seen: Set[str] = set()
    base_host = urlparse(base_url).netloc.lower()
    for href in hrefs:
        href_clean = href.strip()
        if not href_clean or href_clean.startswith(("mailto:", "tel:", "javascript:")):
            continue
        abs_url = urljoin(base_url, href_clean)
        parsed = urlparse(abs_url)
        if parsed.scheme not in ("http", "https"):
            continue
        if parsed.netloc.lower() != base_host:
            continue
        path = (parsed.path or "").lower()
        text_hint = href_clean.lower()
        is_contact = (
            "contact" in path
            or "contact" in text_hint
            or path.rstrip("/") in ("/contact-us", "/contact", "/get-in-touch", "/about/contact")
        )
        if not is_contact:
            continue
        # Normalize (drop fragments)
        norm = parsed._replace(fragment="").geturl()
        if norm in seen or norm == base_url:
            continue
        seen.add(norm)
        links.append(norm)
    return links[:3]


def find_public_email(website: str) -> str:
    """Check homepage and contact page(s) for a public email address."""
    website = normalize_website(website)
    if not website:
        return ""

    homepage_html = fetch_page(website)
    emails = extract_emails_from_html(homepage_html)
    if emails:
        return emails[0]

    # Try discovered contact links first.
    contact_urls = find_contact_links(website, homepage_html)

    # Also try common contact paths as fallbacks.
    parsed = urlparse(website)
    base = f"{parsed.scheme}://{parsed.netloc}"
    for path in ("/contact", "/contact-us", "/contact.html", "/get-in-touch"):
        candidate = base + path
        if candidate not in contact_urls:
            contact_urls.append(candidate)

    checked: Set[str] = {website}
    for url in contact_urls:
        if url in checked:
            continue
        checked.add(url)
        html = fetch_page(url)
        emails = extract_emails_from_html(html)
        if emails:
            return emails[0]
        if len(checked) >= 5:  # homepage + up to 4 contact attempts
            break
    return ""


def extract_lead(item: Dict, query: str) -> Optional[Dict]:
    address = item.get("address") or ""
    phone = " ".join(str(item.get("phone") or "").split())
    place_id = item.get("place_id") or item.get("data_id") or ""

    # Required filters: must have phone and Peshawar address.
    if not normalize_phone(phone):
        return None
    if not is_peshawar_address(address):
        return None
    if not place_id:
        # place_id is required for dedupe; skip if missing.
        return None

    gps = item.get("gps_coordinates") or {}
    return {
        "place_id": str(place_id),
        "name": item.get("title") or "",
        "phone": phone,
        "email": "",
        "address": address,
        "website": item.get("website") or "",
        "rating": item.get("rating") if item.get("rating") is not None else "",
        "reviews": item.get("reviews") if item.get("reviews") is not None else "",
        "type": item.get("type") or "",
        "category": item.get("category") or "",
        "latitude": gps.get("latitude", ""),
        "longitude": gps.get("longitude", ""),
        "google_maps_url": item.get("link") or item.get("place_id_search") or "",
        "query": query,
    }



def read_csv_leads(csv_path: str) -> List[Dict]:
    if not os.path.exists(csv_path):
        return []
    ensure_csv_schema(csv_path)
    with open(csv_path, "r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        return [{k: (row.get(k) or "") for k in CSV_FIELDS} for row in reader]


def load_seen_from_csv(csv_path: str) -> Dict[str, Set[str]]:
    seen = {"place_id": set(), "phone": set(), "email": set(), "name_address": set()}
    for row in read_csv_leads(csv_path):
        remember_lead(row, seen)
    return seen


def merge_seen(target: Dict[str, Set[str]], source: Dict[str, Set[str]]) -> None:
    for k, vals in source.items():
        target.setdefault(k, set()).update(v for v in vals if v)


def get_gspread_client() -> gspread.Client:
    """OAuth Desktop auth: opens browser once, saves token.json for future runs."""
    creds_path = os.getenv("GOOGLE_CREDENTIALS_FILE", "credentials.json")
    token_path = os.getenv("GOOGLE_TOKEN_FILE", "token.json")
    if not os.path.exists(creds_path):
        raise SystemExit(
            f"Missing {creds_path}. Download OAuth Desktop client JSON from Google Cloud "
            "and save it as credentials.json (or set GOOGLE_CREDENTIALS_FILE in .env)."
        )
    return gspread.oauth(credentials_filename=creds_path, authorized_user_filename=token_path)


def get_or_create_worksheet(sh, title: str):
    try:
        ws = sh.worksheet(title)
        if ws is not None:
            return ws
    except Exception:
        pass
    return sh.add_worksheet(title=title, rows=1000, cols=len(CSV_FIELDS))


def load_seen_from_worksheet(ws) -> Dict[str, Set[str]]:
    seen = {"place_id": set(), "phone": set(), "email": set(), "name_address": set()}
    values = ws.get_all_values()
    if not values:
        return seen
    headers = [str(h).strip() for h in values[0]]
    for row in values[1:]:
        rec = {h: (row[i] if i < len(row) else "") for i, h in enumerate(headers)}
        remember_lead(rec, seen)
    return seen


def ensure_sheet_headers(ws, existing_values: List[List[str]]) -> (List[str], List[List[str]]):
    first_row = existing_values[0] if existing_values else []
    header_is_blank = (not first_row) or all(not str(c).strip() for c in first_row)
    if not existing_values or header_is_blank:
        ws.update(range_name="A1", values=[CSV_FIELDS], value_input_option="RAW")
        return list(CSV_FIELDS), (existing_values[1:] if len(existing_values) > 1 else [])
    headers = [str(h).strip() for h in first_row]
    missing = [c for c in CSV_FIELDS if c not in headers]
    if missing:
        headers = headers + missing
        ws.update(range_name="A1", values=[headers], value_input_option="RAW")
    return headers, existing_values[1:]


def lead_meets_filter(lead: Dict, require_email: bool = True) -> bool:
    if require_email:
        return lead_has_required_fields(lead)
    return bool(normalize_phone(lead.get("phone")))


def append_new_leads_to_worksheet(ws, leads: List[Dict], seen: Dict[str, Set[str]], require_email: bool = True) -> Dict[str, int]:
    existing_values = ws.get_all_values()
    headers, _existing_rows = ensure_sheet_headers(ws, existing_values)
    new_rows: List[List[str]] = []
    skipped = 0
    for lead in leads:
        if not lead_meets_filter(lead, require_email=require_email):
            skipped += 1
            continue
        if is_duplicate_lead(lead, seen):
            skipped += 1
            continue
        remember_lead(lead, seen)
        new_rows.append([lead.get(col, "") if col in CSV_FIELDS else "" for col in headers])
    if new_rows:
        ws.append_rows(new_rows, value_input_option="RAW")
    return {"uploaded": len(new_rows), "skipped": skipped, "rows_now": len(ws.get_all_values())}


def _normalize_sheet_id(sheet_id_or_url: str) -> str:
    value = (sheet_id_or_url or "").strip()
    m = re.search(r"/spreadsheets/d/([a-zA-Z0-9-_]+)", value)
    if m:
        return m.group(1)
    return value


def sync_csv_to_sheets(csv_path: str, sheet_id: str, require_email: bool = True) -> Dict[str, int]:
    """Upload only new rows from CSV to Google Sheets (main sheet1 + Lead Stream).

    Zero-duplicate rule: before uploading, check place_id, normalized phone, normalized email,
    and normalized name+address against ALL three sources:
      - peshawar_leads.csv
      - main Google Sheet tab (sheet1)
      - 'Lead Stream' tab (read all existing rows; create if missing)
    Default enforces: lead must have BOTH phone and email.
    """
    leads = read_csv_leads(csv_path)
    # Enforce selected filter for anything we consider uploading.
    leads = [l for l in leads if lead_meets_filter(l, require_email=require_email)]

    client = get_gspread_client()
    clean_id = _normalize_sheet_id(sheet_id)
    sh = client.open_by_key(clean_id)

    # Main tab is sheet1 (first tab).
    try:
        ws_main = sh.sheet1
    except Exception:
        ws_main = sh.get_worksheet(0)
    if ws_main is None:
        ws_main = sh.add_worksheet(title="Sheet1", rows=1000, cols=len(CSV_FIELDS))

    ws_stream = get_or_create_worksheet(sh, "Lead Stream")

    # Seen from sheets (the destinations) - used to prevent re-uploading.
    seen_main = load_seen_from_worksheet(ws_main)
    seen_stream = load_seen_from_worksheet(ws_stream)
    seen_csv = load_seen_from_csv(csv_path)  # source of truth; also used to avoid CSV-internal dupes

    # Dedupe across ALL 3 sources before uploading (sheet1 + Lead Stream + CSV identity check).
    # Skip if lead already exists in ANY source (never pasted twice across tabs).
    # Note: CSV is the source list; we don't block a CSV row just because it's in CSV —
    # we block if it's already in sheet1 or Lead Stream (or already uploaded in this run).
    seen_for_main = _combine_seen(seen_main, seen_stream)
    seen_runtime = {"place_id": set(), "phone": set(), "email": set(), "name_address": set()}
    main_stats = append_new_leads_to_worksheet(ws_main, leads, _combine_seen(seen_for_main, seen_runtime), require_email=require_email)

    # Lead Stream: check all 3 sources again (main may now include just-uploaded rows).
    seen_main_after = load_seen_from_worksheet(ws_main)
    seen_stream_now = load_seen_from_worksheet(ws_stream)
    seen_for_stream = _combine_seen(seen_main_after, seen_stream_now)
    seen_runtime2 = {"place_id": set(), "phone": set(), "email": set(), "name_address": set()}
    stream_stats = append_new_leads_to_worksheet(ws_stream, leads, _combine_seen(seen_for_stream, seen_runtime2), require_email=require_email)

    sheet_url = f"https://docs.google.com/spreadsheets/d/{sh.id}"
    return {
        "total_csv": len(leads),
        "uploaded": main_stats["uploaded"],
        "uploaded_lead_stream": stream_stats["uploaded"],
        "skipped_duplicates": main_stats["skipped"],
        "skipped_duplicates_lead_stream": stream_stats["skipped"],
        "sheet_rows": main_stats["rows_now"],
        "lead_stream_rows": stream_stats["rows_now"],
        "sheet_url": sheet_url,
    }


def _combine_seen(*seens: Dict[str, Set[str]]) -> Dict[str, Set[str]]:
    combined = {"place_id": set(), "phone": set(), "email": set(), "name_address": set()}
    for s in seens:
        merge_seen(combined, s)
    return combined


def sync_to_google_sheets(csv_path: str, sheet_id: str, require_email: bool = True) -> Dict[str, int]:
    """Backward-compatible wrapper."""
    return sync_csv_to_sheets(csv_path, sheet_id, require_email=require_email)

def read_existing_place_ids(csv_path: str) -> Set[str]:
    if not os.path.exists(csv_path):
        return set()
    place_ids: Set[str] = set()
    with open(csv_path, "r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            pid = (row.get("place_id") or "").strip()
            if pid:
                place_ids.add(pid)
    return place_ids


def ensure_csv_schema(csv_path: str) -> None:
    """Upgrade existing CSV to include new columns (e.g., email) without losing data."""
    if not os.path.exists(csv_path):
        return
    with open(csv_path, "r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        existing_fields = reader.fieldnames or []
        rows = list(reader)
    if not existing_fields:
        return
    if "email" in existing_fields and existing_fields == CSV_FIELDS:
        return
    # Merge: keep known order, then any extra existing fields.
    merged_fields: List[str] = list(CSV_FIELDS)
    for field in existing_fields:
        if field not in merged_fields:
            merged_fields.append(field)
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=merged_fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in merged_fields})


def append_leads(csv_path: str, leads: Iterable[Dict], require_email: bool = True) -> int:
    file_exists = os.path.exists(csv_path)
    if file_exists:
        ensure_csv_schema(csv_path)
    written = 0
    with open(csv_path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if not file_exists:
            writer.writeheader()
        for lead in leads:
            # Enforce rule: must have BOTH phone and email before saving (default).
            if require_email:
                if not lead_has_required_fields(lead):
                    continue
            else:
                if not normalize_phone(lead.get("phone")):
                    continue
            writer.writerow({k: lead.get(k, "") for k in CSV_FIELDS})
            written += 1
    return written


NICHE_OPTIONS = [
    "Dental / Aesthetic Clinics",
    "Real Estate Agencies",
    "Software Houses",
    "Private Schools / Academies",
    "Gyms & Fitness",
]
AREA_OPTIONS = [
    "Hayatabad",
    "University Road",
    "Saddar",
    "GT Road",
    "Warsak Road",
    "Karkhano Market",
    "All Peshawar",
]


def _prompt_choice(title: str, options: List[str], allow_custom: bool = True, custom_label: str = "Type my own custom value") -> str:
    print(f"\n{title}")
    for i, opt in enumerate(options, 1):
        print(f"  {i}. {opt}")
    if allow_custom:
        print(f"  {len(options) + 1}. {custom_label}")
    while True:
        raw = input("Select number: ").strip()
        if not raw.isdigit():
            print("Please enter a number from the list.")
            continue
        idx = int(raw)
        if 1 <= idx <= len(options):
            return options[idx - 1]
        if allow_custom and idx == len(options) + 1:
            custom = input("Type custom value: ").strip()
            if custom:
                return custom
            print("Custom value cannot be empty.")
            continue
        print("Invalid choice. Try again.")


def _prompt_yes_no(prompt: str, default_no: bool = True) -> bool:
    suffix = " (y/N): " if default_no else " (Y/n): "
    while True:
        raw = input(prompt + suffix).strip().lower()
        if not raw:
            return not default_no
        if raw in ("y", "yes"):
            return True
        if raw in ("n", "no"):
            return False
        print("Please answer y or n.")


def normalize_history_text(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def history_already_searched(history_path: str, niche: str, area: str) -> Optional[Dict[str, str]]:
    """Return prior matching HISTORY row (dict) if same niche+area already searched."""
    if not os.path.exists(history_path):
        return None
    niche_n = normalize_history_text(niche)
    area_n = normalize_history_text(area) or "all peshawar"
    try:
        with open(history_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
    except Exception:
        return None
    # Parse markdown table rows: | Date | Niche | Peshawar Area | Leads Saved | Notes |
    for line in lines:
        if not line.strip().startswith("|"):
            continue
        parts = [p.strip() for p in line.strip().strip("|").split("|")]
        if len(parts) < 5:
            continue
        date, h_niche, h_area, leads_saved, notes = parts[:5]
        if date.lower() == "date" or set(date) == {"-"}:
            continue
        if normalize_history_text(h_niche) == niche_n and normalize_history_text(h_area) == area_n:
            return {
                "date": date,
                "niche": h_niche,
                "area": h_area,
                "leads_saved": leads_saved,
                "notes": notes,
            }
    return None


def append_history_entry(history_path: str, niche: str, area: str, leads_saved: int, notes: str) -> None:
    from datetime import datetime
    date = datetime.now().strftime("%Y-%m-%d")
    area_val = area.strip() or "All Peshawar"
    # Escape pipes/newlines for markdown table safety.
    safe_notes = " ".join(str(notes).replace("|", "/").split())
    row = f"| {date} | {niche} | {area_val} | {leads_saved} | {safe_notes} |\n"
    # Ensure file ends with newline and append.
    needs_nl = True
    if os.path.exists(history_path):
        with open(history_path, "rb") as f:
            try:
                f.seek(-1, os.SEEK_END)
                needs_nl = f.read(1) != b"\n"
            except Exception:
                needs_nl = True
    with open(history_path, "a", encoding="utf-8") as f:
        if needs_nl:
            f.write("\n")
        f.write(row)


def run_search(args: argparse.Namespace, interactive: bool = False) -> Dict[str, object]:
    """Run one search+extract+save+sync cycle. Returns summary dict."""
    load_env()
    serp_key = require_env("SERPAPI_API_KEY")
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()

    user_query = (args.query or "").strip()
    area = (args.area or "").strip()
    if not user_query:
        raise SystemExit("Query cannot be empty. (Or use --sync-only to sync existing CSV.)")

    target_city = get_target_city()
    # Peshawar-only lock: always anchor search to Peshawar.
    area_for_query = area if area and area.lower() not in ("all peshawar", "peshawar") else ""
    query_for_refine = f"{user_query} in {area_for_query}, Peshawar" if area_for_query else f"{user_query} in Peshawar"

    search_query = query_for_refine
    if not args.no_gemini:
        if not gemini_key:
            print("Warning: GEMINI_API_KEY not set; using raw query. (Use --no-gemini to silence.)")
        else:
            client = genai.Client(api_key=gemini_key)
            search_query = build_gemini_query(client, query_for_refine)
            if area_for_query and area_for_query.lower() not in search_query.lower():
                search_query = f"{search_query} {area_for_query}".strip()

    print(f"Search query: {search_query}")
    print(f"Target city (locked): {target_city} (ll={PESHAWAR_LL}, gl=pk)")
    if area_for_query:
        print(f"Target area: {area_for_query}")
    else:
        print("Target area: All Peshawar")
    print("HISTORY.md checked before search to avoid repeating the same niche + area.")
    print(f"Fetching up to {args.limit} results from SerpApi...")

    raw_results = fetch_maps_results(serp_key, search_query, args.limit)
    print(f"Fetched {len(raw_results)} raw results.")

    seen = load_seen_from_csv(args.output)
    sheet_seen_loaded = False
    sheet_id = os.getenv("GOOGLE_SHEET_ID", "").strip()
    if sheet_id and sheet_id != "paste_your_google_sheet_id_here":
        try:
            client = get_gspread_client()
            sh = client.open_by_key(_normalize_sheet_id(sheet_id))
            try:
                ws_main = sh.sheet1
            except Exception:
                ws_main = sh.get_worksheet(0)
            ws_stream = get_or_create_worksheet(sh, "Lead Stream")
            merge_seen(seen, load_seen_from_worksheet(ws_main))
            merge_seen(seen, load_seen_from_worksheet(ws_stream))
            sheet_seen_loaded = True
            print("Loaded existing leads from CSV + sheet1 + Lead Stream for dedupe.")
        except Exception as e:
            print(f"Warning: could not load Google Sheets for dedupe check ({e}). Will still dedupe against CSV.")
    if not sheet_seen_loaded:
        print("Dedupe check: CSV loaded" + ("" if not sheet_id else " (Sheets not fully loaded)."))

    new_leads: List[Dict] = []
    skipped_duplicate = 0
    skipped_filter = 0
    emails_found = 0
    require_email = bool(getattr(args, "require_email", True))

    for item in raw_results:
        lead = extract_lead(item, search_query)
        if not lead:
            skipped_filter += 1
            continue
        if is_duplicate_lead({"place_id": lead.get("place_id",""), "phone":"", "email":"", "name":"","address":""}, seen):
            skipped_duplicate += 1
            continue
        website = (lead.get("website") or "").strip()
        if website:
            email = find_public_email(website)
            lead["email"] = email
            if email:
                emails_found += 1
        if require_email:
            if not lead_has_required_fields(lead):
                skipped_filter += 1
                continue
        else:
            if not normalize_phone(lead.get("phone")):
                skipped_filter += 1
                continue
        if is_duplicate_lead(lead, seen):
            skipped_duplicate += 1
            continue
        remember_lead(lead, seen)
        new_leads.append(lead)

    written = append_leads(args.output, new_leads, require_email=require_email) if new_leads else 0

    print(f"Saved {written} new lead(s) to {args.output}")
    print(f"Found {emails_found} public email(s) for leads with websites.")
    print(f"Skipped {skipped_duplicate} duplicate(s) (place_id/phone/email/name+address across CSV+sheet1+Lead Stream).")
    print(f"Skipped {skipped_filter} result(s) (missing required fields, not Peshawar, or missing place_id).")
    if written == 0:
        print("No new leads saved.")

    maybe_sync_to_sheets(args.output, require_email=require_email)

    # History log (automatic)
    history_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "HISTORY.md")
    filter_note = "phone+email required" if require_email else "phone required only"
    notes = (
        f"Interactive/CLI run. Fetched {len(raw_results)} raw, saved {written} new, "
        f"{skipped_duplicate} duplicates, {skipped_filter} filtered, {emails_found} public emails found. "
        f"Filter: {filter_note}. Synced to sheet1+Lead Stream when configured."
    )
    append_history_entry(history_path, user_query, area or "All Peshawar", written, notes)
    print(f"Appended run to HISTORY.md ({user_query} / {area or 'All Peshawar'}).")

    sheet_url = ""
    sheet_id_env = os.getenv("GOOGLE_SHEET_ID", "").strip()
    if sheet_id_env and sheet_id_env != "paste_your_google_sheet_id_here":
        sheet_url = f"https://docs.google.com/spreadsheets/d/{_normalize_sheet_id(sheet_id_env)}"

    return {
        "written": written,
        "emails_found": emails_found,
        "skipped_duplicate": skipped_duplicate,
        "skipped_filter": skipped_filter,
        "sheet_url": sheet_url,
        "raw": len(raw_results),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Peshawar lead-generation agent (Gemini + SerpApi Google Maps)."
    )
    parser.add_argument(
        "query",
        nargs="?",
        default="",
        help="What to search for (e.g. 'dentists', 'software houses', 'restaurants').",
    )
    parser.add_argument(
        "--area",
        default="",
        help="Peshawar area/neighborhood to target (e.g. 'Hayatabad', 'University Road').",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Max number of Google Maps results to fetch (default: 20).",
    )
    parser.add_argument(
        "--output",
        default="peshawar_leads.csv",
        help="Output CSV file (default: peshawar_leads.csv).",
    )
    parser.add_argument(
        "--no-gemini",
        action="store_true",
        help="Skip Gemini query refinement and use the raw query.",
    )
    parser.add_argument(
        "--sync-only",
        action="store_true",
        help="Only sync existing CSV leads to Google Sheets (no SerpApi search).",
    )
    parser.add_argument(
        "--require-email",
        action="store_true",
        default=True,
        help="Require BOTH phone and email (default behavior).",
    )
    parser.add_argument(
        "--phone-only",
        action="store_true",
        help="Allow leads with phone even if email is missing.",
    )
    return parser.parse_args()


def maybe_sync_to_sheets(csv_path: str, require_email: bool = True) -> None:
    sheet_id = os.getenv("GOOGLE_SHEET_ID", "").strip()
    if not sheet_id or sheet_id == "paste_your_google_sheet_id_here":
        print("GOOGLE_SHEET_ID not set in .env; skipping Google Sheets sync.")
        return
    try:
        stats = sync_csv_to_sheets(csv_path, sheet_id, require_email=require_email)
        filter_label = "phone+email" if require_email else "phone-only-allowed"
        print(
            f"Google Sheets sync (sheet1): {stats['uploaded']} new row(s) uploaded, "
            f"{stats['skipped_duplicates']} duplicate(s) skipped "
            f"(from {stats['total_csv']} CSV row(s), filter: {filter_label})."
        )
        print(
            f"Lead Stream sync: {stats.get('uploaded_lead_stream',0)} new row(s) uploaded, "
            f"{stats.get('skipped_duplicates_lead_stream',0)} duplicate(s) skipped."
        )
        if stats.get("sheet_url"):
            print(f"Sheet URL: {stats['sheet_url']}")
        if stats.get("sheet_rows") is not None:
            print(f"Rows now in sheet1 (including header): {stats['sheet_rows']}")
        if stats.get("lead_stream_rows") is not None:
            print(f"Rows now in Lead Stream (including header): {stats['lead_stream_rows']}")
    except Exception as e:
        print(f"Google Sheets sync failed: {e}")


def run_interactive() -> None:
    load_env()
    target_city = get_target_city()
    print("=== Peshawar Lead Agent (Interactive) ===")
    print(f"Target city locked to: {target_city}")
    print("This will use SerpApi credits only when you confirm a search.")

    while True:
        niche = _prompt_choice("Pick a niche:", NICHE_OPTIONS, allow_custom=True, custom_label="Type my own custom niche")
        area = _prompt_choice("Pick a Peshawar area:", AREA_OPTIONS, allow_custom=True, custom_label="Type custom area")
        filter_choice = _prompt_choice(
            "Pick filter:",
            ["Phone + Email required [default]", "Phone required only"],
            allow_custom=False,
        )
        require_email = filter_choice.startswith("Phone + Email")

        # Automatic HISTORY.md check BEFORE calling SerpApi.
        history_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "HISTORY.md")
        area_for_history = "" if area.lower() == "all peshawar" else area
        prior = history_already_searched(history_path, niche, area_for_history or "All Peshawar")
        if prior:
            print("\nWARNING: This niche + area was already searched (HISTORY.md).")
            print(
                f"  Previous: date={prior['date']}, niche={prior['niche']}, area={prior['area']}, "
                f"leads_saved={prior['leads_saved']}"
            )
            print("  Continuing may waste SerpApi credits.")
            if not _prompt_yes_no("Continue anyway?", default_no=True):
                print("Skipped. No SerpApi search was run.")
                if not _prompt_yes_no("Run another search?", default_no=True):
                    print("Done.")
                    return
                continue

        args = argparse.Namespace(
            query=niche,
            area="" if area.lower() == "all peshawar" else area,
            limit=20,
            output="peshawar_leads.csv",
            no_gemini=False,
            sync_only=False,
            require_email=require_email,
            phone_only=not require_email,
        )
        summary = run_search(args, interactive=True)
        sheet_url = summary.get("sheet_url") or "(GOOGLE_SHEET_ID not set)"
        print("\n--- Run Summary ---")
        print(f"Niche: {niche}")
        print(f"Area: {area}")
        print(f"Saved new leads: {summary.get('written', 0)}")
        print(f"Duplicates skipped: {summary.get('skipped_duplicate', 0)}")
        print(f"Filtered out: {summary.get('skipped_filter', 0)}")
        print(f"Public emails found: {summary.get('emails_found', 0)}")
        print(f"Sheet URL: {sheet_url}")

        if not _prompt_yes_no("Run another search?", default_no=True):
            print("Done.")
            return


def main() -> None:
    args = parse_args()
    load_env()

    # Normalize filter flags.
    if getattr(args, "phone_only", False):
        args.require_email = False

    # Sync-only mode: no SerpApi/Gemini search, just upload CSV rows to Google Sheets.
    if args.sync_only:
        sheet_id = os.getenv("GOOGLE_SHEET_ID", "").strip()
        if not sheet_id or sheet_id == "paste_your_google_sheet_id_here":
            raise SystemExit("Missing GOOGLE_SHEET_ID. Set it in .env to sync to Google Sheets.")
        print(f"Sync-only mode: uploading new leads from {args.output} to Google Sheets...")
        stats = sync_csv_to_sheets(args.output, sheet_id)
        print(
            f"Google Sheets sync complete (sheet1): {stats['uploaded']} new row(s) uploaded, "
            f"{stats['skipped_duplicates']} duplicate(s) skipped "
            f"(from {stats['total_csv']} CSV row(s) with phone+email)."
        )
        print(
            f"Lead Stream sync: {stats.get('uploaded_lead_stream',0)} new row(s) uploaded, "
            f"{stats.get('skipped_duplicates_lead_stream',0)} duplicate(s) skipped."
        )
        print(f"Sheet URL: {stats.get('sheet_url','')}")
        print(f"Rows now in sheet1 (including header): {stats.get('sheet_rows',0)}")
        print(f"Rows now in Lead Stream (including header): {stats.get('lead_stream_rows',0)}")
        return

    # Interactive mode when no query/flags-driven search is provided.
    if not (args.query or "").strip():
        run_interactive()
        return

    # CLI mode: also check HISTORY.md before SerpApi to avoid wasting credits.
    history_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "HISTORY.md")
    prior = history_already_searched(history_path, args.query, (args.area or "All Peshawar"))
    if prior:
        print("WARNING: This niche + area was already searched (HISTORY.md).")
        print(
            f"  Previous: date={prior['date']}, niche={prior['niche']}, area={prior['area']}, "
            f"leads_saved={prior['leads_saved']}"
        )
        print("  Continuing may waste SerpApi credits.")
        if not _prompt_yes_no("Continue anyway?", default_no=True):
            print("Skipped. No SerpApi search was run.")
            return

    run_search(args, interactive=False)


if __name__ == "__main__":
    main()
