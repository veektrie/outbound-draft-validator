"""Outbound draft validator: a scored send gate for agent-written drafts.

Dummy-data build. It checks one structured draft against one source row,
the way a Clay row would feed a drafting agent before a sequencer such as
Smartlead or Instantly sends it. No real company, person or client data,
and no production claim.

Six scored categories, 100 points total:

    fact_accuracy    30  claims, numbers, dates, proof, tech, freshness
    personalisation  15  merge tokens, greeting, signal depth, flattery
    deliverability   20  spam triggers, links, caps, authentication, mailbox
    readability      10  length, sentence load, reading ease, subject shape
    cta              10  exactly one low-friction ask
    compliance       15  suppression, lawful basis, footer, deception

A blocker or major finding fails the draft no matter the score, because a
fluent draft with one invented fact is still a wrong send. Minor findings
deduct points and surface as fixes. Every finding carries the rule, the
evidence found in the draft, and the fix, so a human or an agent can act
on the output without guessing why it failed.
"""

import difflib
import json
import re
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

from commercial import assess as _commercial_assess

CATEGORY_MAX = {
    "fact_accuracy": 30,
    "personalisation": 15,
    "deliverability": 20,
    "readability": 10,
    "cta": 10,
    "compliance": 15,
}

REQUIRED_ROW_FIELDS = [
    "company", "domain", "signal_type", "signal_date",
    "person_name", "person_title",
]

PRICE_TERMS = ["$", "price", "teardown", "audit fee", "per month", "cost", "fee"]

NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
    "twelve": 12, "dozen": 12, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "hundred": 100, "thousand": 1000, "million": 1000000,
    "double": 2, "triple": 3,
}

# Weighted spam-trigger lexicon. Weights are judgement calls for a B2B
# cold email, not a claim about any mailbox provider's filter.
SPAM_TRIGGERS = {
    "act now": 3, "limited time": 3, "buy now": 3, "click here": 3,
    "guaranteed": 3, "risk-free": 3, "risk free": 3, "free money": 4,
    "make money": 3, "winner": 3, "congratulations you": 3, "urgent": 2,
    "expires soon": 2, "last chance": 2, "do not delete": 3,
    "this is not spam": 3, "100% free": 4, "no obligation": 2,
    "special promotion": 2, "incredible deal": 2, "once in a lifetime": 3,
    "earn extra": 3, "work from home": 2, "dear friend": 2,
    "dear sir": 2, "dear madam": 2, "to whom it may concern": 2,
}

GENERIC_FLATTERY = [
    "love what you are doing", "love what you're doing",
    "impressive growth", "amazing company", "great company",
    "hope this email finds you well", "hope you are well",
    "i came across your profile", "synergy", "game changer",
    "game-changer", "revolutionary", "cutting edge", "cutting-edge",
    "world class", "world-class", "best in class", "best-in-class",
    "leverage our", "circle back", "touch base", "pick your brain",
]

KNOWN_TOOLS = [
    "salesforce", "hubspot", "clay", "apollo", "smartlead", "instantly",
    "salesloft", "marketo", "pardot", "snowflake", "segment",
    "clearbit", "zoominfo", "sales navigator", "pipedrive", "attio",
    "gong", "outreach", "lemlist", "chili piper", "drift", "intercom",
]

SHORTENER_DOMAINS = {
    "bit.ly", "tinyurl.com", "t.co", "goo.gl", "ow.ly", "buff.ly",
    "rebrand.ly", "cutt.ly", "shorturl.at",
}

ROLE_LOCALPARTS = {
    "info", "sales", "support", "hello", "contact", "admin", "team",
    "marketing", "enquiries", "inquiries", "office", "hr", "careers",
}

DISPOSABLE_DOMAINS = {
    "mailinator.com", "yopmail.com", "guerrillamail.com", "tempmail.com",
    "10minutemail.com", "throwawaymail.com", "getnada.com",
}

CTA_PATTERNS = [
    r"worth a (short )?(look|chat|call|conversation)",
    r"open to (a|an|the)? ?(short )?(call|chat|look|conversation|intro)",
    r"would (a|an)? ?\d* ?(min|minute)? ?(call|chat|look) help",
    r"happy to (send|share) .{0,40}\?",
    r"want me to (send|share)",
    r"should i send",
    r"book (a|an|some) (call|time|demo|meeting)",
    r"grab (a|some) time",
    r"reply (with|and|to)",
    r"interested\?",
    r"does that (sound|work)",
    r"up for (a|an) (call|chat|look)",
    r"mind if i (send|share)",
]

TOKEN_PATTERNS = [
    r"\{\{[^}]+\}\}",          # {{first_name}}
    r"\{[A-Za-z][A-Za-z0-9_]*\}",  # {first_name} and {FirstName}
    r"%[A-Z][A-Z0-9_]+%",      # %FIRSTNAME%
    r"\[[A-Z][A-Za-z ]{1,30}\]",  # [Company Name]
    r"\bTODO\b", r"\bTBD\b", r"\bXXX+\b", r"lorem ipsum",
    r"\bplaceholder\b",
]

STOPWORDS = {
    "the", "and", "for", "with", "from", "into", "their", "they",
    "this", "that", "over", "under", "after", "before",
}


def truthy(value):
    """Clay and CSV exports send booleans as strings. "false" is not consent."""
    if isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "1", "y")
    return bool(value)


def as_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        try:
            return float(value.replace(",", ""))
        except ValueError:
            return None
    return None


def allowed_number_set(row):
    raw = row.get("allowed_numbers")
    if raw is None:
        return set()
    if isinstance(raw, (int, float, str)):
        raw = [raw]
    out = set()
    for item in raw:
        number = as_number(item)
        if number is not None:
            out.add(str(int(number)) if float(number).is_integer() else str(number))
    return out


# Strong event language in prose must be supported by the signal. Claims
# matching the row is not enough: a drafting agent can keep the structured
# claims clean and invent the event in the sentence a human actually reads.
EVENT_PATTERNS = {
    "funding": r"series [a-e]\b|funding round|seed round|raised (?:\$|usd|capital)|closed (?:a|its|the) [^.]{0,30}round",
    "leadership_departure": r"resigned|stepped down|departed|left the (?:company|business)",
    "leadership_appointment": r"new (?:vp|chief|head|director)|appointed|joined as",
    "acquisition": r"\bacquired\b|acquisition|merged with",
    "layoffs": r"layoffs|laid off|job cuts",
    "product_launch": r"\blaunched\b|just shipped|new product",
    "office_expansion": r"opened [^.]{0,30}office|new office|expanding into|expansion into",
    "hiring_surge": r"hiring \d|\d+ open roles|doubling the team",
}
EVENT_SIGNAL_WORDS = {
    "funding": ("funding", "raised", "series", "seed"),
    "leadership_departure": ("resigned", "departed", "stepped down"),
    "leadership_appointment": ("appointed", "new vp", "new chief", "new head", "joined"),
    "acquisition": ("acquired", "acquisition", "merged"),
    "layoffs": ("layoffs", "laid off"),
    "product_launch": ("launched", "launch", "shipped"),
    "office_expansion": ("office", "expanding", "expansion"),
    "hiring_surge": ("hiring", "open roles"),
}

MONTHS = {name: i + 1 for i, name in enumerate((
    "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december"))}


def norm(value):
    return re.sub(r"\s+", " ", str(value).strip().lower())


def words(text):
    return re.findall(r"[A-Za-z][A-Za-z'-]*", text or "")


def sentences(text):
    parts = [s.strip() for s in re.split(r"[.!?]+(?=\s|$)", text or "") if s.strip()]
    return parts or []


def syllables(word):
    word = word.lower()
    count = len(re.findall(r"[aeiouy]+", word))
    if word.endswith("e") and count > 1:
        count -= 1
    return max(count, 1)


def reading_ease(text):
    ws = words(text)
    ss = sentences(text)
    if not ws or not ss:
        return 0.0
    asl = len(ws) / len(ss)
    asw = sum(syllables(w) for w in ws) / len(ws)
    return round(206.835 - 1.015 * asl - 84.6 * asw, 1)


def parse_date(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except (ValueError, TypeError):
        return None


# Default fix per rule, used when a call site does not pass a specific one.
# No finding ships without an action a rep or an agent can take.
RULE_FIXES = {
    "person_in_body": "Name the person, or the draft reads as a blast.",
    "signal_not_future": "Correct the signal date or hold the draft until it lands.",
    "signal_freshness": "Refresh the signal or frame it as history.",
    "dates_supported": "Use the signal date or an approved date, or cut the date.",
    "verified_email_claim": "Verify the address on the row or drop the claim.",
    "competitor_mentions_approved": "Approve the competitor mention on the row or cut it.",
    "token_known": "Map the token to a source field or remove it.",
    "token_value_matches": "Re-merge the token from the source row.",
    "greeting_name_matches": "Greet the person named on the source row.",
    "spam_triggers": "Cut promotional language, write like a person.",
    "caps_ratio": "Drop the shouting, sentence case throughout.",
    "punctuation": "One exclamation mark at most, usually none.",
    "emoji": "Remove emoji from a cold first touch.",
    "link_text_matches_href": "Make the visible link text match the destination.",
    "link_count": "Keep at most two links, one is usually enough.",
    "plain_text_body": "Send plain text, strip the markup.",
    "no_first_touch_attachment": "Remove the attachment, offer the asset instead.",
    "authentication_aligned": "Fix authentication before any copy review matters.",
    "authentication_known": "Record SPF, DKIM, and DMARC state on the row.",
    "mailbox_warm": "Finish warm-up before this mailbox carries volume.",
    "mailbox_volume_cap": "Cut planned volume to the mailbox daily cap or add mailboxes.",
    "from_domain_aligned": "Send from the approved sending domain.",
    "person_not_role_inbox": "Find a named person at the account.",
    "not_disposable_address": "Remove the disposable address from the list.",
    "email_status_sendable": "Verify or remove the address before sending.",
    "subject_present": "Write a subject that names the signal.",
    "subject_length": "Keep the subject inside mobile truncation length.",
    "subject_punctuation": "Drop the exclamation mark from the subject.",
    "body_length": "Cut to one observation, one implication, one ask.",
    "sentence_load": "Split long sentences so the draft scans on a phone.",
    "reading_ease": "Shorten sentences and cut dense phrasing.",
    "paragraph_breaks": "Break the body into short paragraphs.",
    "single_cta": "Keep exactly one ask.",
    "cta_friction": "Ask for a short look, not a long meeting, on first touch.",
    "cta_value": "Replace bump language with new value or do not send.",
    "lawful_basis_recorded": "Record the lawful basis before the contact enters a sequence.",
    "consent_recorded": "Record consent or remove the contact.",
    "postal_address_present": "Add the postal address to the footer.",
    "sender_identified": "Name the sender in the draft or footer.",
    "no_fake_prior_contact": "Remove the prior-contact claim from a first touch.",
    "no_surveillance_claim": "Never tell a prospect they were tracked.",
    "body_present": "Draft the body before the send gate.",
    "variant_count": "Build at least two variants or run no test.",
    "winner_metric_declared": "Declare the winner metric before sending.",
    "winner_metric_sound": "Use positive reply rate as the winner metric.",
    "split_sums_to_100": "Make variant splits sum to 100.",
    "sample_size": "Plan enough sends per variant or do not call a winner.",
    "variants_same_facts": "Hold claims identical across variants.",
    "variants_distinct": "Change the declared variable enough to measure.",
    "test_variable_moves": "Change the declared test variable between variants.",
    "one_variable_only": "Hold every other component constant.",
    "body_held_constant": "Hold the body constant outside the declared variable.",
    "event_language_supported": "Use the source signal or drop the event claim.",
    "send_state_complete": "Complete the send-state fields on the row, fail closed.",
}


class Findings:
    def __init__(self):
        self.items = []

    def add(self, rule, category, severity, points, message, evidence="", fix=""):
        fix = fix or RULE_FIXES.get(rule, "")
        self.items.append({
            "rule": rule,
            "category": category,
            "severity": severity,
            "points_deducted": points,
            "message": message,
            "evidence": evidence,
            "fix": fix,
        })

    def blocker(self, rule, category, message, evidence="", fix="", points=15):
        self.add(rule, category, "blocker", points, message, evidence, fix)

    def major(self, rule, category, message, evidence="", fix="", points=8):
        self.add(rule, category, "major", points, message, evidence, fix)

    def minor(self, rule, category, message, evidence="", fix="", points=3):
        self.add(rule, category, "minor", points, message, evidence, fix)


# ---------------------------------------------------------------- fact checks

def check_facts(row, draft, text, subject, f):
    claims = draft.get("claims", {}) or {}
    full = subject + "\n" + text
    nfull = norm(full)

    for field in REQUIRED_ROW_FIELDS:
        if row.get(field) in (None, ""):
            f.blocker("source_row_complete", "fact_accuracy",
                      f"source row missing {field}, fail closed",
                      fix="Complete the source row before drafting.")
        elif claims.get(field) is None:
            f.blocker("claims_complete", "fact_accuracy",
                      f"{field} missing from draft claims, fail closed",
                      fix="Emit every claim as a structured field.")
        elif norm(claims[field]) != norm(row[field]):
            f.blocker("claim_matches_source", "fact_accuracy",
                      f"{field} mismatch: draft says {claims[field]!r}, "
                      f"source row says {row[field]!r}",
                      evidence=str(claims[field]),
                      fix="Use the source row value or drop the claim.")

    # Fail closed on send state. A missing suppression flag is not the same
    # as not suppressed, and a missing reference date disables freshness.
    for field in ("suppressed", "opted_out"):
        if field not in row:
            f.blocker("send_state_complete", "compliance",
                      f"source row missing {field}, fail closed",
                      fix="Record suppression state on every row before drafting.")
    if not row.get("lawful_basis"):
        f.major("lawful_basis_recorded", "compliance",
                "no lawful basis recorded for this contact")
    if not row.get("email"):
        f.major("send_state_complete", "deliverability",
                "source row missing recipient email, fail closed",
                fix="Record the recipient email on the row.")
    if not row.get("email_status"):
        f.major("send_state_complete", "deliverability",
                "source row missing email verification status, fail closed",
                fix="Verify the address and record the status on the row.")
    if not (draft.get("send_date") or row.get("reference_date")):
        f.major("send_state_complete", "fact_accuracy",
                "no send or reference date, signal freshness cannot be checked",
                fix="Record the reference date on the row.")

    unknown_claims = sorted(set(claims) - set(REQUIRED_ROW_FIELDS))
    if unknown_claims:
        f.major("no_unknown_claims", "fact_accuracy",
                "draft carries claim field(s) with no source field to check "
                "against: " + ", ".join(unknown_claims),
                fix="Add the field to the source row or remove the claim.")

    if row.get("company") and norm(row["company"]) not in norm(text):
        f.major("company_in_body", "fact_accuracy",
                "company name in source row is not present in draft text",
                fix="Name the account, or the draft reads as a blast.")
    if row.get("person_name"):
        first = norm(row["person_name"].split()[0])
        if first not in norm(text):
            f.major("person_in_body", "fact_accuracy",
                    "person first name in source row is not present in draft text")

    # Signal freshness: an old signal presented as news is a false claim.
    signal_date = parse_date(row.get("signal_date"))
    reference = parse_date(draft.get("send_date") or row.get("reference_date"))
    if signal_date and reference:
        age = (reference - signal_date).days
        if age < 0:
            f.blocker("signal_not_future", "fact_accuracy",
                      f"signal date {signal_date} is after the send date {reference}")
        elif age > 90:
            f.major("signal_freshness", "fact_accuracy",
                    f"signal is {age} days old, too stale to present as current",
                    fix="Refresh the signal or frame it as history.")
        elif age > 45:
            f.minor("signal_freshness", "fact_accuracy",
                    f"signal is {age} days old, freshness is weakening")

    # Numbers: digits, percentages, multipliers and currency all count.
    allowed = allowed_number_set(row)
    allowed_dates = {str(row.get("signal_date", ""))}
    allowed_dates |= {str(d) for d in row.get("allowed_dates", [])}
    allowed_month_days = set()
    for value in allowed_dates:
        parsed = parse_date(value)
        if parsed:
            allowed_month_days.add((parsed.month, parsed.day))
    scan = full
    for d in allowed_dates:
        scan = scan.replace(d, " ")
    # Natural dates ("1 December", "December 1") are how people write. They
    # are checked against the same allowed dates, then removed from the
    # number scan so the day is not double-counted as an unsupported figure.
    natural = []
    for match in re.finditer(
            r"\b(\d{1,2})\s+(" + "|".join(MONTHS) + r")\b", norm(scan)):
        natural.append((MONTHS[match.group(2)], int(match.group(1))))
    for match in re.finditer(
            r"\b(" + "|".join(MONTHS) + r")\s+(\d{1,2})\b", norm(scan)):
        natural.append((MONTHS[match.group(1)], int(match.group(2))))
    bad_natural = sorted({f"{m}/{d}" for m, d in natural
                          if (m, d) not in allowed_month_days})
    if bad_natural:
        f.blocker("dates_supported", "fact_accuracy",
                  "unsupported date(s) in draft text: " + ", ".join(bad_natural))
    scan = re.sub(r"\b\d{1,2}\s+(?:" + "|".join(MONTHS) + r")\b", " ",
                  scan, flags=re.I)
    scan = re.sub(r"\b(?:" + "|".join(MONTHS) + r")\s+\d{1,2}\b", " ",
                  scan, flags=re.I)
    found = set(re.findall(r"\d+(?:\.\d+)?", scan))
    unsupported = sorted(found - allowed, key=lambda n: float(n))
    if unsupported:
        f.blocker("numbers_supported", "fact_accuracy",
                  "unsupported number(s) in draft text: " + ", ".join(unsupported),
                  evidence=", ".join(unsupported),
                  fix="Add the figure to allowed_numbers with a source, or cut it.")
    allowed_ints = set()
    for n in allowed:
        try:
            allowed_ints.add(int(float(n)))
        except ValueError:
            pass
    # "one place" and "one step" are idiom, not a numeric claim. Strip the
    # idiomatic phrases, then check remaining number words as claims.
    idiom_free = re.sub(
        r"\bone (place|step|record|look|thing|view|owner|map|ask)\b",
        " ", nfull)
    word_hits = sorted({
        w for w in re.findall(r"[a-z]+", idiom_free)
        if w in NUMBER_WORDS and NUMBER_WORDS[w] not in allowed_ints
    })
    if word_hits:
        f.blocker("number_words_supported", "fact_accuracy",
                  "unsupported number word(s) in draft text: " + ", ".join(word_hits),
                  fix="Numbers written as words need the same source as digits.")

    # Dates mentioned in prose must be the signal date or an allowed date.
    iso_dates = set(re.findall(r"\b\d{4}-\d{2}-\d{2}\b", full))
    bad_dates = sorted(iso_dates - allowed_dates)
    if bad_dates:
        f.blocker("dates_supported", "fact_accuracy",
                  "unsupported date(s) in draft text: " + ", ".join(bad_dates))

    if re.search(r"verified (email|address)|email is verified", nfull) \
            and not truthy(row.get("email_verified")):
        f.blocker("verified_email_claim", "fact_accuracy",
                  "draft claims a verified email, source row says not verified")

    if not truthy(row.get("price_terms_allowed")):
        # Word boundaries matter: "fee" inside "feel" is not a price claim.
        hits = [t for t in PRICE_TERMS
                if (t in full if t == "$"
                    else re.search(r"\b" + re.escape(t) + r"(?:s|es)?\b", nfull))]
        if hits:
            f.blocker("commercial_terms_approved", "fact_accuracy",
                      "price or teardown term not allowed by source row: "
                      + ", ".join(hits),
                      fix="Commercial terms need approval on the row first.")

    # Proof and outcome claims need named, approved proof on the row.
    proof_patterns = [
        r"teams like", r"companies like", r"case stud", r"we helped",
        r"helped .{0,30}(grow|increase|double|triple|book|generate)",
        r"\d+\s?% (increase|lift|growth|more|higher)",
        r"guarantee", r"#1\b", r"number one", r"proven results",
        r"customers (see|get|report)",
    ]
    # Superlatives are unverifiable even with approved proof on the row.
    # One approved case study does not unlock "guaranteed".
    superlatives = [p for p in (r"guarantee", r"#1\b", r"number one",
                                r"proven results")
                    if re.search(p, nfull)]
    if superlatives:
        f.major("proof_claims_supported", "fact_accuracy",
                "unverifiable superlative claim in draft text",
                evidence=", ".join(superlatives),
                fix="Cut the superlative, state the approved proof plainly.")
    proof_hits = [p for p in proof_patterns if re.search(p, nfull)]
    if proof_hits and not row.get("allowed_proof") and not superlatives:
        f.major("proof_claims_supported", "fact_accuracy",
                "proof or outcome claim with no approved proof on the source row",
                evidence=", ".join(proof_hits),
                fix="Attach approved proof to the row or remove the claim.")

    # Tool mentions are stack claims. Naming a tool the row does not list
    # tells the prospect you know their stack when you do not.
    stack = {norm(t) for t in row.get("tech_stack", [])}
    # Tool names are proper nouns. Matching case-insensitively flags
    # ordinary words: "by segment" is not a claim about Segment.
    mentioned = [t for t in KNOWN_TOOLS
                 if re.search(r"\b" + re.escape(t.title()) + r"\b", full)
                 or re.search(r"\b" + re.escape(t.upper()) + r"\b", full)]
    unsupported_tools = [t for t in mentioned if t not in stack]
    if unsupported_tools:
        f.major("tech_stack_supported", "fact_accuracy",
                "tool(s) mentioned but not in source row tech stack: "
                + ", ".join(unsupported_tools),
                fix="Verify the stack on the row before naming tools.")

    signal_text = norm(row.get("signal_type", ""))
    for event, pattern in EVENT_PATTERNS.items():
        if re.search(pattern, nfull) and not any(
                word in signal_text for word in EVENT_SIGNAL_WORDS[event]):
            f.blocker("event_language_supported", "fact_accuracy",
                      f"draft prose claims a {event.replace('_', ' ')} event "
                      "the source signal does not support",
                      fix="Use the source signal or drop the event claim.")

    allowed_competitors = {norm(c) for c in row.get("allowed_competitors", [])}
    for competitor in row.get("competitors", []):
        if norm(competitor) in nfull and norm(competitor) not in allowed_competitors:
            f.major("competitor_mentions_approved", "fact_accuracy",
                    f"competitor {competitor!r} mentioned without approval on the row")


# ------------------------------------------------------- personalisation checks

def check_personalisation(row, draft, text, subject, f):
    # The footer is part of the email a human reads. Tokens and shorteners
    # hide there too, so it is scanned with the body.
    full = subject + "\n" + text + "\n" + (draft.get("footer", "") or "")
    ntext = norm(text)

    for pattern in TOKEN_PATTERNS:
        hits = re.findall(pattern, full)
        if hits:
            f.blocker("no_unresolved_tokens", "personalisation",
                      "unresolved personalisation token(s): "
                      + ", ".join(sorted(set(hits))[:5]),
                      evidence=hits[0],
                      fix="Resolve every merge token before the send gate.")
            break

    # Declared token values must match the row they were merged from.
    token_map = {
        "first_name": (row.get("person_name") or "").split()[0]
        if row.get("person_name") else None,
        "person_name": row.get("person_name"),
        "company": row.get("company"),
        "person_title": row.get("person_title"),
        "domain": row.get("domain"),
        "signal_type": row.get("signal_type"),
    }
    for token, value in (draft.get("tokens") or {}).items():
        expected = token_map.get(token)
        if expected is None:
            f.major("token_known", "personalisation",
                    f"token {token!r} has no source field to validate against")
        elif norm(value) != norm(expected):
            f.blocker("token_value_matches", "personalisation",
                      f"token {token!r} merged as {value!r}, source row says {expected!r}")

    greeting = re.match(r"\s*(hi|hello|hey)\s+([A-Za-zÀ-ÖØ-öø-ÿ'’-]+)", text, re.I)
    if greeting and row.get("person_name"):
        expected_first = norm(row["person_name"].split()[0])
        if norm(greeting.group(2)) != expected_first:
            f.blocker("greeting_name_matches", "personalisation",
                      f"greeting names {greeting.group(2)!r}, source row person "
                      f"is {row['person_name']!r}")

    # Signal depth: the body should reference the actual signal, not just
    # the name and company. Name plus company plus signal is the floor.
    signal_words = [w for w in re.findall(r"[a-z]+", norm(row.get("signal_type", "")))
                    if len(w) > 3 and w not in STOPWORDS]
    referenced = [w for w in signal_words if w in ntext]
    needed = min(2, len(signal_words)) if signal_words else 0
    if signal_words and len(referenced) < needed:
        f.major("signal_referenced", "personalisation",
                "draft does not reference the source signal in the body, "
                "personalisation is name-and-company only",
                fix="Open on the specific signal, not a generic opener.")

    flattery = [p for p in GENERIC_FLATTERY if p in norm(full)]
    if flattery:
        f.minor("no_generic_flattery", "personalisation",
                "generic flattery or filler phrase(s): " + ", ".join(flattery),
                points=2 * len(flattery),
                fix="Replace flattery with the specific observation.")


# --------------------------------------------------------- deliverability checks

def extract_links(draft, text):
    links = []
    for url in re.findall(r"https?://[^\s)>\]]+", text):
        links.append({"text": url, "href": url.rstrip(".,")})
    for link in draft.get("links") or []:
        if isinstance(link, dict) and link.get("href"):
            links.append({"text": link.get("text", ""), "href": link["href"]})
    return links


def check_deliverability(row, draft, text, subject, f):
    full = subject + "\n" + text
    nfull = norm(full)
    metrics = {}

    spam_score = sum(w for phrase, w in SPAM_TRIGGERS.items() if phrase in nfull)
    metrics["spam_trigger_score"] = spam_score
    if spam_score >= 6:
        f.major("spam_triggers", "deliverability",
                f"spam trigger score {spam_score}, copy reads as bulk promotion",
                fix="Cut promotional language, write like a person.")
    elif spam_score >= 3:
        f.minor("spam_triggers", "deliverability",
                f"spam trigger score {spam_score}, promotional phrasing present")

    acronyms = {"CRM","VP","CEO","CFO","CTO","COO","GTM","ICP","TAM","API","SDR","AE","B2B","SaaS".upper()}
    caps_words = [w for w in words(full) if len(w) > 2 and w.isupper() and w not in acronyms]
    metrics["caps_words"] = caps_words
    if len(caps_words) >= 3:
        f.major("caps_ratio", "deliverability",
                "three or more ALL CAPS words: " + ", ".join(caps_words[:5]))
    elif caps_words:
        f.minor("caps_ratio", "deliverability",
                "ALL CAPS word(s): " + ", ".join(caps_words), points=2)

    exclamations = full.count("!")
    metrics["exclamations"] = exclamations
    if exclamations >= 3:
        f.major("punctuation", "deliverability",
                f"{exclamations} exclamation marks in a cold email")
    elif exclamations == 2:
        f.minor("punctuation", "deliverability", "two exclamation marks", points=2)

    emoji = re.findall(r"[\U0001F300-\U0001FAFF☀-➿]", full)
    metrics["emoji_count"] = len(emoji)
    if len(emoji) >= 2:
        f.minor("emoji", "deliverability",
                f"{len(emoji)} emoji in subject and body", points=2)

    links = extract_links(draft, text)
    metrics["link_count"] = len(links)
    allowed_domains = {norm(row.get("domain", "")), norm(row.get("sending_domain", ""))}
    allowed_domains |= {norm(d) for d in row.get("allowed_link_domains", [])}
    allowed_domains.discard("")
    for link in links:
        host = norm(urlparse(link["href"]).hostname or "")
        if host in SHORTENER_DOMAINS:
            f.blocker("no_link_shorteners", "deliverability",
                      f"link shortener used: {host}",
                      fix="Link the real domain, shorteners hide the destination.")
        elif allowed_domains and host and not any(
                host == d or host.endswith("." + d) for d in allowed_domains):
            f.major("link_domains_approved", "deliverability",
                    f"link to unapproved domain: {host}",
                    fix="Approve the domain on the row or remove the link.")
        link_text_host = norm(urlparse(link["text"]).hostname or "") \
            if link["text"].startswith("http") else ""
        if link_text_host and host and link_text_host != host:
            f.blocker("link_text_matches_href", "deliverability",
                      f"link text shows {link_text_host} but points to {host}")
    if len(links) > 3:
        f.major("link_count", "deliverability",
                f"{len(links)} links in a first-touch email, one is enough")
    elif len(links) == 3:
        f.minor("link_count", "deliverability", "three links in one email", points=2)

    if re.search(r"<(html|body|div|table|img)\b", text, re.I):
        f.minor("plain_text_body", "deliverability",
                "HTML markup in the draft body, plain text lands better cold")
    if re.search(r"\battach(ed|ment|ing)\b", nfull):
        f.major("no_first_touch_attachment", "deliverability",
                "attachment referenced on a cold send")

    # Authentication and mailbox state are send-gate inputs, not afterthoughts.
    infra = row.get("infrastructure") or {}
    if infra:
        for record in ("spf", "dkim"):
            if norm(infra.get(record, "")) not in ("pass", "ok", "aligned"):
                f.blocker("authentication_aligned", "deliverability",
                          f"{record.upper()} is not passing for the sending domain",
                          fix="Fix authentication before any copy review matters.")
        if norm(infra.get("dmarc", "")) not in ("pass", "ok", "aligned"):
            f.major("authentication_aligned", "deliverability",
                    "DMARC is not passing for the sending domain")
    else:
        f.major("authentication_known", "deliverability",
                "source row carries no SPF, DKIM, DMARC state, gate is blind",
                fix="Record authentication state on the row, fail closed.")

    mailbox = row.get("mailbox") or {}
    if not mailbox:
        f.major("send_state_complete", "deliverability",
                "source row carries no mailbox state, fail closed",
                fix="Record warm-up, daily cap, and planned volume on the row.")
    else:
        if not truthy(mailbox.get("warmup_complete")):
            f.major("mailbox_warm", "deliverability",
                    "sending mailbox warm-up is not complete")
        cap = as_number(mailbox.get("daily_cap"))
        planned = as_number(mailbox.get("planned_volume"))
        if cap is not None and planned is not None and planned > cap:
            f.major("mailbox_volume_cap", "deliverability",
                    f"planned volume {planned:g} exceeds mailbox daily cap {cap:g}")

    sending_domain = norm(row.get("sending_domain", ""))
    from_domain = norm(draft.get("from_domain", ""))
    if sending_domain and from_domain and not (
            from_domain == sending_domain
            or from_domain.endswith("." + sending_domain)):
        f.major("from_domain_aligned", "deliverability",
                f"from domain {from_domain} does not align with sending "
                f"domain {sending_domain}")

    email = norm(row.get("email", ""))
    if email:
        local, _, host = email.partition("@")
        if local in ROLE_LOCALPARTS:
            f.major("person_not_role_inbox", "deliverability",
                    f"recipient is a role inbox ({email}), not a person")
        if host in DISPOSABLE_DOMAINS:
            f.blocker("not_disposable_address", "deliverability",
                      f"recipient domain {host} is disposable")
    status = norm(row.get("email_status", ""))
    if status in ("invalid", "undeliverable", "bounced"):
        f.blocker("email_status_sendable", "deliverability",
                  f"email status is {status}, sending burns the mailbox")
    elif status in ("risky", "unknown"):
        f.major("email_status_sendable", "deliverability",
                f"email status is {status}, verify before sending")
    elif status in ("catch_all", "catch-all", "accept_all"):
        f.minor("email_status_sendable", "deliverability",
                "catch-all domain, verification cannot confirm the mailbox",
                points=2)

    return metrics


# ------------------------------------------------------------ readability and CTA

def check_readability(row, draft, text, subject, f):
    metrics = {}
    body_words = words(text)
    metrics["body_word_count"] = len(body_words)
    if not subject.strip() and draft.get("touch_number", 1) == 1:
        f.major("subject_present", "readability", "draft has no subject line")
    else:
        metrics["subject_char_count"] = len(subject)
        if len(subject) > 60:
            f.minor("subject_length", "readability",
                    f"subject is {len(subject)} characters, over the 60 character "
                    "mobile truncation point", points=2,
                    fix="Shorten the subject to name the signal plainly.")
        elif len(subject) < 8:
            f.minor("subject_length", "readability",
                    "subject is under 8 characters, too thin to earn the open",
                    points=2,
                    fix="Lengthen the subject to name the signal.")
        if subject.strip().endswith("!"):
            f.minor("subject_punctuation", "readability",
                    "subject ends with an exclamation mark", points=2)

    if len(body_words) > 175:
        f.major("body_length", "readability",
                f"body is {len(body_words)} words, over the 175 word cold ceiling",
                fix="Cut to one observation, one implication, one ask.")
    elif len(body_words) > 125:
        f.minor("body_length", "readability",
                f"body is {len(body_words)} words, past the 125 word sweet spot",
                points=2, fix="Trim toward one observation and one ask.")
    elif 0 < len(body_words) < 25:
        f.minor("body_length", "readability",
                f"body is only {len(body_words)} words, too thin to carry a signal",
                points=2,
                fix="Add the specific observation and its implication.")

    ss = sentences(text)
    if ss and body_words:
        avg_sentence = len(body_words) / len(ss)
        metrics["avg_sentence_words"] = round(avg_sentence, 1)
        if avg_sentence > 25:
            f.major("sentence_load", "readability",
                    f"average sentence is {avg_sentence:.0f} words, hard to scan "
                    "on a phone")
        elif avg_sentence > 20:
            f.minor("sentence_load", "readability",
                    f"average sentence is {avg_sentence:.0f} words", points=2)

    ease = reading_ease(text)
    metrics["reading_ease"] = ease
    if body_words and ease < 50:
        f.minor("reading_ease", "readability",
                f"reading ease {ease}, dense for a cold skim", points=2)

    paragraphs = [p for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    metrics["paragraph_count"] = len(paragraphs)
    if len(body_words) > 80 and len(paragraphs) == 1:
        f.minor("paragraph_breaks", "readability",
                "one wall of text over 80 words, break it up", points=2)

    return metrics


def check_cta(row, draft, text, subject, f):
    ntext = norm(text)
    asks = []
    for sentence in sentences(text):
        if any(re.search(p, norm(sentence)) for p in CTA_PATTERNS):
            asks.append(sentence)
    metrics = {"cta_pattern_count": len(asks)}

    calendar = bool(re.search(r"calendly|cal\.com|book a (call|demo|meeting)", ntext))
    if not asks and not calendar:
        f.major("cta_present", "cta",
                "no call to action found, the draft asks for nothing",
                fix="End on one low-friction question.")
    distinct_asks = len(asks) + (1 if calendar else 0)
    if distinct_asks > 2:
        f.major("single_cta", "cta",
                f"{distinct_asks} different asks in one email, pick one")
    elif distinct_asks == 2:
        f.minor("single_cta", "cta",
                "two asks in one email, the second dilutes the first", points=3)

    if re.search(r"\b(30|45|60)[ -]?(min|minute)", ntext):
        f.minor("cta_friction", "cta",
                "ask is 30 minutes or more, heavy for a first touch", points=3)
    if re.search(r"just checking in|bumping this|floating this", ntext):
        f.minor("cta_value", "cta",
                "bump language with no new value in the ask", points=3)
    return metrics


# ------------------------------------------------------------------ compliance

def check_compliance(row, draft, text, subject, footer, f):
    full = subject + "\n" + text + "\n" + footer
    nfull = norm(full)

    if truthy(row.get("suppressed")) or truthy(row.get("opted_out")) \
            or truthy(row.get("do_not_contact")):
        f.blocker("not_suppressed", "compliance",
                  "recipient is suppressed or has opted out, do not send",
                  fix="Suppression beats every other signal. Remove and log.")
    # Jurisdiction is a send input. Germany generally requires prior
    # consent for cold email, B2B included, so legitimate interest alone
    # does not clear a German row.
    consent_regions = {"germany", "austria"}
    if norm(row.get("region", "")) in consent_regions \
            and not truthy(row.get("consent_recorded")):
        f.blocker("consent_recorded", "compliance",
                  f"region {row.get('region')} generally requires prior "
                  "consent for cold email and none is recorded")
    elif truthy(row.get("consent_required")) \
            and not truthy(row.get("consent_recorded")):
        f.blocker("consent_recorded", "compliance",
                  "consent is required for this contact and none is recorded")

    opt_out = re.search(
        r"unsubscribe|opt out|opt-out|not interested|no longer want|"
        r"reply stop|remove me|rather not hear", nfull)
    if not opt_out:
        f.major("opt_out_present", "compliance",
                "no opt-out line in body or footer",
                fix="Add a plain opt-out line a person can act on.")
    address = norm(row.get("postal_address", ""))
    has_address = bool(address and address in norm(footer + " " + text)) or bool(
        re.search(r"\b\d{1,5}\s+[a-z ]+(street|st|road|rd|avenue|ave|lane|ln)\b",
                  norm(footer)))
    if not has_address:
        f.major("postal_address_present", "compliance",
                "no postal address in the footer")
    sender = norm(row.get("sender_name", ""))
    if sender and sender not in nfull:
        f.minor("sender_identified", "compliance",
                "sender name does not appear in the draft or footer", points=2)

    # Re: on a later touch is threading. Re: on touch one is a fake thread.
    if draft.get("touch_number", 1) == 1 and \
            re.match(r"\s*(re|fwd?)\s*:", norm(subject)):
        f.blocker("no_fake_thread_subject", "compliance",
                  "subject fakes a reply thread with Re: or Fwd:",
                  fix="Earn the open honestly, fake threads burn trust and domains.")
    touch = draft.get("touch_number", 1)
    if touch == 1 and re.search(
            r"as discussed|per our (conversation|call|chat)|following up|"
            r"my last (email|message)|bumping", nfull):
        f.major("no_fake_prior_contact", "compliance",
                "first-touch draft claims prior contact that never happened")
    if re.search(r"i noticed you (opened|clicked|viewed)", nfull):
        f.major("no_surveillance_claim", "compliance",
                "draft tells the prospect they were tracked")


# ---------------------------------------------------------------------- scoring

def validate(row, draft):
    """Validate one draft against one source row. Returns a scored verdict."""
    f = Findings()
    text = draft.get("text", "") or ""
    subject = draft.get("subject", "") or ""
    footer = draft.get("footer", "") or ""

    if not text.strip():
        f.blocker("body_present", "fact_accuracy",
                  "draft text is empty, fail closed")

    check_facts(row, draft, text, subject, f)
    check_personalisation(row, draft, text, subject, f)
    metrics = {}
    metrics.update(check_deliverability(row, draft, text, subject, f))
    metrics.update(check_readability(row, draft, text, subject, f))
    metrics.update(check_cta(row, draft, text, subject, f))
    check_compliance(row, draft, text, subject, footer, f)

    category_scores = {}
    for category, maximum in CATEGORY_MAX.items():
        deducted = sum(i["points_deducted"] for i in f.items
                       if i["category"] == category)
        category_scores[category] = max(0, maximum - deducted)
    score = sum(category_scores.values())

    blockers = [i for i in f.items if i["severity"] == "blocker"]
    majors = [i for i in f.items if i["severity"] == "major"]
    minors = [i for i in f.items if i["severity"] == "minor"]
    passed = not blockers and not majors and score >= 75

    if score >= 90:
        grade = "A"
    elif score >= 80:
        grade = "B"
    elif score >= 75:
        grade = "C"
    elif score >= 60:
        grade = "D"
    else:
        grade = "F"

    ordered = sorted(f.items, key=lambda i: (
        {"blocker": 0, "major": 1, "minor": 2}[i["severity"]],
        -i["points_deducted"]))
    weakest = min(category_scores, key=lambda c: category_scores[c] / CATEGORY_MAX[c])
    if passed and not f.items:
        explanation = (f"Score {score}/100, grade {grade}. Every checked fact "
                       "matches the source row and no rule fired. Send gate: SEND.")
    elif passed:
        explanation = (f"Score {score}/100, grade {grade}. No blocker or major "
                       f"finding, {len(minors)} minor fix(es) worth making. "
                       "Send gate: SEND after minor fixes.")
    else:
        explanation = (f"Score {score}/100, grade {grade}. "
                       f"{len(blockers)} blocker(s), {len(majors)} major, "
                       f"{len(minors)} minor. Weakest category: {weakest} "
                       f"({category_scores[weakest]}/{CATEGORY_MAX[weakest]}). "
                       "Send gate: HOLD.")

    result = {
        "id": draft.get("id", "unnamed-draft"),
        "status": "PASS" if passed else "FAIL",
        "decision": "SEND" if passed else "HOLD",
        "score": score,
        "grade": grade,
        "category_scores": category_scores,
        "category_max": dict(CATEGORY_MAX),
        "findings": ordered,
        "reasons": [i["message"] for i in ordered],
        "top_fixes": [i["fix"] for i in ordered if i["fix"]][:5],
        "metrics": metrics,
        "explanation": explanation,
    }
    # Commercial layer: reply risk, brand risk, deliverability cost, fix
    # priority, and the send tier. Value orders the fix queue. It never
    # overrides the gate.
    result["commercial"] = _commercial_assess(row, result)
    result["decision_tier"] = result["commercial"]["decision_tier"]
    # The decision field is the tier, so an integration reading one field
    # cannot send a minor-fix draft unfixed by mistake.
    result["decision"] = result["decision_tier"]
    return result


# ------------------------------------------------------------------ A/B variants

def _components(draft):
    text = draft.get("text", "") or ""
    ss = sentences(text)
    opening = ss[0] if ss else ""
    cta = ""
    for sentence in reversed(ss):
        if any(re.search(p, norm(sentence)) for p in CTA_PATTERNS):
            cta = sentence
            break
    return {
        "subject": norm(draft.get("subject", "")),
        "opening": norm(opening),
        "cta": norm(cta),
        "body": norm(text),
    }


def validate_variants(row, variants, test_variable=None, winner_metric=None,
                      min_sample_per_variant=1000, planned_sample=None):
    """Validate an A/B set: each variant alone, then the experiment design.

    A clean test changes one variable. If subject, opening and CTA all move,
    the result teaches nothing, so the gate says so before volume is spent.
    """
    f = Findings()
    results = [validate(row, v) for v in variants]

    if len(variants) < 2:
        f.major("variant_count", "cta",
                "an A/B test needs at least two variants")
    if not winner_metric:
        f.minor("winner_metric_declared", "cta",
                "no winner metric declared, decide before sending, not after",
                points=2)
    elif norm(winner_metric).replace(" ", "_").replace("-", "_") \
            in ("open_rate", "opens", "open"):
        f.major("winner_metric_sound", "cta",
                "open rate is a weak winner metric under Apple Mail Privacy "
                "Protection, use positive reply rate")

    splits = [v.get("split_pct") for v in variants]
    if all(isinstance(s, (int, float)) for s in splits):
        if abs(sum(splits) - 100) > 0.01:
            f.major("split_sums_to_100", "cta",
                    f"variant splits sum to {sum(splits)}, not 100")
    if isinstance(planned_sample, (int, float)) and variants:
        per_variant = planned_sample / len(variants)
        if per_variant < min_sample_per_variant:
            f.minor("sample_size", "cta",
                    f"planned {per_variant:.0f} sends per variant is under the "
                    f"{min_sample_per_variant} floor. At typical positive "
                    "reply rates, a smaller test cannot separate signal "
                    "from noise",
                    points=2)

    claims_sets = [json.dumps(v.get("claims", {}), sort_keys=True) for v in variants]
    if len(set(claims_sets)) > 1:
        f.blocker("variants_same_facts", "fact_accuracy",
                  "variants carry different claims, the test would compare "
                  "facts, not copy")

    components = [_components(v) for v in variants]
    for i in range(len(variants)):
        for j in range(i + 1, len(variants)):
            ratio = difflib.SequenceMatcher(
                None, components[i]["body"], components[j]["body"]).ratio()
            if components[i]["body"] == components[j]["body"] and \
                    components[i]["subject"] == components[j]["subject"]:
                f.blocker("variants_distinct", "cta",
                          f"variants {variants[i].get('id')} and "
                          f"{variants[j].get('id')} are identical")
            elif ratio > 0.98 and components[i]["subject"] == components[j]["subject"]:
                f.minor("variants_distinct", "cta",
                        "variants are near-identical, the test has no signal",
                        points=2)

    if test_variable and len(variants) >= 2:
        changed = []
        for key in ("subject", "opening", "cta"):
            if len({c[key] for c in components}) > 1:
                changed.append(key)
        if test_variable not in changed:
            f.major("test_variable_moves", "cta",
                    f"declared test variable {test_variable!r} does not change "
                    "between variants")
        extra = [c for c in changed if c != test_variable]
        if extra:
            f.major("one_variable_only", "cta",
                    "more than the declared variable changes: "
                    + ", ".join(extra)
                    + ", the result will not isolate the cause")
        # The body outside the declared variable must also stay constant.
        # A subject test whose middle paragraph quietly changes is two
        # tests wearing one label.
        def held_body(component):
            body = component["body"]
            if test_variable in ("opening", "cta") and component[test_variable]:
                body = body.replace(component[test_variable], "", 1)
            return re.sub(r"\s+", " ", body).strip()
        if len({held_body(c) for c in components}) > 1:
            f.major("body_held_constant", "cta",
                    "body copy changes outside the declared test variable, "
                    "the result will not isolate the cause")

    failed = [r for r in results if r["status"] == "FAIL"]
    blockers = [i for i in f.items if i["severity"] == "blocker"]
    majors = [i for i in f.items if i["severity"] == "major"]
    passed = not failed and not blockers and not majors
    return {
        "status": "PASS" if passed else "FAIL",
        "decision": "SEND" if passed else "HOLD",
        "test_variable": test_variable,
        "winner_metric": winner_metric,
        "variants": results,
        "experiment_findings": f.items,
        "reasons": [i["message"] for i in f.items]
        + [f"{r['id']}: {reason}" for r in failed for reason in r["reasons"]],
    }


# -------------------------------------------------------------------------- main

def main():
    base = Path(__file__).parent
    rows = {r["row_id"]: r for r in json.loads((base / "dummy_rows.json").read_text())}
    drafts = json.loads((base / "dummy_drafts.json").read_text())
    print("Validator run on dummy data only. No real company, person, or client data.")
    any_fail = False
    for draft in drafts:
        result = validate(rows[draft["row_id"]], draft)
        any_fail = any_fail or result["status"] == "FAIL"
        print(f"\n{result['id']}: {result['status']} "
              f"score {result['score']}/100 grade {result['grade']} "
              f"decision {result['decision']}")
        print("  categories: " + ", ".join(
            f"{c} {result['category_scores'][c]}/{m}"
            for c, m in CATEGORY_MAX.items()))
        if result["findings"]:
            for finding in result["findings"]:
                print(f"  [{finding['severity']}] {finding['message']}")
                if finding["fix"]:
                    print(f"      fix: {finding['fix']}")
        else:
            print("  - all checked facts match the source row, no rule fired")
        print(f"  {result['explanation']}")

    groups = {}
    for draft in drafts:
        if draft.get("variant_group"):
            groups.setdefault(draft["variant_group"], []).append(draft)
    for group, variants in sorted(groups.items()):
        row = rows[variants[0]["row_id"]]
        result = validate_variants(
            row, variants,
            test_variable=variants[0].get("test_variable"),
            winner_metric=variants[0].get("winner_metric"),
            planned_sample=variants[0].get("planned_sample"))
        print(f"\nA/B group {group}: {result['status']} "
              f"decision {result['decision']} "
              f"(variable: {result['test_variable']}, "
              f"metric: {result['winner_metric']})")
        for finding in result["experiment_findings"]:
            print(f"  [{finding['severity']}] {finding['message']}")
        if not result["experiment_findings"]:
            print("  - experiment design clean, one variable moves")

    print("\nExit code: 1 if any draft fails, so a send step can stop on FAIL.")
    return 1 if any_fail else 0


if __name__ == "__main__":
    sys.exit(main())
