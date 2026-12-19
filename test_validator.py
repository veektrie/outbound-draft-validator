"""Tests for the outbound draft validator. Dummy data only."""
import copy
import json
import unittest
from pathlib import Path

from validator import validate

BASE = Path(__file__).parent
ROW = json.loads((BASE / "dummy_rows.json").read_text())[0]
DRAFTS = {d["id"]: d for d in json.loads((BASE / "dummy_drafts.json").read_text())}


class TestValidator(unittest.TestCase):
    def test_clean_draft_passes(self):
        result = validate(ROW, DRAFTS["draft-pass"])
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["reasons"], [])

    def test_invented_signal_fails(self):
        result = validate(ROW, DRAFTS["draft-fail-invented-signal"])
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("signal_type mismatch" in r for r in result["reasons"]))
        self.assertTrue(any("signal_date mismatch" in r for r in result["reasons"]))

    def test_invented_number_verified_email_and_price_fail(self):
        result = validate(ROW, DRAFTS["draft-fail-invented-number"])
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("unsupported number" in r for r in result["reasons"]))
        self.assertTrue(any("verified email" in r for r in result["reasons"]))
        self.assertTrue(any("price or teardown" in r for r in result["reasons"]))

    def test_missing_source_field_fails_closed(self):
        row = dict(ROW); row.pop("signal_type")
        result = validate(row, DRAFTS["draft-pass"])
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("source row missing signal_type" in r for r in result["reasons"]))

    def test_missing_claim_fails_closed(self):
        draft = copy.deepcopy(DRAFTS["draft-pass"]); draft["claims"].pop("person_title")
        result = validate(ROW, draft)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("person_title missing" in r for r in result["reasons"]))

    def test_empty_text_fails_closed(self):
        draft = copy.deepcopy(DRAFTS["draft-pass"]); draft["text"] = "  "
        self.assertEqual(validate(ROW, draft)["status"], "FAIL")

    def test_unsupported_number_word_fails(self):
        draft = copy.deepcopy(DRAFTS["draft-pass"])
        draft["text"] = "Maya, saw ExampleCo Demo is hiring platform engineers across five teams."
        result = validate(ROW, draft)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("number word" in r for r in result["reasons"]))

    def test_allowed_number_and_price_terms_pass_when_source_allows(self):
        row = dict(ROW); row["price_terms_allowed"] = True; row["email_verified"] = True
        draft = copy.deepcopy(DRAFTS["draft-pass"])
        draft["text"] = "Maya, ExampleCo Demo has 3 open roles and a verified email on file. Happy to share the price."
        self.assertEqual(validate(row, draft)["status"], "PASS")


if __name__ == "__main__":
    unittest.main(verbosity=2)
