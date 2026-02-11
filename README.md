# Inverter Portal Health Checker

This repo contains a starter automation script (`automation.py`) for the exact workflow you described:

1. Read `inverter_manufacturer` and `project_name` rows from Google Sheets.
2. Route each row to the right portal (QCells or Enphase).
3. Log in and open the project in the partner portal.
4. Capture production graph observations.
5. Use an AI model to classify `good` or `needs attention`.
6. Write the result and notes back to the sheet.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install gspread openai playwright
playwright install chromium
```

Create a Google service account key and set:

- `GOOGLE_APPLICATION_CREDENTIALS=/absolute/path/to/service_account.json`
- Share the target Google Sheet with the service account email.

## Required environment variables

### Core

- `GOOGLE_SHEET_ID`
- `GOOGLE_WORKSHEET_NAME`
- `OPENAI_API_KEY`

### Optional column names

Defaults shown in parentheses:

- `SHEET_MANUFACTURER_COLUMN` (`inverter_manufacturer`)
- `SHEET_PROJECT_COLUMN` (`project_name`)
- `SHEET_RESULT_COLUMN` (`status`)
- `SHEET_NOTES_COLUMN` (`notes`)

### QCells selectors/credentials

- `QCELLS_PORTAL_URL`
- `QCELLS_USERNAME`
- `QCELLS_PASSWORD`
- `QCELLS_USER_SELECTOR`
- `QCELLS_PASS_SELECTOR`
- `QCELLS_SUBMIT_SELECTOR`
- `QCELLS_SEARCH_SELECTOR`
- `QCELLS_PROJECT_LINK_SELECTOR` (can include `{project}` placeholder)
- `QCELLS_GRAPH_SELECTOR`
- `QCELLS_GRAPH_TEXT_SELECTOR` (optional)

### Enphase selectors/credentials

- `ENPHASE_PORTAL_URL`
- `ENPHASE_USERNAME`
- `ENPHASE_PASSWORD`
- `ENPHASE_USER_SELECTOR`
- `ENPHASE_PASS_SELECTOR`
- `ENPHASE_SUBMIT_SELECTOR`
- `ENPHASE_SEARCH_SELECTOR`
- `ENPHASE_PROJECT_LINK_SELECTOR` (can include `{project}` placeholder)
- `ENPHASE_GRAPH_SELECTOR`
- `ENPHASE_GRAPH_TEXT_SELECTOR` (optional)

## Run

```bash
python automation.py
```

## Notes

- The portal selectors differ by account/UI version. Start by testing one project and tuning selectors.
- If the AI output is malformed, the script safely falls back to `needs attention`.
- Set `RECHECK_EXISTING=true` to reprocess rows already marked with a status.
