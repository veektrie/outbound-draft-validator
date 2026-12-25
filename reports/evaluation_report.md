# Evaluation report: outbound draft validator

Synthetic dummy data only. Companies, people, and domains are invented, domains use .invalid, and every draft label is known by construction because defects were injected deliberately. These numbers measure rule coverage and gate behaviour at volume. They do not measure accuracy on real outbound.

## Scale

- Source rows: 1894
- Drafts evaluated: 3000
- Industries: 8, signal types: 8, seniorities: 5, account tiers: 3, regions: 5
- Defect classes: 42 plus clean

## Gate behaviour against labels

- Labelled FAIL caught: 1321
- Labelled FAIL sent: 0
- Labelled PASS sent: 1679
- Labelled PASS held: 0
- Fail detection rate: 1.0
- Clean pass rate: 1.0

Minor-only defects (flattery, catch-all domain, bump language, emoji, long subject) are labelled PASS. The gate deducts and surfaces them without blocking, which is the commercial call: rep time is worth more than a perfect subject line.

## Decision tiers

- BLOCK_DO_NOT_SEND: 536
- HOLD_REWRITE: 785
- SEND: 1500
- SEND_AFTER_MINOR_FIXES: 179

## Per-defect results

| Defect | Drafts | Expected | Label match | Mean score |
|--------|--------|----------|-------------|------------|
| attachment_reference | 35 | FAIL | 35 | 92.0 |
| auth_fail | 36 | FAIL | 36 | 85.0 |
| bump_language | 36 | PASS | 36 | 97.0 |
| caps_shouting | 36 | FAIL | 36 | 92.0 |
| catch_all_domain | 36 | PASS | 36 | 98.0 |
| clean | 1500 | PASS | 1500 | 100.0 |
| competitor_unapproved | 35 | FAIL | 35 | 92.0 |
| consent_missing | 36 | FAIL | 36 | 85.0 |
| emoji_heavy | 36 | PASS | 36 | 98.0 |
| fake_prior_contact | 36 | FAIL | 36 | 92.0 |
| fake_re_subject | 36 | FAIL | 36 | 85.0 |
| future_signal | 35 | FAIL | 35 | 85.0 |
| generic_flattery | 36 | PASS | 36 | 96.0 |
| greeting_mismatch | 36 | FAIL | 36 | 77.0 |
| invalid_email | 36 | FAIL | 36 | 85.0 |
| invented_event_prose | 35 | FAIL | 35 | 84.7 |
| invented_number | 36 | FAIL | 36 | 85.0 |
| invented_signal_claim | 35 | FAIL | 35 | 85.0 |
| link_shortener | 36 | FAIL | 36 | 85.0 |
| long_body | 36 | FAIL | 36 | 90.0 |
| long_subject | 35 | PASS | 35 | 98.0 |
| mailbox_not_warm | 36 | FAIL | 36 | 92.0 |
| missing_claim | 36 | FAIL | 36 | 85.0 |
| missing_subject | 35 | FAIL | 35 | 92.0 |
| multiple_cta | 36 | FAIL | 36 | 92.0 |
| no_cta | 36 | FAIL | 36 | 92.0 |
| no_lawful_basis | 35 | FAIL | 35 | 92.0 |
| no_opt_out | 35 | FAIL | 35 | 92.0 |
| no_signal_reference | 36 | FAIL | 36 | 92.0 |
| price_unapproved | 36 | FAIL | 36 | 85.0 |
| proof_unapproved | 36 | FAIL | 36 | 92.0 |
| role_inbox | 36 | FAIL | 36 | 92.0 |
| spam_copy | 36 | FAIL | 36 | 84.0 |
| stale_signal | 36 | FAIL | 36 | 92.0 |
| suppressed_recipient | 36 | FAIL | 36 | 85.0 |
| surveillance_claim | 36 | FAIL | 36 | 92.0 |
| token_value_mismatch | 36 | FAIL | 36 | 85.0 |
| too_many_links | 36 | FAIL | 36 | 92.0 |
| tool_not_in_stack | 36 | FAIL | 36 | 92.0 |
| unapproved_link | 35 | FAIL | 35 | 92.0 |
| unknown_claim | 35 | FAIL | 35 | 92.0 |
| unresolved_token | 35 | FAIL | 35 | 77.0 |
| volume_over_cap | 36 | FAIL | 36 | 92.0 |

## Threshold sensitivity: why severity beats score alone

Most defective drafts still score 85 or more, because one blocker in an otherwise clean draft only costs its category points. A score-only gate ships them at any threshold a team would tolerate. Severity failing a draft at any score is what closes that hole.

| Score threshold | Score-only sends | Defective sent (score-only) | Severity-gated sends | Defective sent (gated) | Clean held by score |
|-----------------|------------------|--------------------------|----------------------|---------------------|---------------------|
| 50 | 3000 | 1321 | 1679 | 0 | 0 |
| 60 | 3000 | 1321 | 1679 | 0 | 0 |
| 70 | 3000 | 1321 | 1679 | 0 | 0 |
| 75 | 3000 | 1321 | 1679 | 0 | 0 |
| 80 | 2929 | 1250 | 1679 | 0 | 0 |
| 90 | 2428 | 749 | 1679 | 0 | 0 |

## A/B variant design checks

- Clean subject tests passed: 60/60
- Two-variable tests caught: 60/60

## Commercial aggregates (illustrative dummy unit costs)

- Held drafts: 1321
- Estimated fix time: 21547 minutes
- Estimated fix cost: USD 16160.25
- Send-anyway deliverability cost proxy: USD 135789.26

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
- syn-draft-0365-volume_over_cap (Octal People Demo, enterprise, c_level) priority 3.333, score 92: Cut planned volume to the mailbox daily cap or add mailboxes.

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

- email_status_sendable: 72
- proof_claims_supported: 72
- caps_ratio: 41
- authentication_aligned: 36
- numbers_supported: 36
- commercial_terms_approved: 36
- link_count: 36
- no_link_shorteners: 36
- claims_complete: 36
- token_value_matches: 36
- not_suppressed: 36
- signal_referenced: 36
- no_fake_thread_subject: 36
- signal_freshness: 36
- spam_triggers: 36
- mailbox_warm: 36
- person_not_role_inbox: 36
- no_generic_flattery: 36
- greeting_name_matches: 36
- person_in_body: 36
- no_fake_prior_contact: 36
- single_cta: 36
- tech_stack_supported: 36
- consent_recorded: 36
- no_surveillance_claim: 36
- cta_present: 36
- body_length: 36
- paragraph_breaks: 36
- emoji: 36
- cta_value: 36
- mailbox_volume_cap: 36
- event_language_supported: 35
- opt_out_present: 35
- no_first_touch_attachment: 35
- no_unknown_claims: 35
- subject_present: 35
- no_unresolved_tokens: 35
- company_in_body: 35
- link_domains_approved: 35
- subject_length: 35
- signal_not_future: 35
- claim_matches_source: 35
- competitor_mentions_approved: 35
- lawful_basis_recorded: 35
