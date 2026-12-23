# DESIGN NOTES - use these headings exactly

## 1. Discovery

**Who are the users?**
Small service businesses that talk to a few hundred customers and have no IT person. The data shows two such tenants: Maple Tutors (A, a tutoring business) and Northwind Cafe (B, a cafe). Each has two kinds of user:
- **Owner**: sees everything for their business, reviews patterns, decides policy.
- **Staff**: logs and answers customer notes day to day.

**What the data tells us about the work**
Each tenant holds 12 customer notes. Across all 24, the same few requests repeat:

| Request type | Count | Needs a human decision? |
|---|---|---|
| Needs a receipt | 7 | No, routine |
| Asked about opening hours | 5 | No, routine |
| Wants a price list | 4 | No, routine |
| Asked to move the appointment | 4 | Yes |
| Wants to cancel next week | 2 | Yes |
| Complained about waiting time | 2 | Yes |

16 of 24 notes (about two thirds) are routine questions with a fixed answer. The other 8 need a person. Every record also carries a `private_code`, which is the sensitive field: it must never reach another business.

**The one problem**
Staff spend their time sorting and answering the same few customer requests by hand, and the few that really need a person (cancellations, complaints, rescheduling) get buried among them. A shared tool could fix this, but only if one business can never see another business's customers or private codes.

**Why this beats the alternatives (free sources only)**

| Free alternative | Where it falls short |
|---|---|
| Paper, phone notes or a WhatsApp chat | No search, no categories, nothing shared between owner and staff, and notes get lost. |
| One shared Google Sheet per business | Works for a single business, but nothing sorts or flags urgent notes. Access is by sharing a link, so one wrong share exposes private codes. |
| Free tiers of general tools (Notion, Airtable, free helpdesk or CRM plans) | Built for one team, not many separate customers. They need setup, and the free tier is where the limits on users, records and automation usually bite. |
| Generic free AI chat | It can draft a reply, but it has no stored records and no login. Pasting customer data into it is exactly the leak we want to avoid. |

Our edge is narrow on purpose: a ready-made inbox for these exact six request types, separate logins for owner and staff, hard separation between businesses, and a small AI step that triages each note and drafts the routine reply for a person to approve.

## 2. Name and brand
- **Product name:** **Deskwise**, a multi-tenant front-desk portal for small businesses.
- **Colour 1, Deep Teal `#0F5C63`:** top bar, primary buttons, links, selected row. White text sits on it.
- **Colour 2, Amber `#F2A33A`:** the "open" status badge, the AI Triage Assistant panel border and button, and focus rings. Use dark text on it, never white.
- **Tone of voice:** Plain, calm and brief, like a helpful colleague at the front desk.

## 3. Architecture
Build plan for three screens over the existing `tenants.db`. Written from the files as they are: the DB has 2 tenants, 4 users and 24 records.

**Stack:** FastAPI with Jinja templates and one stylesheet (`static/style.css`), SQLite through `db.py`, signed-cookie sessions. Run with `python3 app.py` (port 5000).

### Build status (checked on 2026-12-11)
| Part | Status | How it was checked |
|---|---|---|
| Login with owner and staff roles | Built. Session holds `{email, tenant_id, role}`. | `test_e2e.py` |
| Screen 1: Login & Role Selector | Built | `test_e2e.py`, looked at in the browser pane |
| Screen 2: Request Queue & Search | Built: search, status tabs, add inquiry, owner summary bar, resolve and delete | `test_e2e.py` |
| Screen 3: Record Detail & AI Triage | Built: full record, owner edit note, Run AI Triage | `test_e2e.py` |
| Tenant separation | Built in `db.py`: every `records` query carries the session tenant | `leak_test.py`: 287 requests as tenant B, no A data seen |
| AI triage, local stand-in | Built, default mode | `run_ai_test_set.py`: 10 of 10 match |
| AI triage, live Claude / OpenAI / Groq / Gemini | Built behind environment keys, local fallback | Mocked responses only, no real call yet |
| Cost per use | Filled in section 5 from the Anthropic pricing page (2026-12-11) | Estimate, not measured |
| Test scripts | `test_e2e.py` (71 checks, all pass), `run_ai_test_set.py`, `leak_test.py` | Re-run together on 2026-12-11, all pass |
| Screenshots `screen_1.png`, `screen_2.png`, `screen_3.png` | Not captured yet | To do by hand |

Files: `app.py`, `db.py`, `triage.py`, `templates/`, `static/`, `README.md`, `ai_test_set.csv`, `leak_test_log.txt`.

### 3.1 Screens
**Screen 1: Login & Role Selector** (`/login`)
- Layout: split screen. The left panel is teal with the Deskwise name and three one-line promises. The right panel is a sign-in card with a "Workspace and role" dropdown, an email field, a "Sign in" button and four quick-fill buttons for the demo emails.
- Input: email only. The role is **read from the `users` table**, never chosen by the visitor. Signing in stores `{email, tenant_id, role}` in the session and goes to Screen 2, whose header shows the business name and role badge.
- Unknown email: "We don't recognise that email." No hint about which tenants exist.
- Owner and staff see the same screen.

**Screen 2: Tenant Request Queue & Search** (`/queue`)
- Layout: top bar (business name, email, role badge, Log out), search box, status tabs (All / Open / Resolved), table of the logged-in tenant's records, and an "Add a customer inquiry" form.
- Columns: id, customer, note, status pill, private code (masked or shown, see 3.3), and for owners an Actions column.
- Search: case-insensitive match on `customer` and `note`, run inside the tenant filter.
- Row click opens Screen 3.
- Owner and staff see the same rows. Owners also get a Total / Open / Resolved summary bar and Resolve / Reopen and Delete buttons on each row. Both roles can add an inquiry, which is saved as an open record for their tenant with a generated private code.

**Screen 3: Record Detail & AI Triage Assistant** (`/records/<id>`)
- Layout: left card shows id, customer, note, status and private code. Right card is the amber-bordered AI Triage Assistant, labelled "AI Triage Assistant (Local Stand-In Mode - No External API Key Required)".
- Buttons: **Run AI Triage** (both roles), and for owners only **Mark resolved / Reopen**, **Delete** (with a confirm dialog) and **Save note**.
- A record id from another tenant returns "Not found", the same message as a missing id.

### 3.2 Data tables
The existing columns are kept exactly. The foreign key is called `tenant`, as in the DB, not `tenant_id`. Two columns are new: `status` and `ai_summary`.

```sql
CREATE TABLE tenants(tenant TEXT PRIMARY KEY, name TEXT);
CREATE TABLE users(email TEXT PRIMARY KEY, tenant TEXT REFERENCES tenants(tenant),
                   role TEXT CHECK(role IN ('owner','staff')));
CREATE TABLE records(id TEXT PRIMARY KEY, tenant TEXT REFERENCES tenants(tenant),
                     customer TEXT, note TEXT, private_code TEXT,
                     status TEXT DEFAULT 'open' CHECK(status IN ('open','resolved')),  -- NEW
                     ai_summary TEXT);                                                  -- NEW, NULL until triage runs
```
Migration: `ALTER TABLE records ADD COLUMN status ...` and `ADD COLUMN ai_summary TEXT`. Existing rows start as `open` with no summary. `tenants.json` stays the seed file only.

### 3.3 Login and roles
- **Session:** a signed server-side cookie holding `{email, tenant, role}`, set once at login from the matching `users` row. The browser never sends tenant or role, so they cannot be edited.
- **Tenant rule:** every query on `records` adds `WHERE tenant = :session.tenant`. Writes (resolve, delete, save summary) filter on `id` **and** `tenant`.
- **There is no password in the data.** Login by email is demo-grade only (see section 6).

| Action | Owner | Staff |
|---|---|---|
| View queue, search, open record | Yes | Yes |
| `private_code` | Full (`A-88U4H9`) | Masked: prefix only (`A-******`), masked on the server |
| Run AI triage | Yes | Yes |
| Mark resolved / reopen, edit note | Yes | No (403) |
| Add a customer inquiry | Yes | Yes |
| Owner summary bar (total / open / resolved) | Yes | No |
| Delete record | Yes (confirm) | No (button hidden, request returns 403) |
| Any other tenant's data | Never | Never |

### 3.4 The AI feature (AI Triage Assistant)
Built as a local stand-in. Section 5 has the full description, the rules, the production mapping and the test set. In short:
- **What it does:** takes one record's `note` and returns a category (Billing/Receipt, Schedule Change, Pricing/Hours, Complaint or General Inquiry), a priority (Low, Medium or High) and a one-sentence reply. A person reads the reply before anything goes out.
- **Zero-cost mode:** a rule-based function, `triage(note)` in `triage.py`, with no API key, no network and no paid calls. The panel says so on screen.
- **Input:** the `note` text only. `customer` and `private_code` are never passed to it.
- **Output:** saved as four lines (`Category:`, `Priority:`, `Reply:`, `Engine:`) in `ai_summary`, and shown in the panel after a reload.
- **Rule:** the same input always gives the same output, which is what lets the 10-case test set work.

## 4. How data is kept separate
**The rule:** the tenant comes only from the server-side session, and every query on `records` carries it as a bound parameter. The browser never supplies it.

**The line (as built in `db.py`):**
```sql
WHERE tenant = :session_tenant
```
`:session_tenant` is filled from the signed session cookie set at login from the user's `users` row. It is never read from the URL, a form field or a header.

**How each query is limited**

| Query | Tenant limit |
|---|---|
| Queue list and search | `SELECT ... FROM records WHERE tenant = :session_tenant AND (customer LIKE :q OR note LIKE :q)`. The search terms sit inside the tenant filter, so a search can't widen it. |
| Open one record | `... WHERE id = :id AND tenant = :session_tenant`. An id from another tenant returns the same "Not found" as a missing id. |
| Resolve / reopen | `UPDATE records SET status = :s WHERE id = :id AND tenant = :session_tenant` |
| Save AI summary | `UPDATE records SET ai_summary = :t WHERE id = :id AND tenant = :session_tenant` |
| Delete (owner only) | `DELETE FROM records WHERE id = :id AND tenant = :session_tenant` |
| Login lookup | `SELECT tenant, role FROM users WHERE email = :email`, the only query that runs before a session exists. |

**How the rule is enforced**
1. **One data-access module.** All SQL on `records` lives in one file, and every function there takes the session tenant as a required argument. Screens and routes never write their own SQL.
2. **Parameters only.** Values are bound with `:name` placeholders, never joined into the SQL string. This blocks injection like `' OR 1=1 --`, which would otherwise cancel the tenant filter.
3. **Zero affected rows means "Not found".** An update or delete that touches 0 rows returns the same message, so a probe can't tell "wrong tenant" from "no such id".
4. **AI helper isolation.** The triage function receives only the `note` text, never `tenant`, `customer` or `private_code`.
5. **Masking happens on the server.** Staff never receive the full `private_code` in the response, so hiding it in the page is not what protects it.

**Leak test (`leak_test.py`, result in `leak_test_log.txt`).** It signs in as tenant B's owner and staff on a real server and tries to read tenant A through search (including wildcard and SQL-style input), all 12 A record links, URL tricks, file probes, forged cookies, and write attempts. Result: 287 requests, no A code, customer or id in any response, and A's data unchanged. A control run confirms the scan sees A's codes when A looks. When I deliberately removed the tenant filter from two queries, the same test reported 62 leaks, so it can fail.

**How it is proved (`test_e2e.py`)**
- Log in as `owner@a.example.com` and request `B-1`: expect "Not found".
- Search for a Northwind private code such as `B-GMNEB7` as tenant A: expect 0 results.
- Try to delete `B-1` as tenant A's owner: expect 0 rows affected, and tenant B still has 12 records.
- Tamper with a `tenant=B` field in the request or cookie: the cookie is signed, so it is rejected, and any form field is ignored.
- Count check: each tenant's queue always returns exactly its own rows (12 for A, 12 for B).

## 5. The AI layer

**What it does.** On Screen 3 (`/records/<id>`), the **Run AI Triage** button reads one record's inquiry note and returns:
1. **Category:** Billing/Receipt, Schedule Change, Pricing/Hours, Complaint or General Inquiry.
2. **Priority:** Low, Medium or High.
3. **Recommended reply:** one sentence for the front desk. A person reads it before anything is sent.

The result is saved to `records.ai_summary` (four lines: `Category:`, `Priority:`, `Reply:`, `Engine:`), so it is still there after a reload. Editing the note clears the saved summary, so a stale triage is never shown. Staff and owners can both run it. The record is fetched and updated with `WHERE id = :id AND tenant = :session_tenant`, so another tenant's id gives a 404. Only the `note` text goes into the function, never the customer name, `private_code` or tenant.

**Provider and mode: a local stand-in by default, with no external calls.** The panel is labelled **"AI Triage Assistant (Local Stand-In Mode - No External API Key Required)"**. The local engine is `triage_local(note)` and the entry point is `triage(note)`, both in `triage.py`. It is plain keyword rules, not a language model, so the same note always gives the same answer. No API key, token or secret is stored anywhere in the project. Live models are optional and described below.

How the rules work, in order (the first match wins):
- **Complaint:** words like *complain, rude, waited, charged twice, refund*. Priority High.
- **Schedule Change:** *cancel*, then *move / reschedule / appointment / booking*. Priority Medium.
- **Billing/Receipt:** *receipt, invoice, proof of payment*. Priority Low.
- **Pricing/Hours:** *price, cost, fee, opening hours*. Priority Low.
- **General Inquiry:** anything else. Priority Low.
- **Urgency words** (*urgent, asap, today, tomorrow, emergency*) raise the priority by one step, up to High.

Anything that needs a person outranks a routine question, so a note asking for both a receipt and a rescheduled appointment is a Schedule Change.

**Optional live model (built, off by default).** If an API key is set in the environment, `triage(note)` asks that provider instead of using the local rules. With no key it uses the local stand-in, so the default stays free and offline.

| Provider | Key variable | Default model (change with `TRIAGE_MODEL`) |
|---|---|---|
| Claude (Anthropic) | `ANTHROPIC_API_KEY` | `claude-haiku-5-5` |
| ChatGPT (OpenAI) | `OPENAI_API_KEY` | `gpt-4o-mini` |
| Groq | `GROQ_API_KEY` | `llama-3.1-8b-instant` |
| Gemini (Google) | `GEMINI_API_KEY` | `gemini-2.0-flash` |

- **Choosing:** the first key found is used, in the order above. `TRIAGE_PROVIDER=groq` (or another name) picks one explicitly, and `TRIAGE_PROVIDER=local` forces the stand-in even when keys exist.
- **Example:** `export GROQ_API_KEY=...` in the terminal, then `python3 app.py`. The key lives only in that shell session, never in a file, and there is no field in the app to type one in.
- **What is sent:** the note text and a fixed system prompt that lists the allowed categories and priorities. It tells the model to treat the note as untrusted data. Customer name, private code and tenant are never sent.
- **What is accepted back:** one JSON object. The category and priority must come from the allowed lists, and the reply must be one short sentence. Anything else is rejected.
- **Fallback:** a timeout (15 seconds), an HTTP error, a bad model name, a malformed answer or a rejected answer all fall back to the local rules. The warning in the server log names the provider and the error type only, never the key or the response.
- **Which engine answered:** every saved triage records an `Engine:` line. Screen 3 shows "Live model: <provider / model>" only when a live model answered. Otherwise it shows the local stand-in label.
- **Key handling:** the key goes in a request header, never in a URL, so it cannot appear in logs. The live call runs in a worker thread so a slow provider does not freeze the app.
- **Tested with mocked responses only.** The four request shapes follow each provider's public API as I know it, but no real call has been made, so the first run with a real key is the real test. The default model names may be out of date, so check each provider's current list.

**Estimated cost per use.** The local stand-in costs $0. A live Claude call is priced from Anthropic's public pricing page (https://platform.claude.com/docs/en/about-claude/pricing), read on **2026-12-11**. The model priced is **Claude Haiku 5.5** (`claude-haiku-5-5`), the one Anthropic lists for classification and routing. Its price for prompts up to 100,000 tokens is $0.10 per 1M input tokens and $0.50 per 1M output tokens. One triage is roughly:
- **Input:** about 120 tokens (the system prompt is about 107 by a 4-characters-per-token estimate, plus the customer note).
- **Output:** about 45 tokens (category, priority and a one-sentence reply as JSON).

```
Estimated Cost per Use =
    (Input Tokens / 1,000,000 x Input Price per 1M tokens)
  + (Output Tokens / 1,000,000 x Output Price per 1M tokens)

  = (120 / 1,000,000 x $0.10)  +  (45 / 1,000,000 x $0.50)
  = $0.000012 + $0.0000225
  = $0.0000345 per triage          (about 0.003 cents)

Price read on: 2026-12-11
Model priced:  Claude Haiku 5.5
```

| Volume | Cost at $0.0000345 per triage |
|---|---|
| 1 triage | $0.0000345 |
| 1,000 triages | $0.0345 (about 3.5 cents) |
| 100,000 triages | $3.45 |

- **Sensitivity:** Anthropic notes that Claude 4.7 and later models use a newer tokenizer that produces about 30% more tokens for the same text. At 156 input and 59 output tokens the cost is about $0.0000451, still well under a hundredth of a cent.
- **Not included:** other providers (OpenAI, Groq, Gemini) have their own prices, which I have not looked up. Caching and batch discounts are ignored, and so is the 1.1x multiplier for US-only inference.
- **Estimates, not measurements.** The token counts are estimates. Replace them with the real `usage` figures from an API response once you have run a live call, and re-read the pricing page, because prices change.

**The 10-case test set.** `run_ai_test_set.py` runs 10 notes through the same `triage()` that Screen 3 calls and writes `ai_test_set.csv` (columns `case_id, input_note, expected_answer, actual_answer, match_status`). Run it with `python3 run_ai_test_set.py`.
- **Cases:** six real notes from `tenants.json` (receipt, opening hours, price list, move appointment, cancel, waiting-time complaint) and four edge cases: an urgent complaint, an urgent cancellation, an ambiguous note ("Hi, just checking in.") and a mixed receipt-plus-reschedule note.
- **Expected answers** are labelled by hand as `Category | Priority`. `actual_answer` is `Category | Priority | Reply`.
- **MATCH** means category and priority agree with the expected answer and the reply is a single sentence.
- **Result:** 10 of 10 match with the local stand-in. If a key is set, the same script tests that live model instead and prints which engine ran.
- **Caveat:** the same person wrote the rules and the cases, so 10 of 10 shows the rules behave as designed. It does not show they will cope with real customer wording. A production model would need a larger test set of notes it has not seen.

## 6. Limits

### What is not built
- **Real authentication.** Login is by email only, with no password, so anyone who knows an address can sign in as that person. This is for local testing only. A real version needs passwords or a sign-in link, plus lockout after repeated failures.
- **A verified live model.** The Claude, OpenAI, Groq and Gemini switch is built but has only been tested with mocked responses. No real provider call has been made yet.
- **Sending replies.** The suggested reply is shown on screen only. Nothing is emailed or texted.
- **User and tenant management.** There is no screen to add a business, invite staff, change a role or reset access. The four users and two tenants come from the seed file.
- **Undo or history.** Delete is permanent. There is no audit log of who changed, resolved, deleted or triaged what.
- **Staff corrections.** Staff can add an inquiry but cannot edit or resolve one. Only owners can.
- **Scale features.** No pagination, sorting or export. It was tested with 12 records per tenant.
- **Production setup.** It runs on the development server over plain HTTP, with no HTTPS, backups or monitoring.
- **Not yet done:** a favicon, an accessibility audit, and any browser check beyond the built-in preview pane.

### What could break
- **Tenant separation depends on every query carrying the filter.** The rule `WHERE tenant = :session_tenant` is enforced in the app code, not by the database. A new query written without it would leak data. The tests cover the routes that exist today, not future ones.
- **Cookies cannot be revoked.** The session is a signed cookie. Logging out clears it in the browser, but a copied cookie stays valid until it expires (8 hours). Anyone with the `.secret_key` file could forge a session, so keep that file out of any shared folder or repository.
- **Staff see a hint of the code.** Masked codes still show the tenant prefix (`A-******`). Record ids (`A-1`, `A-2`...) are sequential and guessable. Another tenant's id is still refused, but guessable ids are one more reason the filter must never be skipped.
- **Two people adding at once.** New ids are the highest existing number plus one. Two simultaneous adds in the same tenant could pick the same id, and the second would fail with an error page.
- **SQLite is one file.** It copes with a few users, not many writers. Starting the app edits `tenants.db` once, to add the `status` and `ai_summary` columns, so keep a copy of the original.
- **If `.secret_key` is deleted,** a new one is made and everyone is signed out. If `tenants.db` is deleted, the app has no data.
- **AI mistakes are likely on real wording.**
  - Keywords miss typos and other languages. "Not rude at all" is still read as a complaint.
  - Words like "today" and "tomorrow" raise the priority, even in a harmless question such as "Are you open today?".
  - Replies are fixed templates, not written for the customer.
  - The 10-of-10 test result comes from cases written alongside the rules, so it proves the rules do what they say, not that they suit real customers.
- **Cost is unmeasured.** The 120 input and 45 output token figures are estimates, and the price was read on 2026-12-11 and may change.
- **A live model sends customer text to a third party.** The note leaves your machine when a key is set. Check the provider's data terms first, and note that all tenants share one key and one bill.
- **A person must read every AI reply.** The panel says so, but nothing in the app enforces it, because nothing is sent automatically.
