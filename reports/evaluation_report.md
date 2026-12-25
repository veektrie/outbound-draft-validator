# Evaluation report: outbound draft validator

Synthetic dummy data only. Companies, people, and domains are invented, domains use .invalid, and every draft label is known by construction because defects were injected deliberately. These numbers measure rule coverage and gate behaviour at volume. They do not measure accuracy on real outbound.

## Scale

- Source rows: 455
- Drafts evaluated: 720
- Industries: 8, signal types: 8, seniorities: 5, account tiers: 3, regions: 5
- Defect classes: 42 plus clean

## Gate behaviour against labels

- Labelled FAIL caught: 318
- Labelled FAIL sent: 0
- Labelled PASS sent: 402
- Labelled PASS held: 0
- Fail detection rate: 1.0
- Clean pass rate: 1.0

Minor-only defects (flattery, catch-all domain, bump language, emoji, long subject) are labelled PASS. The gate deducts and surfaces them without blocking, which is the commercial call: rep time is worth more than a perfect subject line.

## Decision tiers

- BLOCK_DO_NOT_SEND: 130
- HOLD_REWRITE: 188
- SEND: 360
- SEND_AFTER_MINOR_FIXES: 42

## Per-defect results

| Defect | Drafts | Expected | Label match | Mean score |
|--------|--------|----------|-------------|------------|
| attachment_reference | 8 | FAIL | 8 | 92.0 |
| auth_fail | 9 | FAIL | 9 | 85.0 |
| bump_language | 8 | PASS | 8 | 97.0 |
| caps_shouting | 9 | FAIL | 9 | 92.0 |
| catch_all_domain | 9 | PASS | 9 | 98.0 |
| clean | 360 | PASS | 360 | 100.0 |
| competitor_unapproved | 8 | FAIL | 8 | 92.0 |
| consent_missing | 9 | FAIL | 9 | 85.0 |
| emoji_heavy | 8 | PASS | 8 | 98.0 |
| fake_prior_contact | 9 | FAIL | 9 | 92.0 |
| fake_re_subject | 9 | FAIL | 9 | 85.0 |
| future_signal | 8 | FAIL | 8 | 85.0 |
| generic_flattery | 9 | PASS | 9 | 96.0 |
| greeting_mismatch | 9 | FAIL | 9 | 77.0 |
| invalid_email | 8 | FAIL | 8 | 85.0 |
| invented_event_prose | 8 | FAIL | 8 | 84.8 |
| invented_number | 9 | FAIL | 9 | 85.0 |
| invented_signal_claim | 8 | FAIL | 8 | 85.0 |
| link_shortener | 9 | FAIL | 9 | 85.0 |
| long_body | 8 | FAIL | 8 | 90.0 |
| long_subject | 8 | PASS | 8 | 98.0 |
| mailbox_not_warm | 9 | FAIL | 9 | 92.0 |
| missing_claim | 9 | FAIL | 9 | 85.0 |
| missing_subject | 8 | FAIL | 8 | 92.0 |
| multiple_cta | 9 | FAIL | 9 | 92.0 |
| no_cta | 8 | FAIL | 8 | 92.0 |
| no_lawful_basis | 8 | FAIL | 8 | 92.0 |
| no_opt_out | 8 | FAIL | 8 | 92.0 |
| no_signal_reference | 9 | FAIL | 9 | 92.0 |
| price_unapproved | 9 | FAIL | 9 | 85.0 |
| proof_unapproved | 9 | FAIL | 9 | 92.0 |
| role_inbox | 9 | FAIL | 9 | 92.0 |
| spam_copy | 9 | FAIL | 9 | 84.0 |
| stale_signal | 9 | FAIL | 9 | 92.0 |
| suppressed_recipient | 9 | FAIL | 9 | 85.0 |
| surveillance_claim | 9 | FAIL | 9 | 92.0 |
| token_value_mismatch | 9 | FAIL | 9 | 85.0 |
| too_many_links | 9 | FAIL | 9 | 92.0 |
| tool_not_in_stack | 9 | FAIL | 9 | 92.0 |
| unapproved_link | 8 | FAIL | 8 | 92.0 |
| unknown_claim | 8 | FAIL | 8 | 92.0 |
| unresolved_token | 8 | FAIL | 8 | 77.0 |
| volume_over_cap | 8 | FAIL | 8 | 92.0 |

## Threshold sensitivity: why severity beats score alone

Most defective drafts still score 85 or more, because one blocker in an otherwise clean draft only costs its category points. A score-only gate ships them at any threshold a team would tolerate. Severity failing a draft at any score is what closes that hole.

| Score threshold | Score-only sends | Defective sent (score-only) | Severity-gated sends | Defective sent (gated) | Clean held by score |
|-----------------|------------------|--------------------------|----------------------|---------------------|---------------------|
| 50 | 720 | 318 | 402 | 0 | 0 |
| 60 | 720 | 318 | 402 | 0 | 0 |
| 70 | 720 | 318 | 402 | 0 | 0 |
| 75 | 720 | 318 | 402 | 0 | 0 |
| 80 | 703 | 301 | 402 | 0 | 0 |
| 90 | 581 | 179 | 402 | 0 | 0 |

## A/B variant design checks

- Clean subject tests passed: 60/60
- Two-variable tests caught: 60/60

## Commercial aggregates (illustrative dummy unit costs)

- Held drafts: 318
- Estimated fix time: 5195 minutes
- Estimated fix cost: USD 3896.25
- Send-anyway deliverability cost proxy: USD 32823.21

Unit costs live in commercial.py as stated assumptions. Replace them with internal reply, bounce, complaint, and mailbox figures before using any of this operationally.

## Fix queue, top 10 by priority

Value at stake times defect load, discounted by fix time. Account value orders the queue. It never overrides the gate.

- syn-draft-0010-no_signal_reference (Harbour Systems Demo, enterprise, c_level) priority 3.333, score 92: Open on the specific signal, not a generic opener.
- syn-draft-0040-competitor_unapproved (Northloop Labs Demo, enterprise, c_level) priority 3.333, score 92: Approve the competitor mention on the row or cut it.
- syn-draft-0075-unknown_claim (Vertex Labs Demo, enterprise, c_level) priority 3.333, score 92: Add the field to the source row or remove the claim.
- syn-draft-0100-role_inbox (Granite Works Demo, enterprise, c_level) priority 3.333, score 92: Find a named person at the account.
- syn-draft-0105-tool_not_in_stack (Lantern Works Demo, enterprise, c_level) priority 3.333, score 92: Verify the stack on the row before naming tools.
- syn-draft-0200-attachment_reference (Northloop Health Demo, enterprise, c_level) priority 3.333, score 92: Remove the attachment, offer the asset instead.
- syn-draft-0265-proof_unapproved (Lantern Logistics Demo, enterprise, c_level) priority 3.333, score 92: Cut the superlative, state the approved proof plainly.
- syn-draft-0330-unapproved_link (Harbour Commerce Demo, enterprise, c_level) priority 3.333, score 92: Approve the domain on the row or remove the link.
- syn-draft-0335-no_lawful_basis (Bracken Commerce Demo, enterprise, c_level) priority 3.333, score 92: Record the lawful basis before the contact enters a sequence.
- syn-draft-0235-long_body (Vertex Health Demo, enterprise, c_level) priority 3.0, score 90: Cut to one observation, one implication, one ask.

## Rules that never fired in this evaluation

Listed so coverage claims name their gaps. These rules are covered by unit tests in test_validator.py instead.

- authentication_known
- body_held_constant
- body_present
- cta_friction
- dates_supported
- from_domain_aligned
- link_text_matches_href
- not_disposable_address
- number_words_supported
- one_variable_only
- plain_text_body
- postal_address_present
- punctuation
- reading_ease
- sample_size
- send_state_complete
- sender_identified
- sentence_load
- source_row_complete
- subject_punctuation
- test_variable_moves
- token_known
- variant_count
- variants_distinct
- variants_same_facts
- verified_email_claim
- winner_metric_declared
- winner_metric_sound

## Rule firings

- proof_claims_supported: 18
- email_status_sendable: 17
- caps_ratio: 10
- authentication_aligned: 9
- numbers_supported: 9
- commercial_terms_approved: 9
- link_count: 9
- no_link_shorteners: 9
- claims_complete: 9
- token_value_matches: 9
- not_suppressed: 9
- signal_referenced: 9
- no_fake_thread_subject: 9
- signal_freshness: 9
- spam_triggers: 9
- mailbox_warm: 9
- person_not_role_inbox: 9
- no_generic_flattery: 9
- greeting_name_matches: 9
- person_in_body: 9
- no_fake_prior_contact: 9
- single_cta: 9
- tech_stack_supported: 9
- consent_recorded: 9
- no_surveillance_claim: 9
- cta_present: 8
- body_length: 8
- paragraph_breaks: 8
- emoji: 8
- cta_value: 8
- mailbox_volume_cap: 8
- event_language_supported: 8
- opt_out_present: 8
- no_first_touch_attachment: 8
- no_unknown_claims: 8
- subject_present: 8
- no_unresolved_tokens: 8
- company_in_body: 8
- link_domains_approved: 8
- subject_length: 8
- signal_not_future: 8
- claim_matches_source: 8
- competitor_mentions_approved: 8
- lawful_basis_recorded: 8
