# Outbound draft validator

A scored send gate for agent-written outbound drafts. It checks one structured draft against one source row, the way a Clay row would feed a drafting agent before Smartlead or Instantly sends it, and returns PASS or FAIL with a 100-point score, per-category marks, and a plain fix for every finding.

Dummy data only: 6 invented source rows and 14 invented drafts in `dummy_rows.json` and `dummy_drafts.json`. No real company, person or client data, and no production claim. Built as a labelled artefact to show outbound quality control logic at working depth.

## The problem

A drafting agent fed by a Clay row will happily upgrade a signal. Hiring platform engineers becomes a funding round. Three open roles becomes 240 employees. A merge token ships unresolved, a price appears that nobody approved, a suppressed contact gets mailed because the copy was clean, and a fake "Re:" subject burns the domain the copy was meant to protect. The draft reads well and is wrong, and it sends at machine speed.

The fix is a gate between drafting and sending that checks the draft against the source row and fails closed. Fluency is not evidence.

## Scoring rubric

| Category | Points | What it covers |
|----------|--------|----------------|
| Fact accuracy | 30 | Structured claims match the row exactly, numbers and number words are supported, dates match, signal is fresh, proof and outcome claims have approved proof, named tools are in the row tech stack, competitor mentions are approved, price terms are approved |
| Personalisation | 15 | No unresolved merge tokens in any syntax, merged token values match the row, greeting names the right person, the body references the actual signal, no generic flattery |
| Deliverability | 20 | Weighted spam-trigger lexicon, caps and punctuation, emoji, link count, link shorteners, unapproved link domains, link text versus href, attachments, SPF, DKIM and DMARC state, mailbox warm-up and daily cap, from-domain alignment, role inboxes, disposable domains, email verification status |
| Readability | 10 | Subject present and within mobile length, body 25 to 125 words preferred with a 175 word ceiling, average sentence load, reading ease, paragraph breaks |
| CTA | 10 | Exactly one ask, low friction, no heavy first-touch meeting request, no empty bump language |
| Compliance | 15 | Suppression and opt-out state, lawful basis recorded, consent where required, opt-out line, postal address, sender identified, no fake Re: or Fwd: subject, no fake prior contact on touch one, no surveillance claims |

Severity decides the gate, score explains it:

- **Blocker**: invented fact, unresolved token, suppressed recipient, fake thread subject, failed authentication, link shortener. FAIL at any score.
- **Major**: stale signal, missing opt-out, no CTA, multiple asks, role inbox, unapproved proof claim. FAIL at any score.
- **Minor**: flattery, long subject, catch-all domain, dense sentences. Deducts points, surfaces as a fix, does not block a draft scoring 75 or more.

Every finding carries the rule name, category, severity, points deducted, the evidence found in the draft, and the fix. The result also carries category scores, metrics (word count, spam score, link count, reading ease), the top fixes in priority order, and a one-line explanation with the send decision. Exit code 1 on any FAIL, so a send step can stop on it.

## Worked example

Source row (dummy): ExampleCo Demo, hiring platform engineers, signal date 2026-12-01, 3 open roles, HubSpot and Clay in the stack, authentication passing, mailbox warm, not suppressed.

Passing draft, subject "ExampleCo platform hiring":

> Hi Maya, saw ExampleCo Demo is hiring platform engineers, with 3 open roles noted on 2026-12-01. That usually means the signal sits in a spreadsheet while reps work from memory. We map hiring signals to named accounts and owners in HubSpot, so follow-up has a record. Worth a short look at how that map would read for ExampleCo Demo?

Result: PASS, 100/100, grade A, decision SEND, no rule fired. Name, company and signal all present, the only number is the supported 3, HubSpot is in the stack, one low-friction ask, opt-out and postal address in the footer.

Failing draft, same row:

> Hi Maya, with ExampleCo Demo at 240 employees, I can send the teardown price today. Worth a short look at the hiring platform engineers signal?

Result: FAIL, decision HOLD. Blockers: unsupported number 240, price and teardown terms not approved on the row. Fact accuracy drops to 0/30 and the explanation names it as the weakest category.

The dummy set covers the failure modes that actually reach inboxes: invented signal, invented number and price, unresolved tokens, spam copy with a fake Re: subject and a link shortener, a 210-word draft with no ask, a missing opt-out footer, a suppressed recipient with otherwise clean copy, a stale signal sent to a role inbox, flattery plus an unapproved proof claim plus a tool the account does not run, and multiple asks in one email. Four drafts pass clean, including funding and CRM-adoption signals. Full output in `run_log.txt`, generated by running the code.

## A/B variant validation

`validate_variants` checks the experiment design, not just the copy:

- Each variant must pass the full gate on its own.
- Variants must carry identical claims. A test that compares different facts teaches nothing.
- Identical or near-identical variants fail.
- The declared test variable (subject, opening or CTA) must actually change, and nothing else may change with it. Two variables moving at once means the result cannot isolate the cause.
- Split percentages must sum to 100.
- Open rate is rejected as a winner metric under Apple Mail Privacy Protection. Positive reply rate is the honest default.
- Planned sample under 200 sends per variant is flagged as noise.

The dummy set includes a clean subject test: two variants, same body, same claims, 50/50 split, positive reply rate declared. It passes with decision SEND.

## Input shape

Source row fields the gate reads: company, domain, signal type and date, person name and title, email and verification status, allowed numbers and dates, price terms approval, tech stack, approved proof, competitors, suppression and lawful basis, sending domain, SPF, DKIM and DMARC state, mailbox warm-up, daily cap and planned volume, sender name, postal address, reference date.

Draft fields: id, row id, subject, text, footer, structured claims, merged token values, links, touch number, from domain, and variant metadata for A/B sets. Claims arrive structured on purpose. Each claim can then be checked exactly instead of guessed from prose.

## Run it

```bash
python3 validator.py             # exit 1, because ten dummy drafts fail on purpose
python3 -m unittest discover -v  # 50 tests
```

Python 3 standard library only.

## What this proves

Fail-closed validation design for AI-drafted outbound across the full send decision: fact hygiene, personalisation depth, deliverability inputs, readability, CTA discipline, compliance state and experiment design, with scoring and explanations a human or an agent can act on. This is the quality layer that sits between a Clay table, a drafting agent and a sequencer.

## Limits, and what production would need

- Claims must arrive structured. Free-text-only drafts would need claim extraction first, which is itself a model call that needs checking.
- Matching is exact after normalising case and spacing. Synonyms, abbreviations and date formats would need a normalisation layer per field.
- Spam weights, length bands and freshness windows are stated judgement calls for B2B cold email, not a claim about any mailbox provider's filter. A production version would tune them against reply, bounce and complaint data per segment.
- Reading ease is the standard Flesch formula, a density signal, not a quality score.
- Production version: run it as a Clay webhook or a queue step before sequencer upload, log every FAIL with the row id and rule, alert on fail-rate spikes by rule, and version the rules so a rule change can be tested against last week's drafts before it ships.
