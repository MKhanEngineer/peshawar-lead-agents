# Skill: peshawar-lead-finder

A simple guide for running the Peshawar lead-finder agent in this project.

## What it does
- Uses Gemini 2.5 Flash to refine your search query (optional).
- Uses SerpApi Google Maps to find businesses.
- Locks results to **Peshawar, Khyber Pakhtunkhwa, Pakistan**.
- Checks business website homepage and Contact page for a public email address.
- Keeps only leads that have **BOTH** a non-empty phone number **AND** a non-empty email address.
- Saves results to CSV and syncs to Google Sheets (main `sheet1` tab + `Lead Stream` tab) with zero-duplicate rules.

## Before you run
1. Make sure keys/config are in `.env` (never hardcode them):
   - `GEMINI_API_KEY=...`
   - `SERPAPI_API_KEY=...`
   - `GOOGLE_SHEET_ID=...` (for Sheets sync)
2. Check `HISTORY.md` first to avoid repeating the same **niche + Peshawar area** (saves SerpApi free credits).
3. Install dependencies if needed: `pip install -r requirements.txt`

> Script in this repo: `peshawar_lead_agent.py` (also `lead_agent.py` exists; use `peshawar_lead_agent.py` for the latest rules).

## How to run

Basic command:
```bash
python3 peshawar_lead_agent.py "<niche>" --area "<peshawar-area>" --output peshawar_leads.csv
```

Examples:
```bash
python3 peshawar_lead_agent.py "Aesthetic Dentist" --area "Peshawar" --output peshawar_leads.csv
python3 peshawar_lead_agent.py "dentists" --area "Hayatabad" --output peshawar_leads.csv
```

Sync existing CSV to Google Sheets only (no SerpApi search):
```bash
python3 peshawar_lead_agent.py --sync-only --output peshawar_leads.csv
```

### Arguments
- `"<niche>"` (required for search): The business type to search for (e.g., dentists, restaurants, software houses).
- `--area "<peshawar-area>"` (optional): A Peshawar neighborhood to focus the search. Use one of the target areas below.
- `--output <file.csv>` (optional): Where to save leads. Default: `peshawar_leads.csv`.
- `--limit <n>` (optional): Max raw results to fetch from SerpApi (default: 20).
- `--no-gemini` (optional): Skip Gemini query refinement and use the raw query.
- `--sync-only` (optional): Sync existing CSV to Google Sheets without running a SerpApi search.

## Target Peshawar neighborhoods
Use these areas to keep searches specific and avoid duplicate credit usage:
- Hayatabad
- University Road
- Saddar
- GT Road
- Karkhano Market
- Warsak Road

## Lead quality & dedupe rules (strict)
- **Both phone AND email required:** keep only leads with a non-empty phone number and a non-empty public email.
- **Email extraction:** for businesses with a website, check homepage and Contact page for a public email address.
- **Zero duplicates across main sheet AND "Lead Stream":** before saving/uploading, check `place_id`, normalized `phone`, normalized `email`, and normalized `name + address` against ALL three sources:
  - `peshawar_leads.csv`
  - Main Google Sheet tab (`sheet1`)
  - `Lead Stream` tab (read all existing rows; create it if missing)
- If a lead exists in ANY of those places, skip it (never paste twice).

## After each run
- Record the run in `HISTORY.md` (date, niche, Peshawar area, leads saved, notes).
- Confirm how many new leads were saved vs. duplicates skipped.
