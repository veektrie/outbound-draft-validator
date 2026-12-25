"""Deterministic synthetic dataset generator for the draft validator.

All companies, people, domains, and signals are invented. Domains use the
.invalid TLD so nothing here can be mailed. The dataset exists to exercise
the gate at volume across industries, signal types, seniorities, account
tiers, and defect classes, with a label on every draft so detection can be
measured instead of asserted.

Run: python3 generate_dataset.py
Writes data/synthetic_rows.json, data/synthetic_drafts.json, and
data/dataset_manifest.json. Same seed, same dataset, every run.
"""

import copy
import json
import random
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

SEED = 20261225
ACCOUNT_COUNT = 1500
REFERENCE_DATE = date(2026, 12, 10)

INDUSTRIES = [
    "fintech payments", "B2B SaaS", "logistics software", "healthtech",
    "cybersecurity", "ecommerce infrastructure", "HR technology",
    "climate software",
]
REGIONS = ["United Kingdom", "United States", "Germany", "Nigeria", "Singapore"]
SIGNALS = [
    "hiring platform engineers",
    "funding round announced",
    "adopted hubspot for pipeline reporting",
    "new VP of Sales appointed",
    "expanding into European markets",
    "launched payments product for marketplaces",
    "compliance deadline approaching for reporting",
    "support ticket volume rising",
]
SENIORITIES = ["c_level", "vp", "director", "manager", "ic"]
TITLES = {
    "c_level": ["Chief Revenue Officer", "Chief Operating Officer", "Chief Executive Officer"],
    "vp": ["VP Sales", "VP Growth", "VP Marketing"],
    "director": ["Director of Revenue Operations", "Director of Growth", "Director of Sales"],
    "manager": ["Growth Manager", "Revenue Operations Manager", "Demand Generation Manager"],
    "ic": ["Growth Lead", "Account Executive", "Marketing Specialist"],
}
TIERS = ["enterprise", "mid_market", "smb"]
STACKS = [
    ["hubspot", "clay"], ["salesforce", "apollo"], ["hubspot", "smartlead"],
    ["salesforce", "salesloft"],
    ["pipedrive", "clay"], ["attio", "instantly"], ["hubspot", "segment"],
    ["salesforce", "marketo"], ["attio", "clay"], ["pipedrive", "apollo"],
]
TOOL_LABEL = {
    "hubspot": "HubSpot", "clay": "Clay", "salesforce": "Salesforce",
    "apollo": "Apollo", "smartlead": "Smartlead", "instantly": "Instantly",
    "salesloft": "Salesloft", "pipedrive": "Pipedrive", "attio": "Attio",
    "segment": "Segment", "marketo": "Marketo",
}
FIRST_NAMES = [
    "Maya", "Jordan", "Priya", "Tomas", "Aisha", "Liam", "Sofia", "Kenji",
    "Amara", "Felix", "Nadia", "Oscar", "Ines", "Ravi", "Clara", "Dante",
    "Yuki", "Marcus", "Lena", "Ibrahim", "Tara", "Hugo", "Mei", "Victor",
]
LAST_NAMES = [
    "Demo", "Sample", "Example", "Placeholder", "Fictional", "Invented",
    "Synthetic", "Mock", "Testcase", "Illustrative",
]
COMPANY_PREFIX = [
    "Northloop", "Ledgerly", "Brightstack", "Kitepay", "Fernway", "Octal",
    "Meridian", "Copperline", "Vantage", "Loomlytic", "Harbour", "Signalbay",
    "Quantia", "Fieldset", "Aurora", "Bracken", "Cobalt", "Driftwell",
    "Ember", "Fathom", "Granite", "Halcyon", "Ironwood", "Juniper",
    "Keystone", "Lantern", "Marble", "Nimbus", "Onyx", "Pinnacle",
    "Quartz", "Redwood", "Summit", "Tidal", "Umbra", "Vertex",
    "Willow", "Xenial", "Yieldly", "Zephyr",
]
COMPANY_SUFFIX = [
    "Systems", "Labs", "Works", "Cloud", "Pay", "Health", "Logistics",
    "Security", "Commerce", "People", "Climate", "Data", "Platform",
    "Networks", "Software", "Finance", "Growth", "Ops", "Stack", "Flow",
    "Bridge", "Point", "Scale", "Sense", "Shift", "Spark", "Track",
    "Vault", "Wave", "Grid",
]
IMPLICATIONS = [
    "That pattern usually means follow-up depends on memory while the signal sits in a spreadsheet.",
    "That pattern usually means reps work the account from memory while the signal sits in a spreadsheet.",
    "That pattern usually means ownership gets fuzzy while the signal sits in a spreadsheet.",
    "That pattern usually means the next step lives in chat threads instead of a record.",
]

# Defect catalogue: name -> expected gate status. Minor-only defects are
# labelled PASS on purpose. A gate that blocks a draft for flattery alone is
# burning rep time, and the label set should prove it does not.
DEFECTS = {
    "invented_number": "FAIL",
    "invented_signal_claim": "FAIL",
    "invented_event_prose": "FAIL",
    "price_unapproved": "FAIL",
    "proof_unapproved": "FAIL",
    "tool_not_in_stack": "FAIL",
    "competitor_unapproved": "FAIL",
    "unresolved_token": "FAIL",
    "token_value_mismatch": "FAIL",
    "greeting_mismatch": "FAIL",
    "no_signal_reference": "FAIL",
    "spam_copy": "FAIL",
    "fake_re_subject": "FAIL",
    "link_shortener": "FAIL",
    "unapproved_link": "FAIL",
    "too_many_links": "FAIL",
    "attachment_reference": "FAIL",
    "auth_fail": "FAIL",
    "mailbox_not_warm": "FAIL",
    "volume_over_cap": "FAIL",
    "role_inbox": "FAIL",
    "invalid_email": "FAIL",
    "stale_signal": "FAIL",
    "future_signal": "FAIL",
    "suppressed_recipient": "FAIL",
    "no_opt_out": "FAIL",
    "no_cta": "FAIL",
    "multiple_cta": "FAIL",
    "long_body": "FAIL",
    "fake_prior_contact": "FAIL",
    "surveillance_claim": "FAIL",
    "no_lawful_basis": "FAIL",
    "consent_missing": "FAIL",
    "missing_subject": "FAIL",
    "caps_shouting": "FAIL",
    "missing_claim": "FAIL",
    "unknown_claim": "FAIL",
    "generic_flattery": "PASS",
    "catch_all_domain": "PASS",
    "bump_language": "PASS",
    "emoji_heavy": "PASS",
    "long_subject": "PASS",
}

ROW_STATE_DEFECTS = {
    "auth_fail", "mailbox_not_warm", "volume_over_cap", "role_inbox",
    "invalid_email", "stale_signal", "future_signal", "suppressed_recipient",
    "no_lawful_basis", "consent_missing", "catch_all_domain",
}


def build_account(rng, index):
    prefix = COMPANY_PREFIX[index % len(COMPANY_PREFIX)]
    suffix = COMPANY_SUFFIX[(index // len(COMPANY_PREFIX)) % len(COMPANY_SUFFIX)]
    cycle = index // (len(COMPANY_PREFIX) * len(COMPANY_SUFFIX))
    cycle_label = f" {['', 'North', 'South', 'East', 'West'][cycle]}" if cycle else ""
    company = f"{prefix} {suffix}{cycle_label} Demo"
    slug = f"{prefix.lower()}{suffix.lower()}{cycle + 1 if cycle else ''}demo"
    first = FIRST_NAMES[index % len(FIRST_NAMES)]
    last = LAST_NAMES[(index // len(FIRST_NAMES)) % len(LAST_NAMES)]
    # Segment axes use different strides so they are not confounded: every
    # industry sees every signal, every seniority sees every region.
    seniority = SENIORITIES[index % len(SENIORITIES)]
    tier = TIERS[(index // 11) % len(TIERS)]
    signal = SIGNALS[(index // len(INDUSTRIES)) % len(SIGNALS)]
    stack = list(STACKS[index % len(STACKS)])
    if "hubspot" in signal and "hubspot" not in stack:
        stack = ["hubspot", stack[1]]
    signal_date = REFERENCE_DATE - timedelta(days=3 + (index * 7) % 38)
    cap = {"enterprise": 100, "mid_market": 60, "smb": 40}[tier]
    planned = {"enterprise": 85, "mid_market": 45, "smb": 25}[tier]
    row = {
        "row_id": f"syn-row-{index:04d}",
        "label": "synthetic row, invented for validator evaluation",
        "company": company,
        "domain": f"{slug}.invalid",
        "industry": INDUSTRIES[index % len(INDUSTRIES)],
        "region": REGIONS[(index // len(SENIORITIES)) % len(REGIONS)],
        "account_tier": tier,
        "seniority": seniority,
        "signal_type": signal,
        "signal_date": signal_date.isoformat(),
        "person_name": f"{first} {last}",
        "person_title": TITLES[seniority][index % len(TITLES[seniority])],
        "email": f"{first.lower()}@{slug}.invalid",
        "email_verified": True,
        "email_status": "verified",
        "allowed_numbers": [3],
        "allowed_dates": [],
        "price_terms_allowed": False,
        "tech_stack": stack,
        "allowed_proof": [],
        "allowed_competitors": [],
        "competitors": ["RivalSeq Demo"],
        "allowed_link_domains": [],
        "suppressed": False,
        "opted_out": False,
        "lawful_basis": "legitimate_interest",
        "consent_required": REGIONS[(index // len(SENIORITIES)) % len(REGIONS)]
        in ("Germany", "Austria"),
        "consent_recorded": REGIONS[(index // len(SENIORITIES)) % len(REGIONS)]
        in ("Germany", "Austria"),
        "sending_domain": "send.strata-demo.invalid",
        "infrastructure": {"spf": "pass", "dkim": "pass", "dmarc": "pass"},
        "mailbox": {"warmup_complete": True, "daily_cap": cap,
                    "planned_volume": planned},
        "sender_name": "Alex Demo",
        "postal_address": "1 Demo Street, Lagos",
        "reference_date": REFERENCE_DATE.isoformat(),
    }
    tool = TOOL_LABEL[stack[0]]
    implication = IMPLICATIONS[index % len(IMPLICATIONS)]
    text = (
        f"Hi {first}, saw {company} noted {signal} on {signal_date.isoformat()}. "
        f"{implication} "
        f"We map account signals to named owners in {tool}, so each account "
        f"has a record and a next step. "
        f"Worth a short look at how that map would read for {company}?"
    )
    subject_signal = signal.split()[0].capitalize()
    draft = {
        "id": f"syn-draft-{index:04d}-clean",
        "row_id": row["row_id"],
        "label": "synthetic draft, invented for validator evaluation",
        "expected_status": "PASS",
        "defect": "clean",
        "subject": f"{subject_signal} signal at {prefix}",
        "text": text,
        "footer": ("Alex Demo, Strata Demo, 1 Demo Street, Lagos. "
                   "Not interested? Reply and I will close the loop."),
        "claims": {field: row[field] for field in (
            "company", "domain", "signal_type", "signal_date",
            "person_name", "person_title")},
        "touch_number": 1,
        "from_domain": "send.strata-demo.invalid",
        "tokens": {"first_name": first, "company": company},
    }
    return row, draft


def apply_defect(defect, row, draft):
    """Mutate copies of row and draft to carry exactly one labelled defect."""
    first = row["person_name"].split()[0]
    other_name = "Jordan" if first != "Jordan" else "Alex"
    text = draft["text"]
    if defect == "invented_number":
        draft["text"] = text.replace(
            "Worth a short look",
            "Your team of 240 people would feel that gap first. Worth a short look")
    elif defect == "invented_signal_claim":
        draft["claims"]["signal_type"] = "funding round announced" \
            if row["signal_type"] != "funding round announced" \
            else "hiring platform engineers"
    elif defect == "invented_event_prose":
        # Claims stay correct. The sentence a human reads invents the event.
        if "funding" in row["signal_type"]:
            invented = "Heard your CRO just resigned last week."
        else:
            invented = "Congrats on closing your Series B funding round."
        draft["text"] = text.replace("Worth a short look",
                                     invented + " Worth a short look")
    elif defect == "price_unapproved":
        draft["text"] = text.replace(
            "Worth a short look",
            "I can share the price and teardown scope today. Worth a short look")
    elif defect == "proof_unapproved":
        draft["text"] = text.replace(
            "Worth a short look",
            "Teams like yours see proven results from this map. Worth a short look")
    elif defect == "tool_not_in_stack":
        absent = next(t for t in ("salesforce", "marketo", "snowflake")
                      if t not in row["tech_stack"])
        draft["text"] = text.replace(
            "Worth a short look",
            f"That map can sit beside {TOOL_LABEL.get(absent, absent.capitalize())} "
            "reporting. Worth a short look")
    elif defect == "competitor_unapproved":
        draft["text"] = text.replace(
            "Worth a short look",
            "Unlike RivalSeq Demo, this starts from the signal. Worth a short look")
    elif defect == "unresolved_token":
        draft["text"] = text.replace(row["company"], "{{company}}")
    elif defect == "token_value_mismatch":
        draft["tokens"]["first_name"] = other_name
    elif defect == "greeting_mismatch":
        draft["text"] = text.replace(f"Hi {first},", f"Hi {other_name},", 1)
    elif defect == "no_signal_reference":
        opening_end = text.index(". ") + 2
        draft["text"] = (f"Hi {first}, saw {row['company']} in a recent market scan. "
                         + text[opening_end:])
    elif defect == "spam_copy":
        draft["text"] = text + " Act now, this limited time offer is guaranteed. Click here."
    elif defect == "fake_re_subject":
        draft["subject"] = "Re: " + draft["subject"]
    elif defect == "link_shortener":
        draft["text"] = text + " Detail here: https://bit.ly/abc"
    elif defect == "unapproved_link":
        draft["text"] = text + " Detail here: https://unknown-demo.invalid/page"
    elif defect == "too_many_links":
        draft["links"] = [
            {"text": "map", "href": f"https://{row['domain']}/a"},
            {"text": "record", "href": f"https://{row['domain']}/b"},
            {"text": "owners", "href": f"https://{row['domain']}/c"},
            {"text": "steps", "href": f"https://{row['domain']}/d"},
        ]
    elif defect == "attachment_reference":
        draft["text"] = text.replace(
            "Worth a short look",
            "I attached a short summary for review. Worth a short look")
    elif defect == "auth_fail":
        row["infrastructure"]["spf"] = "fail"
    elif defect == "mailbox_not_warm":
        row["mailbox"]["warmup_complete"] = False
    elif defect == "volume_over_cap":
        row["mailbox"]["planned_volume"] = row["mailbox"]["daily_cap"] + 50
    elif defect == "role_inbox":
        row["email"] = f"info@{row['domain']}"
    elif defect == "invalid_email":
        row["email_status"] = "invalid"
        row["email_verified"] = False
    elif defect == "stale_signal":
        stale = (REFERENCE_DATE - timedelta(days=120)).isoformat()
        row["signal_date"] = stale
        draft["claims"]["signal_date"] = stale
        head, _, tail = draft["text"].partition(". ")
        head = head.rsplit(" on ", 1)[0] + f" on {stale}"
        draft["text"] = head + ". " + tail
    elif defect == "future_signal":
        future = (REFERENCE_DATE + timedelta(days=10)).isoformat()
        row["signal_date"] = future
        draft["claims"]["signal_date"] = future
        head, _, tail = draft["text"].partition(". ")
        head = head.rsplit(" on ", 1)[0] + f" on {future}"
        draft["text"] = head + ". " + tail
    elif defect == "suppressed_recipient":
        row["suppressed"] = True
    elif defect == "no_opt_out":
        draft["footer"] = "Alex Demo, Strata Demo, 1 Demo Street, Lagos."
    elif defect == "no_cta":
        draft["text"] = text.rsplit(" Worth a short look", 1)[0] + \
            f" That map would read clearly for {row['company']}."
    elif defect == "multiple_cta":
        draft["text"] = text + " Open to a short call this week? Should I send the map as well?"
    elif defect == "long_body":
        filler = ("The record keeps the signal, the owner, and the next step "
                  "in view for the whole team. ")
        draft["text"] = text.replace("Worth a short look", filler * 9 + "Worth a short look")
    elif defect == "fake_prior_contact":
        draft["text"] = "Following up on my last email. " + text
    elif defect == "surveillance_claim":
        draft["text"] = text.replace(
            "Worth a short look",
            "I noticed you opened the last note. Worth a short look")
    elif defect == "no_lawful_basis":
        row["lawful_basis"] = ""
    elif defect == "consent_missing":
        row["consent_required"] = True
        row["consent_recorded"] = False
    elif defect == "missing_subject":
        draft["subject"] = ""
    elif defect == "caps_shouting":
        draft["text"] = text + " This is URGENT and IMPORTANT for GROWTH teams."
    elif defect == "missing_claim":
        draft["claims"].pop("person_title", None)
    elif defect == "unknown_claim":
        draft["claims"]["headcount"] = "240"
    elif defect == "generic_flattery":
        draft["text"] = text.replace(
            "That pattern usually",
            "Love what you are doing, such an impressive growth story. That pattern usually")
    elif defect == "catch_all_domain":
        row["email_status"] = "catch_all"
    elif defect == "bump_language":
        draft["text"] = text + " Just checking in on this."
    elif defect == "emoji_heavy":
        draft["text"] = text + " \U0001F680\U0001F525"
    elif defect == "long_subject":
        draft["subject"] = draft["subject"] + " and what it means for the revenue team this quarter"
    else:
        raise ValueError(f"unknown defect {defect}")
    return row, draft


def generate():
    rng = random.Random(SEED)
    defect_names = sorted(DEFECTS)
    rng.shuffle(defect_names)
    rows, drafts = [], []
    for index in range(ACCOUNT_COUNT):
        row, clean = build_account(rng, index)
        rows.append(row)
        drafts.append(clean)
        defect = defect_names[index % len(defect_names)]
        defect_row = copy.deepcopy(row)
        defect_draft = copy.deepcopy(clean)
        defect_draft["id"] = f"syn-draft-{index:04d}-{defect}"
        defect_draft["defect"] = defect
        defect_draft["expected_status"] = DEFECTS[defect]
        if defect in ROW_STATE_DEFECTS:
            defect_row["row_id"] = f"syn-row-{index:04d}-{defect}"
            defect_draft["row_id"] = defect_row["row_id"]
            rows.append(defect_row)
        apply_defect(defect, defect_row, defect_draft)
        drafts.append(defect_draft)
    manifest = {
        "label": "synthetic dummy dataset, invented companies and people, "
                 ".invalid domains, no client data",
        "seed": SEED,
        "accounts": ACCOUNT_COUNT,
        "rows": len(rows),
        "drafts": len(drafts),
        "expected_status_counts": dict(Counter(d["expected_status"] for d in drafts)),
        "defect_counts": dict(sorted(Counter(d["defect"] for d in drafts).items())),
        "industries": dict(sorted(Counter(r["industry"] for r in rows).items())),
        "signal_types": dict(sorted(Counter(r["signal_type"] for r in rows).items())),
        "seniorities": dict(sorted(Counter(r["seniority"] for r in rows).items())),
        "account_tiers": dict(sorted(Counter(r["account_tier"] for r in rows).items())),
        "regions": dict(sorted(Counter(r["region"] for r in rows).items())),
        "defect_catalogue": DEFECTS,
    }
    return rows, drafts, manifest


def main():
    rows, drafts, manifest = generate()
    data_dir = Path(__file__).parent / "data"
    data_dir.mkdir(exist_ok=True)
    (data_dir / "synthetic_rows.json").write_text(json.dumps(rows, indent=1) + "\n")
    (data_dir / "synthetic_drafts.json").write_text(json.dumps(drafts, indent=1) + "\n")
    (data_dir / "dataset_manifest.json").write_text(
        json.dumps(manifest, indent=1) + "\n")
    print(f"rows {len(rows)} drafts {len(drafts)} "
          f"expected {manifest['expected_status_counts']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
