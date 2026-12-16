#!/usr/bin/env python3
import argparse
import csv
import os
import sys
from typing import Dict, Iterable, List, Optional, Set

from dotenv import load_dotenv
from google import genai
from serpapi import GoogleSearch


PESHAWAR_LOCATION = "Peshawar, Khyber Pakhtunkhwa, Pakistan"
CSV_FIELDS = [
    "place_id",
    "name",
    "phone",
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
            "location": PESHAWAR_LOCATION,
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
    return " ".join(str(phone).split())


def extract_lead(item: Dict, query: str) -> Optional[Dict]:
    address = item.get("address") or ""
    phone = normalize_phone(item.get("phone"))
    place_id = item.get("place_id") or item.get("data_id") or ""

    # Required filters: must have phone and Peshawar address.
    if not phone:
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


def append_leads(csv_path: str, leads: Iterable[Dict]) -> int:
    file_exists = os.path.exists(csv_path)
    written = 0
    with open(csv_path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if not file_exists:
            writer.writeheader()
        for lead in leads:
            writer.writerow(lead)
            written += 1
    return written


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Peshawar lead-generation agent (Gemini + SerpApi Google Maps)."
    )
    parser.add_argument(
        "query",
        help="What to search for (e.g. 'dentists', 'software houses', 'restaurants').",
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
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    load_env()
    serp_key = require_env("SERPAPI_API_KEY")
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()

    user_query = args.query.strip()
    if not user_query:
        raise SystemExit("Query cannot be empty.")

    search_query = user_query
    if not args.no_gemini:
        if not gemini_key:
            print("Warning: GEMINI_API_KEY not set; using raw query. (Use --no-gemini to silence.)")
        else:
            client = genai.Client(api_key=gemini_key)
            search_query = build_gemini_query(client, user_query)

    print(f"Search query: {search_query}")
    print(f"Location: {PESHAWAR_LOCATION} (gl=pk)")
    print(f"Fetching up to {args.limit} results from SerpApi...")

    raw_results = fetch_maps_results(serp_key, search_query, args.limit)
    print(f"Fetched {len(raw_results)} raw results.")

    existing_ids = read_existing_place_ids(args.output)
    new_leads: List[Dict] = []
    skipped_duplicate = 0
    skipped_filter = 0

    for item in raw_results:
        lead = extract_lead(item, search_query)
        if not lead:
            skipped_filter += 1
            continue
        if lead["place_id"] in existing_ids:
            skipped_duplicate += 1
            continue
        existing_ids.add(lead["place_id"])
        new_leads.append(lead)

    written = append_leads(args.output, new_leads) if new_leads else 0

    print(f"Saved {written} new lead(s) to {args.output}")
    print(f"Skipped {skipped_duplicate} duplicate(s) (by place_id).")
    print(f"Skipped {skipped_filter} result(s) (no phone, not Peshawar, or missing place_id).")
    if written == 0:
        print("No new leads saved.")


if __name__ == "__main__":
    main()
