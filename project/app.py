"""Deskwise on FastAPI. Email-only login (no passwords) is LOCAL TESTING ONLY.
All SQL lives in db.py and every records query is scoped to session['tenant_id'].
Run:  python3 app.py   (or: uvicorn app:app --port 5000)"""
import os
import secrets
from pathlib import Path
from urllib.parse import parse_qs

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool
from starlette.middleware.sessions import SessionMiddleware

import db
import triage as ai

HERE = Path(__file__).parent
_key = HERE / ".secret_key"
if not _key.exists():
    _key.write_text(secrets.token_hex(32))
SECRET = os.environ.get("DESKWISE_SECRET") or _key.read_text()

app = FastAPI(title="Deskwise", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SessionMiddleware, secret_key=SECRET, same_site="lax", max_age=8 * 3600)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")
db.migrate()


# ---------- helpers ----------
class NotLoggedIn(Exception):
    pass


def csrf_token(request: Request) -> str:
    return request.session.setdefault("csrf", secrets.token_hex(16))


def flash(request: Request, message: str, kind: str = "ok"):
    request.session.setdefault("_flash", []).append([kind, message])


def render(request: Request, name: str, status_code: int = 200, **ctx):
    ctx.update(session=request.session, csrf=csrf_token(request),
               flashes=request.session.pop("_flash", []))
    return templates.TemplateResponse(request, name, ctx, status_code=status_code)


def go(path: str):
    return RedirectResponse(path, status_code=303)


def login_required(request: Request) -> dict:
    s = request.session
    if "email" not in s:
        raise NotLoggedIn()
    return {"email": s["email"], "tenant_id": s["tenant_id"], "role": s["role"]}


def owner_required(user: dict = Depends(login_required)) -> dict:
    if user["role"] != "owner":
        raise HTTPException(403)
    return user


async def csrf_form(request: Request) -> dict:
    """Parse the urlencoded form body and check the CSRF token."""
    raw = (await request.body()).decode("utf-8", "replace")
    form = {k: v[0] for k, v in parse_qs(raw, keep_blank_values=True).items()}
    sent, want = form.get("csrf", ""), request.session.get("csrf", "")
    if not want or not secrets.compare_digest(sent, want):
        raise HTTPException(400)
    return form


def mask(role: str, code: str) -> str:
    """Server-side masking: staff only ever receive the prefix."""
    return code if role == "owner" else code.split("-")[0] + "-" + "*" * 6


def present(row, role: str) -> dict:
    d = dict(row)
    d["code"] = mask(role, d.pop("private_code"))   # staff never get the real code
    d["status"] = d.get("status") or "open"
    d["initials"] = "".join(w[0] for w in d["customer"].split()[:2]).upper()
    return d


# ---------- error pages ----------
@app.exception_handler(NotLoggedIn)
async def _not_logged_in(request, exc):
    return go("/login")


@app.exception_handler(HTTPException)
async def _http_error(request: Request, exc: HTTPException):
    msgs = {400: ("Please try again", "That form expired. Reload the page and retry."),
            403: ("Owners only", "Your role can't do that."),
            404: ("Not found", "We couldn't find that request.")}
    title, msg = msgs.get(exc.status_code, ("Something went wrong", "Please go back and try again."))
    return render(request, "error.html", exc.status_code, title=title, msg=msg)


# ---------- Screen 1: login ----------
@app.get("/")
def index():
    return go("/queue")


@app.get("/login")
def login_page(request: Request):
    return render(request, "login.html", users=db.list_users(), error=None)


@app.post("/login")
async def login(request: Request, form: dict = Depends(csrf_form)):
    user = db.get_user(form.get("email", "").strip().lower())
    if not user:
        return render(request, "login.html", users=db.list_users(),
                      error="We don't recognise that email.")
    request.session.clear()
    request.session.update(email=user["email"], tenant_id=user["tenant"],
                           role=user["role"], tenant_name=user["tenant_name"])
    return go("/queue")


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return go("/login")


# ---------- Screen 2: queue ----------
@app.get("/queue")
def queue(request: Request, user: dict = Depends(login_required), q: str = "", status: str = ""):
    q = q.strip()
    rows = [present(r, user["role"]) for r in db.list_records(user["tenant_id"], q, status)]
    counts = db.counts(user["tenant_id"]) if user["role"] == "owner" else None
    return render(request, "queue.html", records=rows, q=q, status=status, counts=counts)


@app.post("/queue/add")
async def add(request: Request, user: dict = Depends(login_required), form: dict = Depends(csrf_form)):
    customer = form.get("customer", "").strip()[:80]
    note = form.get("note", "").strip()[:300]
    if not customer or not note:
        flash(request, "Please add both a customer and a note.", "err")
    else:
        flash(request, f"Added {db.add_record(user['tenant_id'], customer, note)}.")
    return go("/queue")


# ---------- Screen 3: record detail + AI triage ----------
@app.get("/records/{rec_id}")
def record(request: Request, rec_id: str, user: dict = Depends(login_required)):
    r = db.get_record(user["tenant_id"], rec_id)          # tenant-scoped fetch
    if not r:
        raise HTTPException(404)
    saved = ai.parse_summary(r["ai_summary"])
    label = ai.label_for(saved["engine"]) if saved else ai.configured_label()
    return render(request, "detail.html", r=present(r, user["role"]), ai=saved, ai_label=label)


@app.post("/records/{rec_id}/triage")
async def run_triage(request: Request, rec_id: str, user: dict = Depends(login_required),
                     form: dict = Depends(csrf_form)):
    r = db.get_record(user["tenant_id"], rec_id)          # tenant-scoped fetch
    if not r:
        raise HTTPException(404)
    # Only the note goes in. A live-model call can take seconds, so keep it off the event loop.
    result = await run_in_threadpool(ai.triage, r["note"])
    summary = ai.to_summary(result)
    db.save_ai_summary(user["tenant_id"], rec_id, summary)  # tenant-scoped write
    flash(request, "AI triage saved." if result["engine"] == ai.LOCAL_ENGINE
          else f"AI triage saved (answered by {result['engine']}).")
    return go(f"/records/{rec_id}")


@app.post("/records/{rec_id}/toggle")
async def toggle(request: Request, rec_id: str, user: dict = Depends(owner_required),
                 form: dict = Depends(csrf_form)):
    r = db.get_record(user["tenant_id"], rec_id)
    if not r:
        raise HTTPException(404)
    new = "open" if (r["status"] or "open") == "resolved" else "resolved"
    db.set_status(user["tenant_id"], rec_id, new)
    return go(f"/records/{rec_id}" if form.get("next") == "detail" else "/queue")


@app.post("/records/{rec_id}/note")
async def edit_note(request: Request, rec_id: str, user: dict = Depends(owner_required),
                    form: dict = Depends(csrf_form)):
    note = form.get("note", "").strip()[:300]
    if not note:
        flash(request, "The note can't be empty.", "err")
    elif not db.update_note(user["tenant_id"], rec_id, note):
        raise HTTPException(404)
    else:
        flash(request, "Note saved.")
    return go(f"/records/{rec_id}")


@app.post("/records/{rec_id}/delete")
async def delete(request: Request, rec_id: str, user: dict = Depends(owner_required),
                 form: dict = Depends(csrf_form)):
    if not db.delete_record(user["tenant_id"], rec_id):
        raise HTTPException(404)
    flash(request, f"Deleted {rec_id}.")
    return go("/queue")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=5000)
