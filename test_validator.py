"""Tests for the outbound draft validator. Dummy data only."""

import copy
import json
import unittest
from pathlib import Path

from validator import CATEGORY_MAX, validate, validate_variants

BASE = Path(__file__).parent
ROWS = {r["row_id"]: r for r in json.loads((BASE / "dummy_rows.json").read_text())}
ROW = ROWS["dummy-row-1"]
DRAFTS = {d["id"]: d for d in json.loads((BASE / "dummy_drafts.json").read_text())}
PASS = DRAFTS["draft-pass-hiring-a"]


def reasons(result):
    return " | ".join(result["reasons"])


def rules(result):
    return {f["rule"] for f in result["findings"]}


class TestFactAccuracy(unittest.TestCase):
    def test_clean_draft_passes_at_100(self):
        result = validate(ROW, PASS)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["decision"], "SEND")
        self.assertEqual(result["score"], 100)
        self.assertEqual(result["grade"], "A")
        self.assertEqual(result["reasons"], [])

    def test_all_dummy_pass_drafts_pass(self):
        for draft_id in ("draft-pass-hiring-a", "draft-pass-hiring-b",
                         "draft-pass-funding", "draft-pass-tech-adoption"):
            draft = DRAFTS[draft_id]
            result = validate(ROWS[draft["row_id"]], draft)
            self.assertEqual(result["status"], "PASS", draft_id)

    def test_all_dummy_fail_drafts_fail(self):
        for draft_id, draft in DRAFTS.items():
            if draft_id.startswith("draft-fail"):
                result = validate(ROWS[draft["row_id"]], draft)
                self.assertEqual(result["status"], "FAIL", draft_id)
                self.assertEqual(result["decision"], "HOLD", draft_id)

    def test_invented_signal_fails(self):
        result = validate(ROW, DRAFTS["draft-fail-invented-signal"])
        self.assertIn("signal_type mismatch", reasons(result))
        self.assertIn("signal_date mismatch", reasons(result))

    def test_invented_number_and_price_fail(self):
        result = validate(ROW, DRAFTS["draft-fail-invented-number"])
        self.assertIn("unsupported number", reasons(result))
        self.assertIn("price or teardown", reasons(result))

    def test_missing_source_field_fails_closed(self):
        row = dict(ROW)
        row.pop("signal_type")
        result = validate(row, PASS)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("source row missing signal_type", reasons(result))

    def test_missing_claim_fails_closed(self):
        draft = copy.deepcopy(PASS)
        draft["claims"].pop("person_title")
        result = validate(ROW, draft)
        self.assertIn("person_title missing", reasons(result))

    def test_unknown_claim_field_fails(self):
        draft = copy.deepcopy(PASS)
        draft["claims"]["headcount"] = "240"
        result = validate(ROW, draft)
        self.assertIn("no_unknown_claims", rules(result))

    def test_empty_text_fails_closed(self):
        draft = copy.deepcopy(PASS)
        draft["text"] = "  "
        self.assertEqual(validate(ROW, draft)["status"], "FAIL")

    def test_unsupported_number_word_fails(self):
        draft = copy.deepcopy(PASS)
        draft["text"] = ("Hi Maya, saw ExampleCo Demo is hiring platform "
                         "engineers across five teams. Worth a short look?")
        self.assertIn("number word", reasons(validate(ROW, draft)))

    def test_percentage_and_multiplier_numbers_checked(self):
        draft = copy.deepcopy(PASS)
        draft["text"] = PASS["text"] + " Pipeline up 40% and replies at 3x."
        result = validate(ROW, draft)
        self.assertIn("unsupported number", reasons(result))

    def test_unsupported_date_in_prose_fails(self):
        draft = copy.deepcopy(PASS)
        draft["text"] = PASS["text"] + " Noted again on 2026-11-15."
        self.assertIn("dates_supported", rules(validate(ROW, draft)))

    def test_verified_email_claim_needs_verified_row(self):
        row = dict(ROW)
        row["email_verified"] = False
        draft = copy.deepcopy(PASS)
        draft["text"] = PASS["text"].replace(
            "Worth a short look", "Your verified email is on file. Worth a short look")
        self.assertIn("verified_email_claim", rules(validate(row, draft)))

    def test_allowed_terms_pass_when_source_allows(self):
        row = dict(ROW)
        row["price_terms_allowed"] = True
        draft = copy.deepcopy(PASS)
        draft["text"] = PASS["text"].replace(
            "Worth a short look", "Happy to share the price. Worth a short look")
        self.assertEqual(validate(row, draft)["status"], "PASS")

    def test_stale_signal_fails(self):
        draft = DRAFTS["draft-fail-stale-role-inbox"]
        result = validate(ROWS[draft["row_id"]], draft)
        self.assertIn("signal_freshness", rules(result))

    def test_future_signal_fails(self):
        row = dict(ROW)
        row["reference_date"] = "2026-11-01"
        self.assertIn("signal_not_future", rules(validate(row, PASS)))

    def test_proof_claim_without_approved_proof_fails(self):
        draft = DRAFTS["draft-fail-flattery-proof-tool"]
        result = validate(ROWS[draft["row_id"]], draft)
        self.assertIn("proof_claims_supported", rules(result))

    def test_approved_proof_passes_that_rule(self):
        row = copy.deepcopy(ROWS["dummy-row-6"])
        row["allowed_proof"] = ["dummy approved case study"]
        row["allowed_numbers"] = [40]
        row["tech_stack"] = ["salesforce"]
        draft = DRAFTS["draft-fail-flattery-proof-tool"]
        result = validate(row, draft)
        self.assertNotIn("proof_claims_supported", rules(result))
        self.assertNotIn("tech_stack_supported", rules(result))

    def test_tool_not_in_stack_fails(self):
        draft = DRAFTS["draft-fail-flattery-proof-tool"]
        result = validate(ROWS[draft["row_id"]], draft)
        self.assertIn("tech_stack_supported", rules(result))

    def test_competitor_mention_needs_approval(self):
        draft = copy.deepcopy(PASS)
        draft["text"] = PASS["text"].replace(
            "Worth a short look", "Unlike RivalSeq Demo, records stay clean. Worth a short look")
        self.assertIn("competitor_mentions_approved", rules(validate(ROW, draft)))


class TestPersonalisation(unittest.TestCase):
    def test_unresolved_tokens_fail(self):
        draft = DRAFTS["draft-fail-unresolved-token"]
        result = validate(ROWS[draft["row_id"]], draft)
        self.assertIn("no_unresolved_tokens", rules(result))

    def test_each_token_syntax_caught(self):
        for token in ("{{first_name}}", "{first_name}", "%FIRSTNAME%",
                      "[Company Name]", "TODO"):
            draft = copy.deepcopy(PASS)
            draft["text"] = PASS["text"] + " " + token
            self.assertIn("no_unresolved_tokens", rules(validate(ROW, draft)), token)

    def test_token_value_mismatch_fails(self):
        draft = copy.deepcopy(PASS)
        draft["tokens"] = {"first_name": "Priya"}
        self.assertIn("token_value_matches", rules(validate(ROW, draft)))

    def test_greeting_name_mismatch_fails(self):
        draft = copy.deepcopy(PASS)
        draft["text"] = PASS["text"].replace("Hi Maya", "Hi Priya")
        self.assertIn("greeting_name_matches", rules(validate(ROW, draft)))

    def test_signal_must_be_referenced(self):
        draft = copy.deepcopy(PASS)
        draft["text"] = ("Hi Maya, ExampleCo Demo looks like a strong team and "
                         "outbound quality matters at your stage. We help revenue "
                         "teams keep records clean and replies routed. "
                         "Worth a short look at the approach?")
        self.assertIn("signal_referenced", rules(validate(ROW, draft)))

    def test_generic_flattery_deducts(self):
        draft = DRAFTS["draft-fail-flattery-proof-tool"]
        result = validate(ROWS[draft["row_id"]], draft)
        self.assertIn("no_generic_flattery", rules(result))
        self.assertLess(result["category_scores"]["personalisation"],
                        CATEGORY_MAX["personalisation"])


class TestDeliverability(unittest.TestCase):
    def test_spammy_draft_fails_on_multiple_rules(self):
        draft = DRAFTS["draft-fail-spammy-fake-re"]
        result = validate(ROWS[draft["row_id"]], draft)
        for rule in ("spam_triggers", "caps_ratio", "punctuation",
                     "no_link_shorteners", "no_fake_thread_subject"):
            self.assertIn(rule, rules(result), rule)
        self.assertGreaterEqual(result["metrics"]["spam_trigger_score"], 6)

    def test_acronyms_are_not_caps_shouting(self):
        draft = DRAFTS["draft-pass-tech-adoption"]
        result = validate(ROWS[draft["row_id"]], draft)
        self.assertNotIn("caps_ratio", rules(result))

    def test_unapproved_link_domain_fails(self):
        draft = DRAFTS["draft-fail-multiple-asks"]
        result = validate(ROWS[draft["row_id"]], draft)
        self.assertIn("link_domains_approved", rules(result))

    def test_link_text_href_mismatch_fails(self):
        draft = copy.deepcopy(PASS)
        draft["links"] = [{"text": "https://exampleco.invalid",
                           "href": "https://elsewhere.invalid/page"}]
        self.assertIn("link_text_matches_href", rules(validate(ROW, draft)))

    def test_authentication_failure_blocks(self):
        row = copy.deepcopy(ROW)
        row["infrastructure"]["dkim"] = "fail"
        result = validate(row, PASS)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("authentication_aligned", rules(result))

    def test_mailbox_cap_and_warmup_checked(self):
        row = copy.deepcopy(ROW)
        row["mailbox"] = {"warmup_complete": False, "daily_cap": 20,
                          "planned_volume": 60}
        result = validate(row, PASS)
        self.assertIn("mailbox_warm", rules(result))
        self.assertIn("mailbox_volume_cap", rules(result))

    def test_role_inbox_and_catch_all_flagged(self):
        draft = DRAFTS["draft-fail-stale-role-inbox"]
        result = validate(ROWS[draft["row_id"]], draft)
        self.assertIn("person_not_role_inbox", rules(result))
        self.assertIn("email_status_sendable", rules(result))

    def test_invalid_email_status_blocks(self):
        row = dict(ROW)
        row["email_status"] = "invalid"
        self.assertEqual(validate(row, PASS)["status"], "FAIL")

    def test_from_domain_must_align(self):
        draft = copy.deepcopy(PASS)
        draft["from_domain"] = "other-sender.invalid"
        self.assertIn("from_domain_aligned", rules(validate(ROW, draft)))


class TestReadabilityCtaCompliance(unittest.TestCase):
    def test_long_draft_without_cta_fails(self):
        draft = DRAFTS["draft-fail-long-no-cta"]
        result = validate(ROWS[draft["row_id"]], draft)
        self.assertIn("body_length", rules(result))
        self.assertIn("cta_present", rules(result))
        self.assertGreater(result["metrics"]["body_word_count"], 175)

    def test_missing_subject_fails(self):
        draft = copy.deepcopy(PASS)
        draft["subject"] = ""
        self.assertIn("subject_present", rules(validate(ROW, draft)))

    def test_multiple_asks_fail(self):
        draft = DRAFTS["draft-fail-multiple-asks"]
        result = validate(ROWS[draft["row_id"]], draft)
        self.assertIn("single_cta", rules(result))

    def test_missing_opt_out_fails(self):
        draft = DRAFTS["draft-fail-missing-footer"]
        result = validate(ROWS[draft["row_id"]], draft)
        self.assertIn("opt_out_present", rules(result))

    def test_suppressed_recipient_blocks_clean_copy(self):
        draft = DRAFTS["draft-fail-suppressed"]
        result = validate(ROWS[draft["row_id"]], draft)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("not_suppressed", rules(result))

    def test_fake_prior_contact_on_first_touch_fails(self):
        draft = copy.deepcopy(PASS)
        draft["text"] = PASS["text"].replace(
            "Hi Maya,", "Hi Maya, following up on my last email.")
        self.assertIn("no_fake_prior_contact", rules(validate(ROW, draft)))

    def test_scoring_rubric_sums_to_100(self):
        self.assertEqual(sum(CATEGORY_MAX.values()), 100)
        result = validate(ROW, DRAFTS["draft-fail-spammy-fake-re"]
                          if False else PASS)
        self.assertEqual(sum(result["category_scores"].values()), result["score"])

    def test_findings_are_explainable(self):
        draft = DRAFTS["draft-fail-spammy-fake-re"]
        result = validate(ROWS[draft["row_id"]], draft)
        self.assertTrue(result["explanation"])
        self.assertTrue(result["top_fixes"])
        for finding in result["findings"]:
            self.assertIn(finding["severity"], ("blocker", "major", "minor"))
            self.assertIn(finding["category"], CATEGORY_MAX)
            self.assertTrue(finding["rule"])
            self.assertTrue(finding["message"])


class TestVariants(unittest.TestCase):
    def setUp(self):
        self.a = copy.deepcopy(DRAFTS["draft-pass-hiring-a"])
        self.b = copy.deepcopy(DRAFTS["draft-pass-hiring-b"])

    def test_clean_subject_test_passes(self):
        result = validate_variants(ROW, [self.a, self.b],
                                   test_variable="subject",
                                   winner_metric="positive_reply_rate",
                                   planned_sample=600)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["decision"], "SEND")

    def test_identical_variants_fail(self):
        result = validate_variants(ROW, [self.a, copy.deepcopy(self.a)],
                                   test_variable="subject",
                                   winner_metric="positive_reply_rate")
        self.assertEqual(result["status"], "FAIL")

    def test_two_variables_moving_fails(self):
        self.b["text"] = self.b["text"].replace(
            "Worth a short look", "Open to a short call")
        result = validate_variants(ROW, [self.a, self.b],
                                   test_variable="subject",
                                   winner_metric="positive_reply_rate")
        self.assertIn("one_variable_only",
                      {f["rule"] for f in result["experiment_findings"]})

    def test_variants_must_share_facts(self):
        self.b["claims"] = dict(self.b["claims"], signal_type="funding round")
        result = validate_variants(ROW, [self.a, self.b],
                                   test_variable="subject",
                                   winner_metric="positive_reply_rate")
        self.assertEqual(result["status"], "FAIL")

    def test_split_must_sum_to_100(self):
        self.a["split_pct"] = 70
        self.b["split_pct"] = 20
        result = validate_variants(ROW, [self.a, self.b],
                                   test_variable="subject",
                                   winner_metric="positive_reply_rate")
        self.assertIn("split_sums_to_100",
                      {f["rule"] for f in result["experiment_findings"]})

    def test_open_rate_winner_metric_rejected(self):
        result = validate_variants(ROW, [self.a, self.b],
                                   test_variable="subject",
                                   winner_metric="open_rate")
        self.assertEqual(result["status"], "FAIL")

    def test_small_sample_flagged(self):
        result = validate_variants(ROW, [self.a, self.b],
                                   test_variable="subject",
                                   winner_metric="positive_reply_rate",
                                   planned_sample=80)
        self.assertIn("sample_size",
                      {f["rule"] for f in result["experiment_findings"]})


if __name__ == "__main__":
    unittest.main(verbosity=2)
