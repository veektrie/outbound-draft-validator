"""Small validator: block agent drafts that invent facts.

Dummy-data build for a LinkedIn content post. It checks a structured
agent draft against one source row, the way a Clay row would feed a
drafting agent. No client data, no production claim.
"""
import json
import re
import sys
from pathlib import Path

PRICE_TERMS = ["$", "price", "teardown", "audit fee", "per month", "cost", "fee"]


def norm(value):
    return re.sub(r"\s+", " ", str(value).strip().lower())


def validate(row, draft):
    reasons = []
    claims = draft.get("claims", {})
    text = draft.get("text", "")

    if not text.strip():
        reasons.append("draft text is empty, fail closed")
    checks = []
    for field in ["company", "domain", "signal_type", "signal_date", "person_name", "person_title"]:
        if field not in row or row[field] in (None, ""):
            reasons.append(f"source row missing {field}, fail closed")
        else:
            checks.append((field, row[field]))
    for field, expected in checks:
        claimed = claims.get(field)
        if claimed is None:
            reasons.append(f"{field} missing from draft claims, fail closed")
        elif norm(claimed) != norm(expected):
            reasons.append(
                f"{field} mismatch: draft says {claimed!r}, source row says {expected!r}"
            )

    if row.get("company") and norm(row["company"]) not in norm(text):
        reasons.append("company name in source row is not present in draft text")
    if row.get("person_name") and norm(row["person_name"].split()[0]) not in norm(text):
        reasons.append("person first name in source row is not present in draft text")
    allowed = {str(n) for n in row.get("allowed_numbers", [])}
    scan_text = text.replace(str(row.get("signal_date", "")), " ")
    found = set(re.findall(r"\d+(?:\.\d+)?", scan_text))
    unsupported = sorted(found - allowed)
    if unsupported:
        reasons.append(
            "unsupported number(s) in draft text: " + ", ".join(unsupported)
        )
    number_words = {"one":1,"two":2,"three":3,"four":4,"five":5,"six":6,"seven":7,"eight":8,"nine":9,"ten":10,"hundred":100,"thousand":1000,"million":1000000}
    allowed_ints = {int(float(n)) for n in allowed}
    word_hits = sorted({w for w in re.findall(r"[a-z]+", norm(text)) if w in number_words and number_words[w] not in allowed_ints})
    if word_hits:
        reasons.append("unsupported number word(s) in draft text: " + ", ".join(word_hits))

    if re.search(r"verified (email|address)|email is verified", norm(text)) and not row.get("email_verified"):
        reasons.append("draft claims a verified email, source row says not verified")

    if not row.get("price_terms_allowed"):
        hits = [t for t in PRICE_TERMS if t in norm(text)]
        if hits:
            reasons.append(
                "price or teardown term not allowed by source row: " + ", ".join(hits)
            )

    return {"id": draft["id"], "status": "PASS" if not reasons else "FAIL", "reasons": reasons}


def main():
    base = Path(__file__).parent
    rows = {r["row_id"]: r for r in json.loads((base / "dummy_rows.json").read_text())}
    drafts = json.loads((base / "dummy_drafts.json").read_text())
    print("Validator run on dummy data only. No real company, person, or client data.")
    any_fail = False
    for draft in drafts:
        result = validate(rows[draft["row_id"]], draft)
        any_fail = any_fail or result["status"] == "FAIL"
        print(f"\n{result['id']}: {result['status']}")
        if result["reasons"]:
            for reason in result["reasons"]:
                print(f"  - {reason}")
        else:
            print("  - all checked facts match the source row")
    print("\nExit code: 1 if any draft fails, so a send step can stop on FAIL.")
    return 1 if any_fail else 0


if __name__ == "__main__":
    sys.exit(main())
