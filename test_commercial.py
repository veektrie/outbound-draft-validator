"""Tests for the commercial risk layer and the synthetic dataset."""

import copy
import json
import unittest
from pathlib import Path

from commercial import assess, prioritise, threshold_sensitivity
from generate_dataset import DEFECTS, generate
from validator import validate, validate_variants

BASE = Path(__file__).parent
ROWS = {r["row_id"]: r for r in json.loads((BASE / "dummy_rows.json").read_text())}
DRAFTS = {d["id"]: d for d in json.loads((BASE / "dummy_drafts.json").read_text())}


def clean_pair():
    return copy.deepcopy(ROWS["dummy-row-1"]), copy.deepcopy(DRAFTS["draft-pass-hiring-a"])


class TestCommercialLayer(unittest.TestCase):
    def test_clean_draft_sends_with_no_risk(self):
        row, draft = clean_pair()
        result = validate(row, draft)
        self.assertEqual(result["decision_tier"], "SEND")
        self.assertEqual(result["commercial"]["reply_risk"]["band"], "none")
        self.assertEqual(result["commercial"]["brand_risk"]["score"], 0)
        self.assertEqual(result["commercial"]["fix_priority"], 0)

    def test_blocker_blocks_at_any_account_value(self):
        row, draft = clean_pair()
        row["account_tier"] = "enterprise"
        row["seniority"] = "c_level"
        row["suppressed"] = True
        result = validate(row, draft)
        self.assertEqual(result["decision_tier"], "BLOCK_DO_NOT_SEND")
        self.assertEqual(result["status"], "FAIL")

    def test_major_holds_for_rewrite(self):
        row, draft = clean_pair()
        draft["footer"] = "Alex Demo, Strata Demo, 1 Demo Street, Lagos."
        result = validate(row, draft)
        self.assertEqual(result["decision_tier"], "HOLD_REWRITE")

    def test_minor_only_sends_after_fixes(self):
        row, draft = clean_pair()
        draft["text"] += " Just checking in on this."
        result = validate(row, draft)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["decision_tier"], "SEND_AFTER_MINOR_FIXES")

    def test_reply_and_brand_risk_rise_with_fact_errors(self):
        row, draft = clean_pair()
        draft["text"] = draft["text"].replace(
            "Worth a short look",
            "Your team of 240 people would feel that gap. Worth a short look")
        result = validate(row, draft)
        commercial = result["commercial"]
        self.assertGreater(commercial["reply_risk"]["expected_reply_drag_points"], 0)
        self.assertGreater(commercial["brand_risk"]["score"], 0)
        # "feel" must not trigger the price-term rule on the substring "fee".
        rules = [f["rule"] for f in result["findings"]]
        self.assertNotIn("commercial_terms_approved", rules)

    def test_deliverability_exposure_scales_with_volume(self):
        row, draft = clean_pair()
        row["infrastructure"]["spf"] = "fail"
        small = validate(row, draft)["commercial"]["deliverability_cost"]
        row["mailbox"]["planned_volume"] = 1000
        row["mailbox"]["daily_cap"] = 2000
        large = validate(row, draft)["commercial"]["deliverability_cost"]
        self.assertGreater(large["expected_proxy_events_at_volume"],
                           small["expected_proxy_events_at_volume"])
        self.assertGreater(large["domain_rewarm_delay_days_if_burned"], 0)

    def test_fix_priority_prefers_valuable_accounts(self):
        pairs = []
        for tier, seniority in (("smb", "ic"), ("enterprise", "c_level")):
            row, draft = clean_pair()
            row["account_tier"] = tier
            row["seniority"] = seniority
            draft["text"] = draft["text"].replace(
                "Worth a short look",
                "Your team of 240 people would feel that gap. Worth a short look")
            draft["id"] = f"draft-{tier}"
            pairs.append((row, draft, validate(row, draft)))
        queue = prioritise(pairs)["fix_queue"]
        self.assertEqual(queue[0]["draft_id"], "draft-enterprise")

    def test_assumptions_are_labelled_illustrative(self):
        row, draft = clean_pair()
        commercial = assess(row, validate(row, draft))
        self.assertIn("illustrative", commercial["assumptions_label"])

    def test_threshold_sensitivity_shows_severity_value(self):
        labelled = []
        for draft_id in ("draft-pass-hiring-a", "draft-fail-suppressed"):
            draft = DRAFTS[draft_id]
            row = ROWS[draft["row_id"]]
            expected = "PASS" if "pass" in draft_id else "FAIL"
            labelled.append((expected, validate(row, draft)))
        table = threshold_sensitivity(labelled, thresholds=(75,))
        self.assertEqual(table[0]["severity_gated_defective_sent"], 0)
        # The suppressed draft scores 85, so a score-only gate at 75 sends it.
        self.assertEqual(table[0]["score_only_defective_sent"], 1)


class TestVariantBodyConstancy(unittest.TestCase):
    def test_subject_test_with_body_change_fails(self):
        row, draft = clean_pair()
        variant_b = copy.deepcopy(draft)
        variant_b["id"] = "variant-b"
        variant_b["subject"] = "A different subject line"
        variant_b["text"] = variant_b["text"].replace(
            "named accounts", "named target accounts")
        outcome = validate_variants(
            row, [draft, variant_b], test_variable="subject",
            winner_metric="positive_reply_rate", planned_sample=600)
        self.assertEqual(outcome["status"], "FAIL")
        rules = [f["rule"] for f in outcome["experiment_findings"]]
        self.assertIn("body_held_constant", rules)

    def test_every_finding_carries_a_fix(self):
        for draft in DRAFTS.values():
            result = validate(ROWS[draft["row_id"]], draft)
            for finding in result["findings"]:
                self.assertTrue(finding["fix"],
                                f"{draft['id']} {finding['rule']} has no fix")


class TestSyntheticDataset(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows, cls.drafts, cls.manifest = generate()
        cls.row_by_id = {r["row_id"]: r for r in cls.rows}

    def test_dataset_is_hundreds_of_rows_and_drafts(self):
        self.assertGreaterEqual(len(self.rows), 400)
        self.assertGreaterEqual(len(self.drafts), 700)

    def test_dataset_covers_segments(self):
        self.assertEqual(len(self.manifest["industries"]), 8)
        self.assertEqual(len(self.manifest["signal_types"]), 8)
        self.assertEqual(len(self.manifest["seniorities"]), 5)
        self.assertEqual(len(self.manifest["account_tiers"]), 3)

    def test_every_defect_class_present(self):
        present = {d["defect"] for d in self.drafts}
        for defect in DEFECTS:
            self.assertIn(defect, present)
        self.assertIn("clean", present)

    def test_all_domains_are_invalid_tld(self):
        for row in self.rows:
            self.assertTrue(row["domain"].endswith(".invalid"))

    def test_labels_match_gate_on_every_draft(self):
        mismatches = []
        for draft in self.drafts:
            result = validate(self.row_by_id[draft["row_id"]], draft)
            if result["status"] != draft["expected_status"]:
                mismatches.append(draft["id"])
        self.assertEqual(mismatches, [])

    def test_minor_only_defects_still_pass(self):
        for draft in self.drafts:
            if draft["defect"] in ("generic_flattery", "catch_all_domain",
                                   "bump_language", "emoji_heavy",
                                   "long_subject"):
                result = validate(self.row_by_id[draft["row_id"]], draft)
                self.assertEqual(result["status"], "PASS", draft["id"])
                self.assertEqual(result["decision_tier"],
                                 "SEND_AFTER_MINOR_FIXES", draft["id"])

    def test_generation_is_deterministic(self):
        rows_again, drafts_again, _ = generate()
        self.assertEqual(rows_again, self.rows)
        self.assertEqual(drafts_again, self.drafts)


if __name__ == "__main__":
    unittest.main()


class TestReviewHardening(unittest.TestCase):
    """Regression tests from an independent Claude Code review pass."""

    def test_invented_event_in_prose_blocks_despite_clean_claims(self):
        row, draft = clean_pair()
        draft["text"] = draft["text"].replace(
            "Worth a short look",
            "Congrats on closing your Series B funding round. Worth a short look")
        result = validate(row, draft)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("event_language_supported",
                      [f["rule"] for f in result["findings"]])

    def test_missing_send_state_fails_closed(self):
        for field in ("suppressed", "opted_out", "lawful_basis", "email",
                      "email_status", "infrastructure", "mailbox",
                      "reference_date"):
            row, draft = clean_pair()
            row.pop(field, None)
            result = validate(row, draft)
            self.assertEqual(result["status"], "FAIL", field)

    def test_string_false_is_not_consent_or_warmup(self):
        row, draft = clean_pair()
        row["consent_required"] = "true"
        row["consent_recorded"] = "false"
        self.assertEqual(validate(row, draft)["status"], "FAIL")
        row, draft = clean_pair()
        row["mailbox"]["warmup_complete"] = "false"
        self.assertEqual(validate(row, draft)["status"], "FAIL")

    def test_allowed_numbers_scalar_and_null_do_not_crash(self):
        row, draft = clean_pair()
        row["allowed_numbers"] = "3"
        self.assertEqual(validate(row, draft)["status"], "PASS")
        row["allowed_numbers"] = None
        validate(row, draft)  # must not raise

    def test_natural_date_and_one_idiom_pass(self):
        row, draft = clean_pair()
        draft["text"] = draft["text"].replace("2026-12-01", "1 December")
        draft["text"] = draft["text"].replace(
            "Worth a short look",
            "That keeps ownership in one place. Worth a short look")
        self.assertEqual(validate(row, draft)["status"], "PASS")

    def test_accented_greeting_passes(self):
        row, draft = clean_pair()
        row["person_name"] = "José Demo"
        draft["claims"]["person_name"] = "José Demo"
        draft["tokens"]["first_name"] = "José"
        draft["text"] = draft["text"].replace("Hi Maya,", "Hi José,")
        draft["text"] = draft["text"].replace("Maya", "José")
        self.assertEqual(validate(row, draft)["status"], "PASS")

    def test_threaded_followup_may_use_re_subject(self):
        row, draft = clean_pair()
        draft["touch_number"] = 2
        draft["subject"] = "Re: ExampleCo platform hiring"
        self.assertEqual(validate(row, draft)["status"], "PASS")

    def test_footer_token_blocks(self):
        row, draft = clean_pair()
        draft["footer"] += " Sent by {FirstName}."
        self.assertEqual(validate(row, draft)["status"], "FAIL")

    def test_superlative_fails_even_with_approved_proof(self):
        row, draft = clean_pair()
        row["allowed_proof"] = ["approved case study"]
        draft["text"] = draft["text"].replace(
            "Worth a short look",
            "Results are guaranteed. Worth a short look")
        self.assertEqual(validate(row, draft)["status"], "FAIL")

    def test_segment_word_is_not_a_tool_claim(self):
        row, draft = clean_pair()
        draft["text"] = draft["text"].replace(
            "Worth a short look",
            "Owners can be set by segment. Worth a short look")
        self.assertEqual(validate(row, draft)["status"], "PASS")

    def test_germany_row_needs_consent(self):
        row, draft = clean_pair()
        row["region"] = "Germany"
        self.assertEqual(validate(row, draft)["status"], "FAIL")
        row["consent_recorded"] = True
        self.assertEqual(validate(row, draft)["status"], "PASS")

    def test_suppressed_goes_to_removal_queue_not_fix_queue(self):
        row, draft = clean_pair()
        row["suppressed"] = True
        queues = prioritise([(row, draft, validate(row, draft))])
        self.assertEqual(len(queues["removal_queue"]), 1)
        self.assertEqual(len(queues["fix_queue"]), 0)

    def test_cheaper_to_fix_flag_is_honest_arithmetic(self):
        row, draft = clean_pair()
        row["suppressed"] = True
        commercial = validate(row, draft)["commercial"]
        economics = commercial["fix_economics"]
        send_cost = commercial["deliverability_cost"][
            "send_anyway_cost_usd_illustrative"]
        self.assertGreater(send_cost, 0)
        self.assertEqual(
            economics["cheaper_to_fix_than_send_anyway"],
            economics["estimated_fix_cost_usd_illustrative"] <= send_cost)
