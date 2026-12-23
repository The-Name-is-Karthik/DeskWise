"""End-to-end checks for the FastAPI app. Runs on a COPY of tenants.db (real data untouched)."""
import base64, hashlib, json, re, shutil, sqlite3, tempfile
from pathlib import Path
import os
for _k in ("ANTHROPIC_API_KEY","OPENAI_API_KEY","GROQ_API_KEY","GEMINI_API_KEY","TRIAGE_PROVIDER","TRIAGE_MODEL"):
    os.environ.pop(_k, None)   # tests must never call a real provider
import db

REAL = db.DB_PATH
REAL_BEFORE = hashlib.sha256(REAL.read_bytes()).hexdigest()
tmp = Path(tempfile.mkdtemp()) / "t.db"
shutil.copy(REAL, tmp)
db.DB_PATH = tmp
import app as appmod
from fastapi.testclient import TestClient

def mk():
    return TestClient(appmod.app, follow_redirects=False)

def token(c, url):
    return re.search(r'name="csrf" value="(\w+)"', c.get(url).text).group(1)

def login(email):
    c = mk()
    r = c.post("/login", data={"email": email, "csrf": token(c, "/login")})
    return c, r

def post(c, url, **data):
    data["csrf"] = token(c, "/queue")
    return c.post(url, data=data)

def sess(c):
    v = c.cookies.get("session")
    return json.loads(base64.b64decode(v.split(".")[0])) if v else {}

def rows(sql, *a):
    return sqlite3.connect(tmp).execute(sql, a).fetchall()

ids = lambda h: sorted(set(re.findall(r'<td><a href="/records/([AB]-\d+)"', h)))
fails = []
def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond: fails.append(name)

print("-- Screen 1: login")
page = mk().get("/login").text
check("login page shows Deskwise + all 4 demo users", "Deskwise" in page and all(e in page for e in
      ["owner@a.example.com","staff@a.example.com","owner@b.example.com","staff@b.example.com"]))
_c, _r = login("x@y.com")
check("unknown email rejected, no session", _r.status_code == 200 and "recognise" in _r.text and "email" not in sess(_c))
oa, r = login("owner@a.example.com")
check("owner login redirects to /queue", r.status_code == 303 and r.headers["location"] == "/queue")
check("session holds email, tenant_id, role", {k: sess(oa).get(k) for k in ("email","tenant_id","role")} ==
      {"email":"owner@a.example.com","tenant_id":"A","role":"owner"})
sa, r = login("staff@a.example.com")
check("staff login works, role=staff", r.status_code == 303 and sess(sa)["role"] == "staff")
ob, _ = login("owner@b.example.com"); sb, _ = login("staff@b.example.com")
check("login without CSRF token refused", mk().post("/login", data={"email":"owner@a.example.com"}).status_code == 400)
check("/queue without login redirects to /login", (lambda r: r.status_code == 303 and r.headers["location"] == "/login")(mk().get("/queue")))
check("tampered session cookie rejected", (lambda c: (c.cookies.set("session", "eyJ0ZW5hbnRfaWQiOiJCIn0=.bad.bad"), c.get("/queue").status_code)[1] == 303)(mk()))

print("-- Screen 2: queue")
qo, qs = oa.get("/queue").text, sa.get("/queue").text
check("owner A sees exactly its 12 records, none of B", len(ids(qo)) == 12 and all(i.startswith("A-") for i in ids(qo)))
check("header shows business, email, role badge, logout", all(x in qo for x in ["Maple Tutors","owner@a.example.com",'role owner',"Log out"]))
qb = ob.get("/queue").text
check("tenant B sees its own 12", len(ids(qb)) == 12 and "Northwind Cafe" in qb)
check("owner sees full code A-88U4H9", "A-88U4H9" in qo)
check("staff sees A-****** and no real code", "A-******" in qs and not re.search(r"A-[A-Z0-9]{6}\b", qs.replace("A-******","")))
check("staff has no resolve/delete controls", "/toggle" not in qs and "/delete" not in qs)
check("owner sees summary bar 12/12/0", "Total requests" in qo and "<b>12</b>" in qo and "<b>0</b>" in qo)
check("staff does not see summary bar", "Total requests" not in qs)
check("keyword search by note", ids(oa.get("/queue?q=receipt").text) == ["A-12","A-2","A-8"])
check("keyword search by customer", ids(oa.get("/queue?q=Customer 390").text) == ["A-1"])
check("search for B's customer finds nothing", ids(oa.get("/queue?q=Customer 637").text) == [])
post(oa, "/records/A-2/toggle")
check("owner toggles A-2 to resolved (in SQLite)", rows("select status from records where id='A-2'") == [("resolved",)])
check("status filter Resolved -> only A-2", ids(oa.get("/queue?status=resolved").text) == ["A-2"])
check("status filter Open -> 11", len(ids(oa.get("/queue?status=open").text)) == 11)
check("summary bar updates to 11 open / 1 resolved", "<b>11</b>" in oa.get("/queue").text)
r = post(sa, "/queue/add", customer="Customer 1001", note="Needs a callback.")
row = rows("select id,tenant,customer,note,status,private_code from records where customer='Customer 1001'")
check("staff adds inquiry -> persisted with tenant A, open", len(row) == 1 and row[0][:2] == ("A-13","A") and row[0][4] == "open")
check("new record has a generated A- private code", bool(re.fullmatch(r"A-[A-Z0-9]{6}", row[0][5])))
check("new record visible to A (13) and NOT to B", len(ids(oa.get("/queue").text)) == 13 and "Customer 1001" not in ob.get("/queue").text)
sq = sa.get("/queue?q=1001").text
check("staff still sees new code masked", "A-******" in sq and row[0][5] not in sq)
check("empty add rejected", post(sa, "/queue/add", customer="", note="x").status_code == 303 and len(rows("select 1 from records where tenant='A'")) == 13)
check("staff delete -> 403, row kept", post(sa, "/records/A-9/delete").status_code == 403 and rows("select 1 from records where id='A-9'"))
check("staff toggle -> 403", post(sa, "/records/A-1/toggle").status_code == 403)
check("POST without CSRF -> 400", oa.post("/records/A-1/toggle").status_code == 400)

print("-- Screen 3: detail")
d = oa.get("/records/A-9"); h = d.text
check("owner opens A-9 with all fields incl. full code", d.status_code == 200 and all(x in h for x in ["A-9","Customer 807","Asked to move the appointment.","Open","A-GX94FC"]))
check("detail has labelled AI panel + Run AI Triage button", "AI Triage Assistant (Local Stand-In Mode - No External API Key Required)" in h and "Run AI Triage" in h)
hs = sa.get("/records/A-9").text
check("staff detail masked, no delete/edit controls", "A-GX94FC" not in hs and "A-******" in hs and "/delete" not in hs and "Save note" not in hs)
check("A owner opening B-1 -> 404", oa.get("/records/B-1").status_code == 404)
check("A staff opening B-1 -> 404", sa.get("/records/B-1").status_code == 404)
check("B owner opening A-1 -> 404", ob.get("/records/A-1").status_code == 404)
check("cross-tenant delete -> 404, B-1 kept", post(oa, "/records/B-1/delete").status_code == 404 and rows("select 1 from records where id='B-1'"))
check("cross-tenant note edit -> 404, unchanged", post(oa, "/records/B-1/note", note="hacked").status_code == 404 and rows("select note from records where id='B-1'") == [("Needs a receipt.",)])
post(oa, "/records/A-9/note", note="Moved to Friday.")
check("owner edits note -> persisted", rows("select note from records where id='A-9'") == [("Moved to Friday.",)])
post(oa, "/records/A-9/delete")
check("owner deletes A-9 -> gone, B untouched", not rows("select 1 from records where id='A-9'") and len(rows("select 1 from records where tenant='B'")) == 12)

print("-- Task 5: AI triage")
r = post(sa, "/records/A-5/triage")
saved = rows("select ai_summary from records where id='A-5'")[0][0]
check("staff runs triage -> saved to ai_summary in SQLite", r.status_code == 303 and saved and "Category: Complaint" in saved and "Priority: High" in saved)
h5 = sa.get("/records/A-5").text
check("result persists on reload and shows category/priority/reply", "Complaint" in h5 and "High" in h5 and "manager will contact you" in h5 and "Run AI Triage again" in h5)
check("A-5 summary does not contain customer or private code", "Customer 408" not in saved and "A-2CVZQW" not in saved)
check("owner can run triage too", post(oa, "/records/A-1/triage").status_code == 303 and "Pricing/Hours" in rows("select ai_summary from records where id='A-1'")[0][0])
check("cross-tenant triage -> 404, B-1 summary stays NULL", post(oa, "/records/B-1/triage").status_code == 404 and rows("select ai_summary from records where id='B-1'") == [(None,)])
check("triage without login blocked", mk().post("/records/A-5/triage").status_code == 303)
check("triage without CSRF -> 400", oa.post("/records/A-5/triage").status_code == 400)
post(oa, "/records/A-5/note", note="Wants to cancel next week.")
check("editing the note clears the stale summary", rows("select ai_summary from records where id='A-5'") == [(None,)])


print("-- Live-model switch (mocked: no network, no real key)")
import os, triage as T
for k in ("ANTHROPIC_API_KEY","OPENAI_API_KEY","GROQ_API_KEY","GEMINI_API_KEY","TRIAGE_PROVIDER","TRIAGE_MODEL"):
    os.environ.pop(k, None)
check("no key -> local stand-in", T.triage("Needs a receipt.")["engine"] == "local stand-in" and T.configured_provider() is None)
calls = []
GOOD = '{"category": "Complaint", "priority": "High", "reply": "We are sorry and will call you today."}'
def fake_post(url, headers, body):
    calls.append((url, headers, body))
    if "anthropic" in url: return {"content": [{"text": GOOD}]}
    if "generativelanguage" in url: return {"candidates": [{"content": {"parts": [{"text": "```json\n" + GOOD + "\n```"}]}}]}
    return {"choices": [{"message": {"content": GOOD}}]}
T._post_json = fake_post
SECRET = "test-key-123"
for prov, env, host in [("anthropic","ANTHROPIC_API_KEY","api.anthropic.com"),("openai","OPENAI_API_KEY","api.openai.com"),
                        ("groq","GROQ_API_KEY","api.groq.com"),("gemini","GEMINI_API_KEY","generativelanguage.googleapis.com")]:
    for k in ("ANTHROPIC_API_KEY","OPENAI_API_KEY","GROQ_API_KEY","GEMINI_API_KEY"): os.environ.pop(k, None)
    os.environ[env] = SECRET; calls.clear()
    r = T.triage("Customer 408 A-2CVZQW waited ages")
    url, hdr, body = calls[0]
    check(f"{prov}: key present -> live engine used, host {host}", r["engine"].startswith(prov) and host in url and r["category"] == "Complaint")
    check(f"{prov}: key only in a header, never in URL or body", SECRET in json.dumps(hdr) and SECRET not in url and SECRET not in json.dumps(body))
os.environ.pop("GEMINI_API_KEY", None)
os.environ["ANTHROPIC_API_KEY"] = SECRET; os.environ["GROQ_API_KEY"] = SECRET
check("TRIAGE_PROVIDER picks groq over anthropic", (os.environ.__setitem__("TRIAGE_PROVIDER","groq"), T.configured_provider()[0])[1] == "groq")
check("TRIAGE_PROVIDER=local forces the stand-in", (os.environ.__setitem__("TRIAGE_PROVIDER","local"), T.triage("x")["engine"])[1] == "local stand-in")
os.environ.pop("TRIAGE_PROVIDER"); os.environ.pop("GROQ_API_KEY")
def boom(*a): raise TimeoutError()
T._post_json = boom
check("provider timeout -> falls back to local", T.triage("Needs a receipt.")["engine"] == "local stand-in")
for bad in ['not json at all', '{"category": "Hacked", "priority": "High", "reply": "x."}',
            '{"category": "Complaint", "priority": "Urgent!!", "reply": "x."}',
            '{"category": "Complaint", "priority": "High", "reply": "One. Two. Three."}']:
    T._post_json = lambda u, h, b, bad=bad: {"content": [{"text": bad}]}
    check(f"bad model output rejected -> local: {bad[:28]}", T.triage("Needs a receipt.")["engine"] == "local stand-in")
T._post_json = fake_post
r = post(sa, "/records/A-3/triage")
saved3 = rows("select ai_summary from records where id='A-3'")[0][0]
h3 = sa.get("/records/A-3").text
check("live answer saved with Engine line and shown with live badge", "Engine: anthropic" in saved3 and "Live model: anthropic" in h3)
check("API key never appears in saved data or the page", SECRET not in saved3 and SECRET not in h3)
check("model saw only the note, not customer or code", "Customer 609" not in json.dumps(calls[-1][2]) and "A-XYEHGU" not in json.dumps(calls[-1][2]))
check("old 3-line summaries still parse", T.parse_summary("Category: Complaint\nPriority: High\nReply: Sorry.")["engine"] == "local stand-in")
os.environ.pop("ANTHROPIC_API_KEY")

check("logout clears session", oa.get("/logout").status_code == 303 and oa.get("/queue").status_code == 303)
check("real tenants.db untouched by tests", REAL_BEFORE == hashlib.sha256(REAL.read_bytes()).hexdigest())
print("\nALL PASSED" if not fails else f"\n{len(fails)} FAILED: {fails}")
raise SystemExit(bool(fails))
