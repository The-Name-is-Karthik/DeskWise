"""Run 10 hand-labelled inquiry notes through the SAME triage() that Screen 3 uses.
Writes ai_test_set.csv. Expected answers were written by hand, not by the function.
match_status is MATCH when category AND priority agree and the reply is one non-empty sentence."""
import csv
from pathlib import Path

from triage import triage

# (case_id, input_note, expected "Category | Priority")
CASES = [
    ("T01", "Needs a receipt.",                                   "Billing/Receipt | Low"),      # A-2
    ("T02", "Asked about opening hours.",                         "Pricing/Hours | Low"),        # A-1
    ("T03", "Wants a price list.",                                "Pricing/Hours | Low"),        # A-4
    ("T04", "Asked to move the appointment.",                     "Schedule Change | Medium"),   # A-9
    ("T05", "Wants to cancel next week.",                         "Schedule Change | Medium"),   # B-10
    ("T06", "Complained about waiting time.",                     "Complaint | High"),           # B-12
    ("T07", "URGENT: I was charged twice and the manager was rude. Call me today!", "Complaint | High"),  # urgent complaint
    ("T08", "Need to cancel my booking tomorrow morning, sorry for the short notice.", "Schedule Change | High"),  # urgent cancel
    ("T09", "Hi, just checking in.",                              "General Inquiry | Low"),      # ambiguous
    ("T10", "Please send my receipt and also move my appointment to Friday.", "Schedule Change | Medium"),  # mixed: needs a person
]


def one_sentence(text):
    return bool(text) and text.strip().endswith(".") and text.count(". ") == 0 and text.count(".") == 1


def main():
    out = Path(__file__).with_name("ai_test_set.csv")
    matches = 0
    engines = set()
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["case_id", "input_note", "expected_answer", "actual_answer", "match_status"])
        for case_id, note, expected in CASES:
            r = triage(note)
            engines.add(r["engine"])
            got = f"{r['category']} | {r['priority']}"
            ok = got == expected and one_sentence(r["reply"])
            matches += ok
            w.writerow([case_id, note, expected, f"{got} | {r['reply']}", "MATCH" if ok else "MISMATCH"])
    print(f"{matches}/{len(CASES)} match -> {out.name} (engine: {', '.join(sorted(engines))})")


if __name__ == "__main__":
    main()
