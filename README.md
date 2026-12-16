# Peshawar Leads (Python CLI)

A small CLI lead-generation agent that finds businesses in **Peshawar, Pakistan** using:

- **Gemini 2.5 Flash** (`google-genai`) to refine your search query
- **SerpApi** Google Maps engine (`google_maps`) to fetch local business results

Results are filtered to Peshawar-only addresses with a phone number, saved to `peshawar_leads.csv`, and deduplicated by `place_id`.

## Requirements

- Python 3.9+
- A Gemini API key
- A SerpApi API key

## Setup

```bash
cd /home/muhammad-khan/peshawar-leads
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Create your `.env` from the example and add your keys:

```bash
cp .env.example .env
```

Edit `.env`:

```env
GEMINI_API_KEY=your_gemini_api_key_here
SERPAPI_API_KEY=your_serpapi_api_key_here
```

> Keep `.env` private. It is already ignored by `.gitignore`.

## Run

```bash
python lead_agent.py "software houses"
```

Options:

```bash
python lead_agent.py "dentists" --limit 40 --output peshawar_leads.csv
python lead_agent.py "restaurants" --no-gemini   # skip Gemini query refinement
```

## What it does

- Locks searches to Peshawar: `location="Peshawar, Khyber Pakhtunkhwa, Pakistan"`, `gl="pk"`
- Uses Gemini 2.5 Flash to turn your request into a concise Maps query (unless `--no-gemini`)
- Fetches results from SerpApi `google_maps` engine
- Filters out any business whose address does not contain "Peshawar" or has no phone number
- Appends new rows to `peshawar_leads.csv` and skips duplicates using `place_id`

## Output columns

`place_id, name, phone, address, website, rating, reviews, type, category, latitude, longitude, google_maps_url, query`

## Notes

- If `GEMINI_API_KEY` is missing, the tool falls back to your raw query (or pass `--no-gemini`).
- SerpApi usage depends on your plan/credits.
# peshawar-lead-agents
