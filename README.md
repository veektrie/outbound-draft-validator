# Outbound draft validator

A scored, fail-closed send gate for agent-written outbound drafts, with a commercial risk layer on top. It checks one structured draft against one source row, the way a Clay row would feed a drafting agent before Smartlead or Instantly sends it, and returns PASS or FAIL, a 100-point score, per-category marks, a plain fix for every finding, and what sending anyway would put at risk: reply drag, brand risk, deliverability cost at planned volume, and where the draft sits in the fix queue.

All data is synthetic and labelled. 1,894 invented source rows and 3,000 invented drafts across 8 industries, 8 signal types, 5 seniorities, 3 account tiers, and 5 regions, plus a 14-draft hand-built dummy set. Companies and people are invented, domains use .invalid, and no client or production claim is made anywhere in this repo.

## The problem, and what it costs

A drafting agent fed by a Clay row will happily upgrade a signal. Hiring platform engineers becomes a funding round. Three open roles becomes 240 employees. A merge token ships unresolved, a price appears that nobody approved, a suppressed contact gets mailed because the copy was clean, and a fake "Re:" subject burns the domain the copy was meant to protect. The draft reads well and is wrong, and it sends at machine speed.

The cost is not one bad email. It is the reply that never comes because the fact was wrong, the named account that remembers your brand for the wrong reason, the mailbox and domain that need weeks of re-warming, and the rep time spent cleaning up instead of selling. The fix is a gate between drafting and sending that checks the draft against the source row and fails closed. Fluency is not evidence.

## What the gate checks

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

Every finding carries the rule name, category, severity, points deducted, the evidence found in the draft, and a fix. No finding ships without an action a rep or an agent can take. Exit code 1 on any FAIL, so a send step can stop on it.

## Why severity beats a score threshold

Most defective drafts still score 85 or more, because one blocker in an otherwise clean draft only costs its category points. On the labelled synthetic set, a score-only gate at 75 would send all 3,000 drafts, including all 1,321 labelled defective. Even at 90 it would send 749 defective drafts. The severity gate sends 1,679 and holds every defective draft. That table, at six thresholds, is in `reports/evaluation_report.md`. It is the core design decision in this repo: a score ranks drafts, severity decides whether they ship.

## The commercial layer

`commercial.py` answers the questions after "is it safe": what does sending anyway put at risk, and which held drafts are worth fixing first.

- **Decision tiers**: SEND, SEND_AFTER_MINOR_FIXES, HOLD_REWRITE, BLOCK_DO_NOT_SEND. Account value never overrides the gate. A suppressed enterprise contact blocks exactly like a suppressed SMB contact.
- **Reply risk**: expected positive-reply drag in points, weighted by category and severity. A wrong fact costs more replies than a long sentence.
- **Brand risk**: fact and compliance findings weigh heaviest, because a wrong claim reaches a named human and gets remembered.
- **Deliverability cost**: proxy complaint and bounce events per 1,000 sends, scaled by planned volume, because the same defect in a 25-send test and a 2,000-send blast is not the same commercial event. Includes an illustrative send-anyway cost and domain re-warm delay if burned.
- **Fix economics and prioritisation**: estimated fix minutes and cost per draft, and a fix queue ordered by value at stake times defect load, discounted by fix time, so a quick fix on a strong account beats a rewrite on a weak one. The send queue is ordered by score, so a capped daily volume spends itself on the best drafts first.

Every unit cost and risk weight is a stated, replaceable assumption in one place in `commercial.py`, labelled illustrative. They are not provider data and not client results. A production version replaces them with the team's own reply, bounce, complaint, and mailbox replacement history per segment.

## Actual run results

From `python3 evaluate.py` on the synthetic set, full report in `reports/evaluation_report.md`:

- 1,894 rows, 3,000 drafts: 1,500 clean, 1,321 labelled defective across 42 defect classes, 179 minor-only defects labelled PASS on purpose.
- Labelled FAIL caught 1,321 of 1,321. Labelled PASS sent 1,679 of 1,679, including every minor-only draft, which is the commercial call: rep time is worth more than a perfect subject line.
- Decision tiers: SEND 1,500, SEND_AFTER_MINOR_FIXES 179, HOLD_REWRITE 785, BLOCK_DO_NOT_SEND 536. Suppressed and unconsented contacts (72) go to a removal queue, never the fix queue.
- 44 distinct rules fired across the set. Rules that never fired are listed in the report by name, so coverage claims name their gaps. Those rules are covered by unit tests instead.
- A/B design checks: 60 of 60 clean subject tests passed, 60 of 60 two-variable tests caught.
- Held drafts: an estimated 21,547 fix minutes (USD 16,160 at illustrative unit costs) against a send-anyway cost proxy of USD 135,789 once brand harm and reply drag are counted alongside infrastructure exposure. The ratio is driven by the stated assumptions, which is exactly why they live in one labelled block to be replaced with internal figures.

Honesty note: labels are known by construction, because each defect was injected deliberately into a clean template. These numbers measure rule coverage and gate behaviour at volume. They do not measure accuracy on real outbound, and a clean-template pass rate says nothing about messy real drafts. The value is that every rule is exercised, every defect class is caught for the stated reason, and the gate behaviour is measured instead of asserted.

## Worked example

Source row (dummy): ExampleCo Demo, hiring platform engineers, signal date 2026-12-01, 3 open roles, HubSpot and Clay in the stack, authentication passing, mailbox warm, not suppressed.

Passing draft, subject "ExampleCo platform hiring":

> Hi Maya, saw ExampleCo Demo is hiring platform engineers, with 3 open roles noted on 2026-12-01. That usually means the signal sits in a spreadsheet while reps work from memory. We map hiring signals to named accounts and owners in HubSpot, so follow-up has a record. Worth a short look at how that map would read for ExampleCo Demo?

Result: PASS, 100/100, grade A, tier SEND, no rule fired, zero reply drag and zero brand risk.

Failing draft, same row:

> Hi Maya, with ExampleCo Demo at 240 employees, I can send the teardown price today. Worth a short look at the hiring platform engineers signal?

Result: FAIL, tier BLOCK_DO_NOT_SEND. Blockers: unsupported number 240, price and teardown terms not approved on the row. The commercial layer prices the reply drag and brand risk of sending it anyway and puts it in the fix queue at its account value.

## A/B variant validation

`validate_variants` checks the experiment design, not just the copy:

- Each variant must pass the full gate on its own.
- Variants must carry identical claims. A test that compares different facts teaches nothing.
- Identical or near-identical variants fail.
- The declared test variable (subject, opening or CTA) must actually change, nothing else may change with it, and the body outside the declared variable must stay constant. A subject test whose middle paragraph quietly changes is two tests wearing one label.
- Split percentages must sum to 100.
- Open rate is rejected as a winner metric under Apple Mail Privacy Protection. Positive reply rate is the honest default.
- Planned sample under 1,000 sends per variant is flagged as noise. At typical positive reply rates, a smaller test cannot separate signal from noise.

## Hardening notes

An independent review pass (Claude Code, read-only) attacked this repo as a hiring manager would, and the fixes are in the code with regression tests:

- **False prose with clean claims now blocks.** Structured claims matching the row is not enough when the sentence a human reads invents a funding round, a resignation, or a launch the signal does not support. Strong event language in prose is checked against the signal, and the dataset carries that defect class.
- **Fail closed means fail closed.** Missing suppression state, lawful basis, email, verification status, authentication, mailbox state, or reference date holds the draft. A missing field is not a passing field.
- **Clay-style inputs are coerced.** String booleans ("false" is not consent), string volumes, and scalar or null allowed-numbers are handled instead of trusted or crashing.
- **Normal copy is not blocked.** Natural dates ("1 December"), idiomatic "one place", accented and hyphenated names, threaded Re: subjects after touch one, and ordinary words like "segment" all pass. The footer is scanned for tokens and shorteners like the body.
- **Jurisdiction is a send input.** A German row on legitimate interest alone blocks, because Germany generally requires prior consent for cold email, B2B included.
- **The commercial arithmetic is honest.** The cheaper-to-fix flag is a plain comparison with no forced conclusion, send-anyway cost counts brand harm and reply drag rather than infrastructure alone, suppressed contacts go to a removal queue instead of the fix queue, and fix priority rewards quick recovery of valuable accounts instead of ranking more broken drafts higher.

## Integration shape

Production wiring is a webhook or queue step between drafting and sequencer upload. The payload is the row plus the draft; the response is the verdict object. Abridged:

```json
{
  "row": {"row_id": "syn-row-0001", "company": "ExampleCo Demo",
          "signal_type": "hiring platform engineers", "suppressed": false},
  "draft": {"id": "syn-draft-0001-clean", "subject": "Hiring signal",
            "text": "Hi Maya, ...", "claims": {"company": "ExampleCo Demo"}}
}
```

```json
{
  "status": "FAIL", "decision": "BLOCK_DO_NOT_SEND", "score": 85,
  "findings": [{"rule": "event_language_supported", "severity": "blocker",
                "evidence": "Series B funding round",
                "fix": "Use the source signal or drop the event claim."}],
  "commercial": {"decision_tier": "BLOCK_DO_NOT_SEND", "fix_priority": 2.4}
}
```

Overrides, if a team allows them, should require a named approver and land in an audit log with the row id, rule, and reason. A silent override path is how gates die.

## Architecture

- `validator.py`: the gate. Six check groups, scoring, severity, explainable findings, A/B design validation, CLI over the dummy set.
- `commercial.py`: decision tiers, reply risk, brand risk, deliverability cost at volume, fix economics, fix and send queues, threshold sensitivity. Assumptions stated in one labelled block.
- `generate_dataset.py`: deterministic synthetic data. Same seed, same 1,894 rows and 3,000 drafts, every run. One clean draft per account plus one labelled defect draft, rotating through 42 defect classes.
- `evaluate.py`: batch evaluation against labels. Confusion counts, per-defect results, segment tables by industry, signal, tier and seniority, rule firings, threshold sensitivity, A/B checks at volume, commercial aggregates. Writes `reports/evaluation_report.md` and `reports/evaluation_summary.json`.
- `data/`: generated rows, drafts, and a manifest with segment and defect counts.
- `dummy_rows.json`, `dummy_drafts.json`: the original 6-row, 14-draft hand-built set, kept as readable worked examples.
- `test_validator.py`, `test_commercial.py`: 81 tests covering rules, scoring, variants, the commercial layer, and dataset integrity.

Python 3 standard library only. No dependencies, no API keys, no network.

## Input shape

Source row fields the gate reads: company, domain, industry, region, account tier, seniority, signal type and date, person name and title, email and verification status, allowed numbers and dates, price terms approval, tech stack, approved proof, competitors, suppression and lawful basis, sending domain, SPF, DKIM and DMARC state, mailbox warm-up, daily cap and planned volume, sender name, postal address, reference date.

Draft fields: id, row id, subject, text, footer, structured claims, merged token values, links, touch number, from domain, and variant metadata for A/B sets. Claims arrive structured on purpose. Each claim can then be checked exactly instead of guessed from prose.

## Run it

```bash
python3 generate_dataset.py       # rebuild the synthetic set, deterministic
python3 evaluate.py               # batch report into reports/
python3 validator.py              # dummy set, exit 1: ten drafts fail on purpose
python3 -m unittest discover -v   # 81 tests
```

## Tradeoffs and limitations

- Claims must arrive structured. Free-text-only drafts would need claim extraction first, which is itself a model call that needs checking.
- Matching is exact after normalising case and spacing. Synonyms, abbreviations and date formats would need a normalisation layer per field. Price terms match on word boundaries, so "fee" inside "feel" does not fire, but a paraphrased price claim with no keyword would pass that rule.
- Spam weights, length bands, freshness windows, and every commercial unit cost are stated judgement calls for B2B cold email, not a claim about any mailbox provider's filter. Production would tune them against reply, bounce and complaint data per segment.
- The synthetic set is template-built, so clean drafts score 100 and defect detection is measured against injected defects, not against the long tail of real drafting failures. It proves coverage, not field accuracy.
- Reading ease is the standard Flesch formula, a density signal, not a quality score.
- The gate checks one draft against one row. Sequence-level problems, such as the same account mailed by three reps in a week, belong in a layer above this one.

## What production would need

Run it as a Clay webhook or a queue step before sequencer upload. Log every FAIL with the row id and rule. Alert on fail-rate spikes by rule, because a spike usually means an upstream enrichment or prompt change, not 200 bad drafts. Version the rules so a rule change can be tested against last week's drafts before it ships. Replace the illustrative commercial assumptions with internal reply, bounce, complaint, and mailbox figures, and review the fix queue weekly: the top of that queue is where rep time buys the most pipeline back.

## What this proves

Fail-closed validation design for AI-drafted outbound across the full send decision: fact hygiene, personalisation depth, deliverability inputs, readability, CTA discipline, compliance state, experiment design, and the commercial layer that prices risk and orders the fix queue. Built and measured at volume on labelled synthetic data, with the limits stated where the numbers appear. This is the quality layer that sits between a Clay table, a drafting agent and a sequencer.
