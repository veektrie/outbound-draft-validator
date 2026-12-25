"""Batch evaluation of the validator against the labelled synthetic set.

Run: python3 evaluate.py
Writes reports/evaluation_report.md and reports/evaluation_summary.json.

Honesty note: labels are known by construction, because each defect was
injected deliberately. This measures rule coverage and gate behaviour at
volume. It does not measure accuracy on real outbound, and the report says
so wherever the numbers appear.
"""

import copy
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from commercial import prioritise, threshold_sensitivity
from validator import validate, validate_variants

BASE = Path(__file__).parent


def load():
    rows = {r["row_id"]: r for r in
            json.loads((BASE / "data/synthetic_rows.json").read_text())}
    drafts = json.loads((BASE / "data/synthetic_drafts.json").read_text())
    manifest = json.loads((BASE / "data/dataset_manifest.json").read_text())
    return rows, drafts, manifest


def segment_table(pairs, key):
    buckets = defaultdict(list)
    for row, draft, result in pairs:
        buckets[row.get(key, "unknown")].append(result)
    table = {}
    for name, results in sorted(buckets.items()):
        table[name] = {
            "drafts": len(results),
            "pass": sum(1 for r in results if r["status"] == "PASS"),
            "fail": sum(1 for r in results if r["status"] == "FAIL"),
            "mean_score": round(sum(r["score"] for r in results) / len(results), 1),
        }
    return table


def evaluate():
    rows, drafts, manifest = load()
    pairs = [(rows[d["row_id"]], d, validate(rows[d["row_id"]], d))
             for d in drafts]

    confusion = Counter((d["expected_status"], r["status"])
                        for _, d, r in pairs)
    tp = confusion[("FAIL", "FAIL")]
    fp = confusion[("PASS", "FAIL")]
    fn = confusion[("FAIL", "PASS")]
    tn = confusion[("PASS", "PASS")]

    per_defect = {}
    for defect in sorted({d["defect"] for _, d, _ in pairs}):
        subset = [(d, r) for _, d, r in pairs if d["defect"] == defect]
        per_defect[defect] = {
            "drafts": len(subset),
            "expected": subset[0][0]["expected_status"],
            "label_match": sum(1 for d, r in subset
                               if d["expected_status"] == r["status"]),
            "mean_score": round(sum(r["score"] for _, r in subset) / len(subset), 1),
        }

    rule_firings = Counter(f["rule"] for _, _, r in pairs for f in r["findings"])
    tiers = Counter(r["decision_tier"] for _, _, r in pairs)
    queues = prioritise(pairs)
    sensitivity = threshold_sensitivity(
        [(d["expected_status"], r) for _, d, r in pairs])

    # A/B design check at volume: 60 synthetic subject tests built from clean
    # drafts, plus 60 broken tests where the body also changes.
    clean = [(row, d) for row, d, r in pairs if d["defect"] == "clean"][:60]
    ab_clean_pass = 0
    ab_broken_caught = 0
    for row, draft in clean:
        variant_b = copy.deepcopy(draft)
        variant_b["id"] = draft["id"] + "-variant-b"
        variant_b["subject"] = "A different subject for the same account"
        outcome = validate_variants(
            row, [draft, variant_b], test_variable="subject",
            winner_metric="positive_reply_rate", planned_sample=4000)
        ab_clean_pass += outcome["status"] == "PASS"
        broken_b = copy.deepcopy(variant_b)
        # Rotate the hidden second change so the check is exercised on
        # opening, middle, and CTA edits, not one repeated word swap.
        edits = [
            ("named owners", "named account owners"),
            ("saw ", "noticed "),
            ("Worth a short look", "Worth a brief look"),
            ("next step", "next action"),
        ]
        old_text, new_text = edits[ab_clean_pass % len(edits)]
        broken_b["text"] = broken_b["text"].replace(old_text, new_text)
        outcome = validate_variants(
            row, [draft, broken_b], test_variable="subject",
            winner_metric="positive_reply_rate", planned_sample=4000)
        ab_broken_caught += outcome["status"] == "FAIL"

    # Rules that never fired are listed, not hidden. Coverage claims should
    # name their gaps.
    validator_source = (BASE / "validator.py").read_text()
    all_rules = set(re.findall(
        r'f\.(?:blocker|major|minor)\("([a-z_]+)"', validator_source))
    never_fired = sorted(all_rules - set(rule_firings))

    held = [r for _, _, r in pairs if r["status"] == "FAIL"]
    summary = {
        "label": "synthetic dummy data only, labels known by construction, "
                 "not a real-world accuracy claim",
        "rows": len(rows),
        "drafts": len(drafts),
        "manifest": manifest,
        "confusion": {
            "labelled_fail_caught": tp,
            "labelled_pass_held": fp,
            "labelled_fail_sent": fn,
            "labelled_pass_sent": tn,
            "fail_detection_rate": round(tp / (tp + fn), 4) if tp + fn else None,
            "clean_pass_rate": round(tn / (tn + fp), 4) if tn + fp else None,
        },
        "decision_tiers": dict(sorted(tiers.items())),
        "per_defect": per_defect,
        "rule_firings": dict(rule_firings.most_common()),
        "rules_never_fired": never_fired,
        "segments": {
            key: segment_table(pairs, key)
            for key in ("industry", "signal_type", "account_tier", "seniority")
        },
        "threshold_sensitivity": sensitivity,
        "ab_variant_checks": {
            "clean_subject_tests": len(clean),
            "clean_subject_tests_passed": ab_clean_pass,
            "broken_two_variable_tests": len(clean),
            "broken_two_variable_tests_caught": ab_broken_caught,
        },
        "commercial_aggregates_illustrative": {
            "held_drafts": len(held),
            "estimated_fix_minutes_total": sum(
                r["commercial"]["fix_economics"]["estimated_fix_minutes"]
                for r in held),
            "estimated_fix_cost_usd_total": round(sum(
                r["commercial"]["fix_economics"]
                ["estimated_fix_cost_usd_illustrative"] for r in held), 2),
            "send_anyway_cost_usd_total": round(sum(
                r["commercial"]["deliverability_cost"]
                ["send_anyway_cost_usd_illustrative"] for r in held), 2),
            "labelled_clean_held": fp,
            "false_hold_cost_usd_illustrative": round(fp * 120, 2),
            "removal_queue_size": len(queues["removal_queue"]),
            "note": "illustrative dummy unit costs from commercial.py, "
                    "replace with internal figures before operational use",
        },
        "fix_queue_top_10": queues["fix_queue"][:10],
        "send_queue_top_10": queues["send_queue"][:10],
    }
    return summary


def render_markdown(summary):
    c = summary["confusion"]
    lines = [
        "# Evaluation report: outbound draft validator",
        "",
        "Synthetic dummy data only. Companies, people, and domains are "
        "invented, domains use .invalid, and every draft label is known by "
        "construction because defects were injected deliberately. These "
        "numbers measure rule coverage and gate behaviour at volume. They do "
        "not measure accuracy on real outbound.",
        "",
        "## Scale",
        "",
        f"- Source rows: {summary['rows']}",
        f"- Drafts evaluated: {summary['drafts']}",
        f"- Industries: {len(summary['manifest']['industries'])}, "
        f"signal types: {len(summary['manifest']['signal_types'])}, "
        f"seniorities: {len(summary['manifest']['seniorities'])}, "
        f"account tiers: {len(summary['manifest']['account_tiers'])}, "
        f"regions: {len(summary['manifest']['regions'])}",
        f"- Defect classes: {len(summary['per_defect']) - 1} plus clean",
        "",
        "## Gate behaviour against labels",
        "",
        f"- Labelled FAIL caught: {c['labelled_fail_caught']}",
        f"- Labelled FAIL sent: {c['labelled_fail_sent']}",
        f"- Labelled PASS sent: {c['labelled_pass_sent']}",
        f"- Labelled PASS held: {c['labelled_pass_held']}",
        f"- Fail detection rate: {c['fail_detection_rate']}",
        f"- Clean pass rate: {c['clean_pass_rate']}",
        "",
        "Minor-only defects (flattery, catch-all domain, bump language, "
        "emoji, long subject) are labelled PASS. The gate deducts and "
        "surfaces them without blocking, which is the commercial call: rep "
        "time is worth more than a perfect subject line.",
        "",
        "## Decision tiers",
        "",
    ]
    for tier, count in summary["decision_tiers"].items():
        lines.append(f"- {tier}: {count}")
    lines += ["", "## Per-defect results", "",
              "| Defect | Drafts | Expected | Label match | Mean score |",
              "|--------|--------|----------|-------------|------------|"]
    for defect, stats in summary["per_defect"].items():
        lines.append(f"| {defect} | {stats['drafts']} | {stats['expected']} "
                     f"| {stats['label_match']} | {stats['mean_score']} |")
    lines += ["", "## Threshold sensitivity: why severity beats score alone", "",
              "Most defective drafts still score 85 or more, because one "
              "blocker in an otherwise clean draft only costs its category "
              "points. A score-only gate ships them at any threshold a team "
              "would tolerate. Severity failing a draft at any score is "
              "what closes that hole.",
              "",
              "| Score threshold | Score-only sends | Defective sent "
              "(score-only) | Severity-gated sends | Defective sent "
              "(gated) | Clean held by score |",
              "|-----------------|------------------|-------------------"
              "-------|----------------------|--------------------"
              "-|---------------------|"]
    for row in summary["threshold_sensitivity"]:
        lines.append(
            f"| {row['score_threshold']} | {row['score_only_would_send']} | "
            f"{row['score_only_defective_sent']} | "
            f"{row['severity_gated_would_send']} | "
            f"{row['severity_gated_defective_sent']} | "
            f"{row['labelled_clean_held_by_score']} |")
    ab = summary["ab_variant_checks"]
    agg = summary["commercial_aggregates_illustrative"]
    lines += [
        "", "## A/B variant design checks", "",
        f"- Clean subject tests passed: {ab['clean_subject_tests_passed']}"
        f"/{ab['clean_subject_tests']}",
        f"- Two-variable tests caught: "
        f"{ab['broken_two_variable_tests_caught']}"
        f"/{ab['broken_two_variable_tests']}",
        "", "## Commercial aggregates (illustrative dummy unit costs)", "",
        f"- Held drafts: {agg['held_drafts']}",
        f"- Estimated fix time: {agg['estimated_fix_minutes_total']} minutes",
        f"- Estimated fix cost: USD {agg['estimated_fix_cost_usd_total']}",
        f"- Send-anyway deliverability cost proxy: "
        f"USD {agg['send_anyway_cost_usd_total']}",
        "",
        "Unit costs live in commercial.py as stated assumptions. Replace "
        "them with internal reply, bounce, complaint, and mailbox figures "
        "before using any of this operationally.",
        "", "## Fix queue, top 10 by priority", "",
        "Value at stake times defect load, discounted by fix time. Account "
        "value orders the queue. It never overrides the gate.",
        "",
    ]
    for entry in summary["fix_queue_top_10"]:
        lines.append(
            f"- {entry['draft_id']} ({entry['company']}, "
            f"{entry['account_tier']}, {entry['seniority']}) "
            f"priority {entry['fix_priority']}, score {entry['score']}: "
            f"{entry['top_fix']}")
    lines += ["", "## Rules that never fired in this evaluation", "",
              "Listed so coverage claims name their gaps. These rules are "
              "covered by unit tests in test_validator.py instead.", ""]
    for rule in summary["rules_never_fired"]:
        lines.append(f"- {rule}")
    lines += ["", "## Rule firings", ""]
    for rule, count in summary["rule_firings"].items():
        lines.append(f"- {rule}: {count}")
    lines.append("")
    return "\n".join(lines)


def main():
    summary = evaluate()
    reports = BASE / "reports"
    reports.mkdir(exist_ok=True)
    (reports / "evaluation_summary.json").write_text(
        json.dumps(summary, indent=1) + "\n")
    (reports / "evaluation_report.md").write_text(render_markdown(summary))
    c = summary["confusion"]
    print(f"rows {summary['rows']} drafts {summary['drafts']} "
          f"fail caught {c['labelled_fail_caught']} "
          f"fail sent {c['labelled_fail_sent']} "
          f"pass sent {c['labelled_pass_sent']} "
          f"pass held {c['labelled_pass_held']}")
    print("wrote reports/evaluation_report.md and "
          "reports/evaluation_summary.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
