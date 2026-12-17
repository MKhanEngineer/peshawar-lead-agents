# Peshawar Lead Agent (`peshawar-lead-agents`)

A Peshawar-locked lead-generation agent that finds local businesses via **SerpApi Google Maps**, enriches leads by extracting a public email from the business website (homepage + Contact page), and saves/syncs clean, deduped leads.

## What it does

- **Peshawar-locked search:** Targets `TARGET_CITY` (Peshawar) and SerpApi Google Maps (`ll/gl/hl`) so searches stay in Peshawar.
- **Gemini query refinement (optional):** Uses Gemini (`google-genai`) to turn a request into a concise Maps query (can be skipped with `--no-gemini`).
- **Interactive terminal menu:** Running with no args launches a menu to pick niche, Peshawar area, and filter.
- **Website email extraction:** For leads with a website, checks homepage and likely Contact page(s) for a public email.
- **Quality filters:** Default keeps leads with **both phone AND email** (or phone-only mode via flag).
- **Cross-source deduplication (zero duplicates):** Before saving/uploading, checks `place_id`, normalized phone, normalized email, and normalized `name+address` across `peshawar_leads.csv`, Google Sheet `sheet1`, and the `Lead Stream` tab.
- **Google Sheets sync:** Uploads only new, non-duplicate rows to `sheet1` and `Lead Stream` (creates `Lead Stream` if missing) using `value_input_option="RAW"`.
- **Credit protection (`HISTORY.md`):** Checks `HISTORY.md` before SerpApi searches to warn about repeated niche+area runs, and appends a run log after each search.

## Required setup

1. **Python 3.9+** and project dependencies.
2. **`.env`** (create from `.env.example`) with placeholder values only:

```env
GEMINI_API_KEY=your_gemini_api_key_here
SERPAPI_API_KEY=your_serpapi_api_key_here
GOOGLE_SHEET_ID=paste_your_google_sheet_id_here
TARGET_CITY=Peshawar, Khyber Pakhtunkhwa, Pakistan
```

3. **Google Sheets OAuth Desktop credentials** file: `credentials.json` (download your own OAuth Desktop client JSON from Google Cloud; do not commit it).  
   On first Sheets sync, OAuth opens a browser and creates `token.json` locally.

> Never commit real keys/tokens/Sheet IDs. `.gitignore` should ignore `.env`, `credentials.json`, `token.json`, `*.csv`, and `__pycache__/`.

## Install dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

`requirements.txt` lists the direct packages used by `peshawar_lead_agent.py` (Gemini, SerpApi/Google Maps, Google Sheets, dotenv, requests).

## Run

### Interactive mode (recommended)

```bash
python3 peshawar_lead_agent.py
```

The menu lets you pick a niche, Peshawar area, and filter. It checks `HISTORY.md` before searching and asks before repeating a niche+area.

### Direct CLI mode

```bash
# Search by niche + area
python3 peshawar_lead_agent.py "Dental Clinics" --area "Hayatabad" --output peshawar_leads.csv

# Phone-only filter (default requires phone + email)
python3 peshawar_lead_agent.py "Software Houses" --area "University Road" --phone-only

# Sync existing CSV to Google Sheets only (no SerpApi/Gemini search)
python3 peshawar_lead_agent.py --sync-only --output peshawar_leads.csv
```

Useful flags: `--area`, `--output`, `--sync-only`, `--phone-only` (also supports `--no-gemini`, `--limit`).

## Output / files

- `peshawar_leads.csv` - saved leads (ignored by git)
- `HISTORY.md` - run/change log for credit protection
- Google Sheet tabs: `sheet1` (main) and `Lead Stream` (new unique leads)

## Security notes

- Keep `.env`, `credentials.json`, `token.json`, and lead CSV files private.
- This repo should not contain real API keys, OAuth secrets, tokens, or Sheet IDs.
