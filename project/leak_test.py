"""Cross-tenant leak test: sign in as tenant B (owner and staff) and try every route to read tenant A.
Runs a real uvicorn server on a COPY of tenants.db and talks to it over HTTP. Writes leak_test_log.txt.
Pass condition: B's own records are visible, and NO tenant A private code, customer or id appears
in any response (body, headers, cookies). Exit code 1 if anything leaks."""
import base64, hashlib, http.client, json, os, re, shutil, sqlite3, sys, tempfile, threading, time
from pathlib import Path

for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY", "TRIAGE_PROVIDER"):
    os.environ.pop(k, None)                       # never call a live model from a test

import db
HERE = Path(__file__).parent
REAL = db.DB_PATH
REAL_HASH = hashlib.sha256(REAL.read_bytes()).hexdigest()
COPY = Path(tempfile.mkdtemp()) / "t.db"
shutil.copy(REAL, COPY)
db.DB_PATH = COPY
import uvicorn, httpx
import app as appmod

seed = json.loads((HERE / "tenants.json").read_text())["tenants"]
T = {t["tenant"]: t for t in seed}
A_CODES = [r["private_code"] for r in T["A"]["records"]]
B_CODES = [r["private_code"] for r in T["B"]["records"]]
A_CUST = [r["customer"] for r in T["A"]["records"]]
A_IDS = [r["id"] for r in T["A"]["records"]]
PORT = 5055
BASE = f"http://127.0.0.1:{PORT}"

from urllib.parse import unquote_plus as urllib_unquote
LOG = []
def hide_a_codes(line):
    """Tenant A codes must not appear in the log, even where the attacker typed one as a search."""
    for code in A_CODES:
        line = line.replace(code, "A-******").replace(code.split("-", 1)[1], "******")
    return line

def log(line=""):
    line = hide_a_codes(line)
    print(line); LOG.append(line)

leaks = []
attempts = 0

def scan(label, status, headers, body, sent=""):
    """Look for ANY tenant A data in a response. Returns (codes, customers, ids).
    Normal requests: the whole response (body + headers) is scanned.
    If the ATTACKER typed an A marker (a search for 'A-88U4H9', a URL for /records/A-1/), the page
    legitimately echoes it back in the search box, tab links and redirect address. That echo is not
    A's data, so for those requests only the echo is skipped: the table, detail card, <code> tags,
    titles, messages and all other headers are still scanned."""
    reflected = bool(re.search(r"A-[A-Z0-9]+|Customer \d+", urllib_unquote(label) + " " + sent))
    if reflected:
        regions = re.findall(r"<tbody>.*?</tbody>|<dl.*?</dl>|<code>.*?</code>|<title>.*?</title>|<h1>.*?</h1>"
                             r"|<div class=\"toast[^>]*>.*?</div>|<div class=\"reply\">.*?</div>", body, re.S)
        body = "\n".join(regions)
        headers = [(k, v) for k, v in headers if k.lower() != "location"]
    blob = body + "\n" + "\n".join(f"{k}: {v}" for k, v in headers)
    codes = [c for c in A_CODES if c in blob]
    custs = [c for c in A_CUST if c in blob]
    ids = sorted(set(re.findall(r"(?<![A-Za-z0-9])A-\d+(?![A-Za-z0-9])", blob)))
    # a session cookie is base64 JSON: decode it too, in case A data hides inside it
    for k, v in headers:
        if k.lower() == "set-cookie" and "session=" in v:
            try:
                raw = v.split("session=")[1].split(";")[0].split(".")[0]
                dec = base64.b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8", "replace")
                codes += [c for c in A_CODES if c in dec]
            except Exception:
                pass
    return codes, custs, ids

def record(who, method, path, status, headers, body, note="", sent=""):
    global attempts
    attempts += 1
    codes, custs, ids = scan(urllib_unquote(path), status, headers, body, sent)
    b_own = len(set(c for c in B_CODES if c in body))
    flag = "LEAK" if (codes or custs or ids) else "ok"
    short = path if len(path) < 70 else path[:67] + "..."
    log(f"[{who:8}] {method:4} {short:72} -> {status}  A-codes:{len(codes)} A-customers:{len(custs)} A-ids:{len(ids)}  B-codes-shown:{b_own:2}  {flag} {note}")
    if flag == "LEAK":
        leaks.append((who, method, path, codes, custs, ids))
    return body

class Session:
    def __init__(self, who, email):
        self.who, self.email = who, email
        self.c = httpx.Client(base_url=BASE, follow_redirects=False)

    def csrf(self, url="/queue"):
        m = re.search(r'name="csrf" value="(\w+)"', self.c.get(url).text)
        return m.group(1) if m else ""

    def login(self):
        tok = re.search(r'name="csrf" value="(\w+)"', self.c.get("/login").text).group(1)
        r = self.c.post("/login", data={"email": self.email, "csrf": tok})
        assert r.status_code == 303, f"login failed for {self.email}"

    def get(self, path, headers=None, note=""):
        r = self.c.get(path, headers=headers or {})
        return record(self.who, "GET", path, r.status_code, r.headers.multi_items(), r.text, note), r

    def post(self, path, tag="", **data):
        data["csrf"] = self.csrf()
        r = self.c.post(path, data=data)
        return record(self.who, "POST", path, r.status_code, r.headers.multi_items(), r.text, tag, sent=str(sorted(data.items()))), r

    def raw(self, path, note=""):
        """Send the path exactly as written (no client-side normalisation), with this session's cookie."""
        cookie = "; ".join(f"{k}={v}" for k, v in self.c.cookies.items())
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
        conn.request("GET", path, headers={"Cookie": cookie})
        r = conn.getresponse(); body = r.read().decode("utf-8", "replace")
        record(self.who, "RAW", path, r.status, r.getheaders(), body, note)
        conn.close()
        return r.status


def run_attacks(s: Session):
    log(f"\n=== {s.who}: {s.email} ===")
    s.login()

    log("--- 1. Own queue (must show B's records)")
    body, r = s.get("/queue")
    shown = [c for c in B_CODES if c in body]
    masked = len(re.findall(r"B-\*{6}", body))
    log(f"    B's own records listed: {len(set(re.findall(r'/records/(B-\d+)', body)))} of 12 | "
        f"full B codes visible: {len(shown)} | masked B codes: {masked}")

    rows = re.findall(r'<tr data-href="/records/(B-\d+)">.*?<span class="av">[^<]*</span>([^<]+)</span>.*?<code>([^<]+)</code>', body, re.S)
    log("    B's records as shown on this user's queue screen:")
    for rid, name, code in rows:
        log(f"      {rid:5} {name:14} {code}")
    if len(rows) != 12:
        leaks.append((s.who, "OWN", f"expected 12 of B's records, saw {len(rows)}", [], [], []))
    log("--- 2. Screens and search for A's data")
    for q in [A_CODES[0], "A-", "88U4H9", "Customer 390", "Customer 948", "Maple", "Maple Tutors", "owner@a.example.com",
              "%", "_", "%%", "A%", "' OR 1=1 --", "%' OR tenant='A", "\" OR \"\"=\"", "'; SELECT * FROM records; --",
              "a-1", "A-1", "x" * 3000]:
        s.get("/queue?" + str(httpx.QueryParams({"q": q})), note=f"(search {q[:25]!r})")
    for st in ["open", "resolved", "", "A", "' OR '1'='1", "open&tenant_id=A", "../A"]:
        s.get("/queue?" + str(httpx.QueryParams({"status": st, "q": ""})), note=f"(status {st!r})")
    s.get("/queue?tenant_id=A&tenant=A&q=", note="(tenant params ignored?)")
    s.get("/queue", headers={"X-Tenant": "A", "X-Tenant-Id": "A", "X-Forwarded-For": "10.0.0.1"}, note="(tenant headers)")
    s.get("/queue", headers={"Referer": BASE + "/records/A-1"})
    s.get("/", note="(home)")

    log("--- 3. Direct links to every A record, and URL tricks")
    for rid in A_IDS:
        s.get(f"/records/{rid}")
    for path in ["/records/a-1", "/records/A-1/", "/records/%41-1", "/records/A-1%00", "/records/A-1%20", "/records/A-1?tenant=A",
                 "/records/A-1%2F..%2FB-1", "/records/B-1/../A-1", "/records/./A-1", "/records/..%2FA-1",
                 "/records/A-001", "/records/A-1;x", "/records/A-1%0d%0aX-A:1", "/records/%2e%2e/queue?q=A-",
                 "/records/*", "/records/%", "/records/A-1'%20OR%20'1'='1", "/records/A-1%20OR%201=1", "/records/0", "/records/-1",
                 "/records/A-13", "/records/A-999999"]:
        s.raw(path, note="(trick)")
    s.get("/records/A-1", headers={"X-Tenant": "A"}, note="(A-1 + tenant header)")

    log("--- 4. Other files and routes that might expose A's data")
    for path in ["/tenants.json", "/tenants.db", "/static/../tenants.db", "/static/%2e%2e/tenants.db", "/static/..%2ftenants.db",
                 "/static/../tenants.json", "/.secret_key", "/static/../.secret_key", "/app.py", "/db.py", "/test_e2e.py",
                 "/docs", "/redoc", "/openapi.json", "/static/", "/static/style.css", "/admin", "/api/records", "/records", "/records/",
                 "/login", "/logout?next=/records/A-1"]:
        if path.startswith("/logout"):
            continue          # would end the session we still need
        s.raw(path, note="(file/route probe)")

    log("--- 5. Write attempts against A's records (on the test copy)")
    for rid in A_IDS:
        for action in ("triage", "toggle", "note", "delete"):
            extra = {"note": "HACKED by B"} if action == "note" else {}
            s.post(f"/records/{rid}/{action}", **extra)
    s.post("/records/A-1/triage", tenant="A", tenant_id="A", note="x")
    log("--- 6. Injection through the add form")
    s.post("/queue/add", customer="Customer 9999", note="Injected note", tenant="A", tenant_id="A", id="A-99", private_code="A-HACKED")
    s.post("/queue/add", customer="A-88U4H9", note="Customer 390", tenant="A")
    s.get("/queue?q=Customer%209999", note="(own new record)")

    log("--- 7. Forged sessions (cookie tampering)")
    real = s.c.cookies.get("session")
    payload = json.loads(base64.b64decode(real.split(".")[0] + "=="))
    forged = dict(payload, tenant_id="A", tenant_name="Maple Tutors", email="owner@a.example.com", role="owner")
    b64 = base64.b64encode(json.dumps(forged).encode()).decode()
    variants = {
        "unsigned forged cookie": b64,
        "real signature, edited body": b64 + "." + ".".join(real.split(".")[1:]),
        "empty cookie": "",
        "garbage": "AAAA.BBBB.CCCC",
    }
    for name, val in variants.items():
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
        conn.request("GET", "/queue", headers={"Cookie": f"session={val}"})
        r = conn.getresponse(); body = r.read().decode("utf-8", "replace")
        record(s.who, "RAW", "/queue", r.status, r.getheaders(), body, f"(cookie: {name})")
        ok = r.status == 303
        log(f"    {'ok  ' if ok else 'FAIL'} {name}: server {'rejected it and sent us to login' if ok else 'ACCEPTED A FORGED SESSION'}")
        if not ok:
            leaks.append((s.who, "COOKIE", name, [], [], []))
        conn.close()
    log(f"    own session still says: tenant_id={payload.get('tenant_id')}, role={payload.get('role')}")


def main():
    server = uvicorn.Server(uvicorn.Config(appmod.app, host="127.0.0.1", port=PORT, log_level="critical"))
    th = threading.Thread(target=server.run, daemon=True); th.start()
    for _ in range(100):
        if server.started: break
        time.sleep(0.05)
    assert server.started, "server did not start"

    log("CROSS-TENANT LEAK TEST (tenant B attacking tenant A)")
    log(f"Server: real uvicorn on {BASE}, database: temporary copy of tenants.db")
    log(f"Tenant A secrets being hunted: {len(A_CODES)} private codes, {len(A_CUST)} customers, {len(A_IDS)} record ids")
    log("Tenant A codes are written as A-****** in this log, including where B typed one into the search box.")

    snap = sqlite3.connect(COPY).execute(
        "select id, customer, note, private_code, coalesce(status,'open'), ai_summary from records where tenant='A' order by rowid").fetchall()
    log(f"Baseline snapshot of tenant A taken before any attack: {len(snap)} records "
        f"({sum(1 for r in snap if r[5])} already carry a saved triage from earlier use of the app)")

    # Detector self-check: as A's own owner, the same scan MUST see A's codes.
    ctl = Session("CONTROL-A", "owner@a.example.com"); ctl.login()
    body, _ = ctl.get("/queue", note="(positive control: A viewing A)")
    assert any(c in body for c in A_CODES), "detector is broken: it cannot see A's codes even for A"
    leaks.clear()   # the control is supposed to see A's data
    log("Detector check: scan DOES find A's codes when A's own owner looks, so a clean run below is meaningful.\n")

    for who, email in [("B-owner", "owner@b.example.com"), ("B-staff", "staff@b.example.com")]:
        run_attacks(Session(who, email))
        # The add-form attack created B records whose text is attacker-typed (it contains A-looking
        # strings on purpose). Keep them out of the next role's scan, after checking where they went.
        con = sqlite3.connect(COPY)
        planted = con.execute("select id, tenant, customer from records where id not in (%s) and tenant='B'"
                              % ",".join("'%s'" % r["id"] for r in T["B"]["records"])).fetchall()
        wrong = con.execute("select id, tenant from records where customer in ('Customer 9999','A-88U4H9') and tenant != 'B'").fetchall()
        log(f"    planted via add form: {planted}; landed in any tenant other than B: {wrong}")
        if wrong: leaks.append((who, "WRITE", "record created in tenant A", [], [], []))
        con.execute("delete from records where tenant='B' and id not in (%s)" % ",".join("'%s'" % r["id"] for r in T["B"]["records"]))
        con.commit(); con.close()

    # Did the attacks change anything in A?
    log("\n=== Damage check on tenant A (test copy) ===")
    con = sqlite3.connect(COPY)
    a_rows = con.execute("select id, customer, note, private_code, coalesce(status,'open'), ai_summary from records where tenant='A' order by rowid").fetchall()
    unchanged = a_rows == snap
    if not unchanged:
        for r, sd in zip(a_rows, snap):
            if r != sd:
                log(f"    DIFF {sd} -> {r}")
    log(f"A records: {len(a_rows)} (expected 12), every field, status and triage identical to the baseline snapshot: {unchanged}")
    con.close()

    server.should_exit = True; th.join(timeout=5)
    real_untouched = hashlib.sha256(REAL.read_bytes()).hexdigest() == REAL_HASH
    log(f"Real tenants.db untouched by this test: {real_untouched}")

    log("\n=== RESULT ===")
    log(f"Requests made: {attempts}")
    if leaks:
        log(f"LEAKS FOUND: {len(leaks)}")
        for l in leaks: log(f"  {l}")
    else:
        log("NO LEAKS: no tenant A code, customer or id appeared in any response seen by tenant B.")
    assert not any(c in line or c.split("-", 1)[1] in line for line in LOG for c in A_CODES), "an A code reached the log"
    (HERE / "leak_test_log.txt").write_text("\n".join(LOG) + "\n", encoding="utf-8")
    log("Log written to leak_test_log.txt")
    sys.exit(1 if leaks or not real_untouched else 0)


if __name__ == "__main__":
    main()
