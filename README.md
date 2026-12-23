# Deskwise

A small multi-tenant front-desk portal. Two businesses (Maple Tutors and Northwind Cafe) each have an owner and a staff login, and each can only ever see its own customer requests. Built with FastAPI, Jinja templates and SQLite.
## User Interface
<div align="center">
  <img src="screen_1.png" alt="Screen 1">
</div>


<div align="center">
  <img src="screen_2.png" alt="Screen 2">
</div>


<div align="center">
  <img src="screen_3.png" alt="Screen 3">
</div>



## Run it
```bash
pip install -r requirements.txt   # fastapi, uvicorn, jinja2, itsdangerous, httpx
python3 app.py                    # http://127.0.0.1:5000
```
Sign in with one of the demo emails (no passwords, local testing only):
`owner@a.example.com`, `staff@a.example.com`, `owner@b.example.com`, `staff@b.example.com`.

## What you can do
- **Owner:** sees full private codes, a summary bar, can resolve/reopen, edit notes and delete.
- **Staff:** sees masked codes (`A-******`), can search and add inquiries, cannot delete or resolve.
- **Both:** open a record and press **Run AI Triage** for a category, priority and a one-sentence reply.

## AI triage
Default is a local rule-based stand-in: no key, no network. To use a live model, set one key in the terminal before starting the app (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GROQ_API_KEY` or `GEMINI_API_KEY`). Any failure falls back to the local rules. Details are in `DESIGN_NOTES.md` section 5.

## Checks (all use a temporary copy of the database)
```bash
python3 test_e2e.py          # 71 end-to-end checks
python3 run_ai_test_set.py   # writes ai_test_set.csv (10 cases)
python3 leak_test.py         # tenant B attacks tenant A, writes leak_test_log.txt
```

## Files
`app.py` routes, `db.py` all SQL (tenant-scoped), `triage.py` AI triage, `templates/` and `static/` UI, `tenants.json` seed data, `tenants.db` the database, `DESIGN_NOTES.md` design notes.
