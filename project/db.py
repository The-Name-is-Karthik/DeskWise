"""All SQL lives here. Every records function requires the session tenant."""
import secrets
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).with_name("tenants.db")


def connect():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def migrate():
    """Add the planned status / ai_summary columns if they are missing."""
    with connect() as con:
        cols = {r["name"] for r in con.execute("PRAGMA table_info(records)")}
        if "status" not in cols:
            con.execute("ALTER TABLE records ADD COLUMN status TEXT DEFAULT 'open'")
        if "ai_summary" not in cols:
            con.execute("ALTER TABLE records ADD COLUMN ai_summary TEXT")


def get_user(email):
    """Only query that runs before a session exists."""
    with connect() as con:
        return con.execute(
            "SELECT u.email, u.tenant, u.role, t.name AS tenant_name "
            "FROM users u JOIN tenants t ON t.tenant = u.tenant WHERE u.email = :email",
            {"email": email},
        ).fetchone()


def list_users():
    with connect() as con:
        return con.execute("SELECT u.email, u.role, t.name AS tenant_name FROM users u "
            "JOIN tenants t ON t.tenant = u.tenant ORDER BY u.email").fetchall()


def list_records(tenant, q="", status=""):
    sql = "SELECT * FROM records WHERE tenant = :tenant"
    args = {"tenant": tenant}
    if q:
        sql += " AND (customer LIKE :q OR note LIKE :q)"
        args["q"] = f"%{q}%"
    if status in ("open", "resolved"):
        sql += " AND status = :status"
        args["status"] = status
    with connect() as con:
        return con.execute(sql + " ORDER BY rowid", args).fetchall()


def get_record(tenant, rec_id):
    with connect() as con:
        return con.execute(
            "SELECT * FROM records WHERE id = :id AND tenant = :tenant",
            {"id": rec_id, "tenant": tenant},
        ).fetchone()


def set_status(tenant, rec_id, status):
    with connect() as con:
        cur = con.execute(
            "UPDATE records SET status = :s WHERE id = :id AND tenant = :tenant",
            {"s": status, "id": rec_id, "tenant": tenant},
        )
        return cur.rowcount


def delete_record(tenant, rec_id):
    with connect() as con:
        cur = con.execute(
            "DELETE FROM records WHERE id = :id AND tenant = :tenant",
            {"id": rec_id, "tenant": tenant},
        )
        return cur.rowcount


def counts(tenant):
    """Owner summary bar: total / open / resolved for this tenant only."""
    with connect() as con:
        rows = con.execute(
            "SELECT COALESCE(status,'open') AS s, COUNT(*) AS n FROM records "
            "WHERE tenant = :tenant GROUP BY s", {"tenant": tenant}).fetchall()
    c = {"open": 0, "resolved": 0}
    c.update({r["s"]: r["n"] for r in rows})
    c["total"] = c["open"] + c["resolved"]
    return c


def add_record(tenant, customer, note):
    """Insert a new open inquiry for the session tenant. Returns the new id."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    with connect() as con:
        used = [r["id"] for r in con.execute(
            "SELECT id FROM records WHERE tenant = :tenant", {"tenant": tenant})]
        nums = [int(i.rsplit("-", 1)[1]) for i in used if i.rsplit("-", 1)[-1].isdigit()]
        new_id = f"{tenant}-{max(nums, default=0) + 1}"
        code = f"{tenant}-" + "".join(secrets.choice(alphabet) for _ in range(6))
        con.execute(
            "INSERT INTO records(id, tenant, customer, note, private_code, status) "
            "VALUES (:id, :tenant, :customer, :note, :code, 'open')",
            {"id": new_id, "tenant": tenant, "customer": customer, "note": note, "code": code})
    return new_id


def update_note(tenant, rec_id, note):
    with connect() as con:
        cur = con.execute(
            "UPDATE records SET note = :note, ai_summary = NULL WHERE id = :id AND tenant = :tenant",
            {"note": note, "id": rec_id, "tenant": tenant})
        return cur.rowcount


def save_ai_summary(tenant, rec_id, summary):
    with connect() as con:
        cur = con.execute(
            "UPDATE records SET ai_summary = :s WHERE id = :id AND tenant = :tenant",
            {"s": summary, "id": rec_id, "tenant": tenant})
        return cur.rowcount
