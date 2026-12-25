"""Commercial risk layer for the outbound draft validator.

The validator answers "is this draft safe to send". This module answers the
questions a hiring manager or founder asks next: what does sending it anyway
put at risk, which held drafts are worth fixing first, and where should the
send threshold sit.

Every number here is a stated, replaceable assumption on synthetic data. The
unit costs and risk weights are illustrative dummy values chosen to make the
tradeoff arithmetic visible. They are not provider data, not client results,
and not a claim about any mailbox filter. A production version would replace
them with the team's own reply, bounce, complaint, and mailbox replacement
history per segment.
"""

# Illustrative dummy unit costs in USD, to be replaced with real internal
# figures before any operational use.
ASSUMPTIONS = {
    "label": "illustrative dummy assumptions, replace with internal data",
    "mailbox_replacement_usd": 60,
    "domain_rewarm_delay_days": 21,
    # Brand and reply harm are real send-anyway costs even when the
    # deliverability proxy is zero. A suppressed contact sent anyway is
    # not free just because the mailbox survives it.
    "brand_risk_point_usd": 25,
    "reply_drag_point_usd": 40,
    "false_hold_usd": 120,
    "rep_hour_usd": 45,
    "minutes_to_fix_minor": 3,
    "minutes_to_fix_major": 12,
    "minutes_to_fix_blocker": 20,
    # Proxy complaint-plus-bounce events per 1,000 sends contributed by each
    # deliverability finding severity. A ranking device, not a forecast.
    "deliverability_events_per_1000": {"blocker": 18.0, "major": 7.0, "minor": 1.5},
    # Reply-rate drag proxy: percentage points of expected positive replies
    # put at risk by each finding category and severity.
    "reply_drag_points": {
        "fact_accuracy": {"blocker": 2.4, "major": 1.2, "minor": 0.3},
        "personalisation": {"blocker": 1.8, "major": 1.0, "minor": 0.4},
        "deliverability": {"blocker": 1.5, "major": 0.8, "minor": 0.2},
        "readability": {"blocker": 0.8, "major": 0.5, "minor": 0.2},
        "cta": {"blocker": 1.0, "major": 0.9, "minor": 0.3},
        "compliance": {"blocker": 2.0, "major": 1.0, "minor": 0.2},
    },
    # Brand risk weight by category. A wrong fact or a fake thread reaches a
    # named human and gets remembered; a long sentence does not.
    "brand_risk_weight": {
        "fact_accuracy": 3.0,
        "compliance": 3.0,
        "personalisation": 2.0,
        "deliverability": 1.5,
        "cta": 0.7,
        "readability": 0.5,
    },
}

ACCOUNT_TIER_WEIGHT = {"enterprise": 3.0, "mid_market": 2.0, "smb": 1.0}
SENIORITY_WEIGHT = {
    "c_level": 1.6, "vp": 1.4, "director": 1.25, "manager": 1.0, "ic": 0.8,
}
SEVERITY_LOAD = {"blocker": 10.0, "major": 5.0, "minor": 1.0}

# Send tiers. The gate stays fail-closed: no tier below SEND_AFTER_MINOR_FIXES
# may send, whatever the account value. Value decides fix order, never
# whether a blocker ships.
TIERS = (
    "SEND",
    "SEND_AFTER_MINOR_FIXES",
    "HOLD_REWRITE",
    "BLOCK_DO_NOT_SEND",
)


def _band(value, cuts):
    """cuts is ascending (exclusive upper limit, label); last label is the top band."""
    for limit, label in cuts:
        if value < limit:
            return label
    return cuts[-1][1]


def assess(row, result, assumptions=ASSUMPTIONS):
    """Attach commercial risk, cost, and fix priority to a validator result."""
    findings = result.get("findings", [])
    counts = {s: sum(1 for f in findings if f["severity"] == s)
              for s in ("blocker", "major", "minor")}

    reply_drag = round(sum(
        assumptions["reply_drag_points"].get(f["category"], {}).get(f["severity"], 0.0)
        for f in findings), 2)
    brand_risk = round(sum(
        assumptions["brand_risk_weight"].get(f["category"], 1.0)
        * SEVERITY_LOAD[f["severity"]] / 10.0
        for f in findings), 2)

    deliverability_findings = [f for f in findings
                               if f["category"] == "deliverability"]
    events_per_1000 = round(sum(
        assumptions["deliverability_events_per_1000"][f["severity"]]
        for f in deliverability_findings), 2)
    mailbox = row.get("mailbox") or {}
    planned_volume = mailbox.get("planned_volume") or 0
    # Exposure scales with the volume this draft pattern would be sent at.
    # The same defect in a 25-send test and a 2,000-send blast is not the
    # same commercial event.
    expected_events_at_volume = round(events_per_1000 * planned_volume / 1000.0, 3)

    fix_minutes = (
        counts["blocker"] * assumptions["minutes_to_fix_blocker"]
        + counts["major"] * assumptions["minutes_to_fix_major"]
        + counts["minor"] * assumptions["minutes_to_fix_minor"])
    fix_cost_usd = round(fix_minutes / 60.0 * assumptions["rep_hour_usd"], 2)
    # Send-anyway cost has three parts: infrastructure exposure, brand
    # harm, and reply drag. Counting only the first made sending look
    # cheaper than fixing, which is how gates get switched off.
    infrastructure_cost = (
        expected_events_at_volume * assumptions["mailbox_replacement_usd"] / 10.0)
    brand_cost = brand_risk * assumptions["brand_risk_point_usd"]
    reply_cost = reply_drag * assumptions["reply_drag_point_usd"]
    send_anyway_cost_usd = round(
        infrastructure_cost + brand_cost + reply_cost, 2)

    tier_weight = ACCOUNT_TIER_WEIGHT.get(row.get("account_tier"), 1.0)
    seniority_weight = SENIORITY_WEIGHT.get(row.get("seniority"), 1.0)
    # Fix priority is recoverable account value discounted by fix time.
    # A more broken draft on the same account ranks lower, not higher,
    # because it takes longer to recover the same account.
    recoverable = 1.0 + 0.25 * (counts["blocker"] + counts["major"])
    priority = round(
        tier_weight * seniority_weight * recoverable
        / (1.0 + fix_minutes / 15.0), 3) if findings else 0.0

    if counts["blocker"]:
        tier = "BLOCK_DO_NOT_SEND"
    elif counts["major"] or result["score"] < 75:
        tier = "HOLD_REWRITE"
    elif counts["minor"]:
        tier = "SEND_AFTER_MINOR_FIXES"
    else:
        tier = "SEND"

    return {
        "decision_tier": tier,
        "reply_risk": {
            "expected_reply_drag_points": reply_drag,
            "band": _band(reply_drag, [(0.01, "none"), (1.0, "low"),
                                       (2.5, "medium"), (5.0, "high"), (float("inf"), "critical")]),
        },
        "brand_risk": {
            "score": brand_risk,
            "band": _band(brand_risk, [(0.01, "none"), (1.5, "low"),
                                       (4.0, "medium"), (8.0, "high"), (float("inf"), "critical")]),
        },
        "deliverability_cost": {
            "proxy_events_per_1000_sends": events_per_1000,
            "planned_volume": planned_volume,
            "expected_proxy_events_at_volume": expected_events_at_volume,
            "send_anyway_cost_usd_illustrative": send_anyway_cost_usd,
            "send_anyway_cost_breakdown_usd": {
                "infrastructure": round(infrastructure_cost, 2),
                "brand_harm": round(brand_cost, 2),
                "reply_drag": round(reply_cost, 2),
            },
            "domain_rewarm_delay_days_if_burned":
                assumptions["domain_rewarm_delay_days"] if events_per_1000 >= 18 else 0,
        },
        "fix_economics": {
            "estimated_fix_minutes": fix_minutes,
            "estimated_fix_cost_usd_illustrative": fix_cost_usd,
            "cheaper_to_fix_than_send_anyway": fix_cost_usd <= send_anyway_cost_usd,
        },
        "account_value_weight": round(tier_weight * seniority_weight, 3),
        "fix_priority": priority,
        "assumptions_label": assumptions["label"],
    }


def prioritise(pairs):
    """Rank (row, draft, result) triples into send and fix queues.

    Held drafts are ordered by fix priority, so the queue a rep works is the
    highest-value recoverable account first, not the order drafts arrived.
    Sendable drafts are ordered by score, strongest first, so a capped daily
    volume spends itself on the best drafts.
    """
    held, sendable, removal = [], [], []
    for row, draft, result in pairs:
        entry = {
            "draft_id": draft.get("id"),
            "company": row.get("company"),
            "account_tier": row.get("account_tier"),
            "seniority": row.get("seniority"),
            "score": result["score"],
            "decision_tier": result["commercial"]["decision_tier"],
            "fix_priority": result["commercial"]["fix_priority"],
            "top_fix": result["top_fixes"][0] if result["top_fixes"] else "",
        }
        # Suppressed and unconsented contacts are not fixable drafts. The
        # only correct action is removal, so they never enter the fix queue
        # a rep works for pipeline.
        removal_rules = {"not_suppressed", "consent_recorded",
                         "not_disposable_address"}
        if result["status"] == "PASS":
            sendable.append(entry)
        elif any(f["rule"] in removal_rules for f in result["findings"]):
            entry["action"] = "REMOVE_FROM_LIST"
            removal.append(entry)
        else:
            entry["action"] = "FIX"
            held.append(entry)
    held.sort(key=lambda e: (-e["fix_priority"], e["draft_id"] or ""))
    sendable.sort(key=lambda e: (-e["score"], e["draft_id"] or ""))
    removal.sort(key=lambda e: e["draft_id"] or "")
    return {"fix_queue": held, "send_queue": sendable,
            "removal_queue": removal}


def threshold_sensitivity(labelled_results, thresholds=(50, 60, 70, 75, 80, 90)):
    """Score-only gate versus severity-plus-score gate, against labels.

    Most defective drafts still score 85 or more, because one blocker in an
    otherwise clean draft only costs its category points. A score-only gate
    therefore ships them at any threshold a team would tolerate. This table
    makes that visible, which is the argument for severity failing a draft
    at any score. labelled_results is a list of (expected_status, result).
    """
    table = []
    for threshold in thresholds:
        score_only = [(exp, r) for exp, r in labelled_results
                      if r["score"] >= threshold]
        gated = [(exp, r) for exp, r in score_only
                 if not any(f["severity"] in ("blocker", "major")
                            for f in r["findings"])]
        table.append({
            "score_threshold": threshold,
            "score_only_would_send": len(score_only),
            "score_only_defective_sent":
                sum(1 for exp, _ in score_only if exp == "FAIL"),
            "severity_gated_would_send": len(gated),
            "severity_gated_defective_sent":
                sum(1 for exp, _ in gated if exp == "FAIL"),
            "labelled_clean_held_by_score":
                sum(1 for exp, r in labelled_results
                    if exp == "PASS" and r["score"] < threshold),
        })
    return table
