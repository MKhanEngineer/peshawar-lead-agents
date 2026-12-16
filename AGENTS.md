# AGENTS.md

## Rules for this project

- **Peshawar-only:** Always lock all lead searches to Peshawar, Pakistan.
- **No hardcoded keys:** Never hardcode API keys; always read them from `.env`.
- **Never repeat searches:** Before calling SerpApi, check `HISTORY.md` first so we never search the same Peshawar niche + area twice and never waste free monthly credits.
- **Both phone AND email required (must include both):** Keep the website email extractor active (check the business website homepage and Contact page for a public email address). Every saved lead MUST have BOTH a non-empty `phone` number AND a non-empty `email` address. Drop any business missing either `phone` or `email`.
- **Zero duplicates across main sheet AND "Lead Stream":** Before saving or uploading any lead, check `place_id`, normalized `phone`, normalized `email`, and normalized `name + address` against ALL three sources: `peshawar_leads.csv`, the main Google Sheet tab (`sheet1`), and the `Lead Stream` tab in the Google Sheet (read all existing rows from `Lead Stream` too, and create `Lead Stream` if it doesn't exist yet). If a lead already exists in ANY of those places, skip it so the same entry is never pasted twice.
- **Explain commands:** Explain every terminal command simply before running it.
- **Update history after work:** After every run or code change, update `HISTORY.md` with the date, what changed, and how many leads were saved.
