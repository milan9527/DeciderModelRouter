"""Offline broad-suite report: quality and decision-stage latency stay separate."""

import argparse
from collections import Counter, defaultdict
from pathlib import Path

from app.gateway_store import percentile
from scripts.run_online_quality import read, save
from scripts.summarize_latency_quality import counts as legacy_counts
from scripts.summarize_latency_quality import verify_review


def counts(rows):
    result = legacy_counts(rows)
    # Multi-turn items share context. Do not attach an independent-Bernoulli CI.
    result.pop("wilson_95_percent", None)
    return result


def stats(values):
    xs = [x for x in values if isinstance(x, (int, float))]
    return {"n": len(xs), **{name: percentile(xs, q) for name, q in (
        ("p50_ms", .5), ("p95_ms", .95), ("p99_ms", .99),
    )}, "max_ms": max(xs) if xs else None}


def timing(histories):
    rows, calls, membership, abstentions, decision_errors = [], [], [], [], []
    for h in histories:
        service = defaultdict(list)
        reroute_ms = 0
        recorded_profile = False
        for e in h.get("events", []):
            if e.get("type") == "error" and e.get("stage") in {"classification", "selection"}:
                decision_errors.append({"run_id": h["id"], "stage": e["stage"], "error": e.get("data")})
            s = (e.get("data") or {}).get("selection") or {}
            if e.get("stage") == "selection" and e.get("status") == "completed":
                selected = s.get("selected_candidate_id")
                if selected:
                    membership.append(selected in {c["candidate_id"] for c in s["candidates"]})
                else:
                    abstentions.append({"run_id": h["id"], "candidate_count": s.get("candidate_count"),
                                        "reason": s.get("reason")})
                decision_calls = s.get("decision_calls", [])
            elif e.get("type") == "reroute":
                decision_calls = e["data"].get("decision_calls", [])
                reroute_ms += e["data"].get("model_decision_ms") or 0
            else:
                continue
            for call in decision_calls:
                mode = call.get("mode")
                recorded_profile |= mode == "profile"
                t = call.get("timings") or {}
                call_row = {"run_id": h["id"], "mode": mode, "model": call.get("model"),
                            "service_ms": t.get("service_reported_ms"),
                            "forward_passes": t.get("forward_passes"),
                            "input_tokens": (call.get("usage") or {}).get("input_tokens"),
                            "adapter": call.get("selection_adapter")}
                calls.append(call_row)
                if isinstance(call_row["service_ms"], (float, int)):
                    service[mode].append(call_row["service_ms"])
        assessment = next((e["data"] for e in h.get("events", [])
                           if e.get("stage") == "classification" and e.get("status") == "completed"), {})
        if assessment and not recorded_profile:
            t = assessment.get("timings") or {}
            calls.append({
                "run_id": h["id"], "mode": "profile", "model": assessment.get("model"),
                "service_ms": t.get("service_reported_ms"), "forward_passes": t.get("forward_passes"),
                "input_tokens": (assessment.get("usage") or {}).get("input_tokens"),
                "adapter": assessment.get("selection_adapter"),
            })
            if isinstance(t.get("service_reported_ms"), (int, float)):
                service["profile"].append(t["service_reported_ms"])
        rows.append({
            "run_id": h["id"], "status": h.get("status"),
            "assessment_ms": h.get("assessment_ms", (assessment.get("timings") or {}).get("backend_total_ms")),
            "selection_ms": h["selection_ms"] + reroute_ms if h.get("selection_ms") is not None else None,
            "total_ms": h.get("model_decision_ms"),
            "assessment_service_ms": sum(service["profile"]) if service["profile"] else None,
            "selection_service_ms": sum(service["selection"]) if service["selection"] else None,
            "total_service_ms": sum(service["profile"] + service["selection"])
            if service["profile"] and service["selection"] else None,
        })
    return {
        "scope": "Only decision-model stages; no full gateway, target generation, or HTTP end-to-end latency.",
        "histories": len(histories), "calls": len(calls),
        "call_count_scope": "Recorded completed inference calls; an HTTP failure may have unknown forward execution.",
        "forward_passes": sum(c["forward_passes"] or 0 for c in calls),
        "phase_call": {k: stats([r[k + "_ms"] for r in rows]) for k in ("assessment", "selection", "total")},
        "service": {k: stats([r[k + "_service_ms"] for r in rows]) for k in ("assessment", "selection", "total")},
        "membership": {"passed": sum(membership), "checked": len(membership)},
        "abstentions": abstentions,
        "decision_errors": decision_errors,
        "missing_decision_timing_histories": sum(r["total_ms"] is None for r in rows),
        "history_status_counts": dict(Counter(h.get("status") for h in histories)),
        "retry_count": sum(h.get("retry_count") or 0 for h in histories),
        "fallback_count": sum(h.get("fallback_count") or 0 for h in histories),
        "rows": rows, "decision_calls": calls,
    }


def group(case):
    cid = case["id"]
    if cid.startswith("biz-"):
        return "24类业务"
    if cid.startswith("gen-"):
        return "通用任务"
    if cid.startswith("code-"):
        return "代码功能"
    if cid.startswith("multi-"):
        return "连续对话"
    return "多模态与检索"


def ordinary(folder, cases, reviews):
    result = []
    for case in cases:
        cid = case["id"]
        path = folder / "base" / (cid + ".json.gz")
        raw = read(path) if path.exists() else {}
        text = raw.get("output", {}).get("text", "")
        review = reviews.get(cid, raw.get("grade", {"status": "unmeasured"}))
        code = folder / "code-checks" / (cid + ".json")
        if code.exists():
            review = read(code)
        verify_review(review, text)
        status, content = review["status"], review.get("content_status", review["status"])
        if raw.get("status") != "completed":
            status = content = "fail" if raw else "unmeasured"
        expected = case.get("expected_profile", {})
        actual = raw.get("route", {}).get("profile") or {}
        fit = {k: actual[k] in allowed for k, allowed in expected.items() if k in actual}
        result.append({
            "case_id": cid, "category": group(case), "subcategory": case["category"],
            "status": status, "content_status": content, "execution_status": raw.get("status", "unmeasured"),
            "online_status": raw.get("online_status"),
            "profile_checks": fit, "profile": actual, "expected_profile": expected,
            "model": raw.get("route", {}).get("selection", {}).get("selected_model_id"),
            "run_id": raw.get("run_id"), "review": review,
            "route_reason": raw.get("route", {}).get("selection", {}).get("reason"),
            "candidate_count": raw.get("route", {}).get("selection", {}).get("candidate_count"),
            "errors": raw.get("errors") or raw.get("error"),
            "reference_cost_usd": raw.get("output", {}).get("observed_reference_cost_usd"),
        })
    return result


def agents(folder, scenarios, reviews):
    rows, chains = [], []
    for scenario in scenarios:
        path = folder / "industries" / (scenario["id"] + ".json.gz")
        raw = read(path) if path.exists() else {}
        turns = {t["number"]: t for t in raw.get("turns", [])}
        models = []
        chain = []
        for i, judge in enumerate(scenario["turn_judges"], 1):
            cid = f"agent-{scenario['id']}-{i}"
            turn = turns.get(i, {})
            review = reviews.get(cid, turn.get("grade", {"status": "unmeasured"}))
            verify_review(review, turn.get("answer", ""))
            status, content = review["status"], review.get("content_status", review["status"])
            tool_count = (turn.get("metrics") or {}).get("tool_calls")
            tool_ok = (tool_count is not None and tool_count > 0) if judge.get("requires_tools") else (
                tool_count == 0 if judge.get("no_tools") else True)
            if not tool_ok:
                status = "fail"
            if turn.get("status") != "completed":
                status = content = "fail" if turn else "unmeasured"
            mids = [s.get("model_id") for s in turn.get("steps", []) if s.get("model_id")]
            decision_ms = [s.get("model_decision_ms") for s in turn.get("steps", [])]
            models += mids
            row = {
                "case_id": cid, "category": "真实Agent多轮", "subcategory": scenario["industry"],
                "turn_number": i,
                "status": status, "content_status": content, "execution_status": turn.get("status", "unmeasured"),
                "job_id": turn.get("job_id"), "review": review, "models": mids,
                "model_steps": len(turn.get("steps", [])), "tool_calls": tool_count,
                "decision_total_ms": sum(decision_ms) if decision_ms and
                all(isinstance(v, (int, float)) for v in decision_ms) else None,
                "tool_policy_pass": tool_ok, "error": turn.get("error"),
            }
            rows.append(row)
            chain.append(row)
        chains.append({
            "industry": scenario["id"], "all_turns_pass": all(r["status"] == "pass" for r in chain),
            "all_content_pass": all(r["content_status"] == "pass" for r in chain),
            "models": models, "switches": sum(a != b for a, b in zip(models, models[1:], strict=False)),
        })
    return rows, chains


def report(folder):
    suite = read(folder / "manifest.json")
    reviews = {r["case_id"]: r for r in read(folder / "reviews.json")} if (folder / "reviews.json").exists() else {}
    rows = ordinary(folder, suite["cases"], reviews)
    agent_rows, chains = agents(folder, suite["industries"], reviews)
    rows += agent_rows
    histories = [read(p) for p in sorted((folder / "history").glob("*.json.gz"))]
    base_runs = {r["run_id"] for r in rows if r.get("run_id")}
    perf = {name: timing(hs) for name, hs in {
        "all": histories, "ordinary": [h for h in histories if h["id"] in base_runs],
        "agent": [h for h in histories if h["id"] not in base_runs],
    }.items()}
    save(folder.parent / "decision-latency.json", perf)
    lookup = {c["id"]: c for c in suite["cases"]}
    control_cases = [lookup[cid] for cid in suite["paired_controls"]["case_ids"]]
    controls = {}
    for arm in suite["paired_controls"]["models"]:
        root = folder / "controls" / arm
        reviews_path = root / "reviews.json"
        arm_reviews = {r["case_id"]: r for r in read(reviews_path)} if reviews_path.exists() else {}
        result = ordinary(root, control_cases, arm_reviews)
        costs = [float(r["reference_cost_usd"]) for r in result if r["reference_cost_usd"] is not None]
        controls[arm] = {"overall": counts(result), "rows": result,
                         "known_reference_cost_usd": round(sum(costs), 9), "cost_known_items": len(costs)}
    paired_ids = suite["paired_controls"]["case_ids"]
    default = {r["case_id"]: r for r in rows if r["case_id"] in paired_ids}
    paired = {"default": counts(list(default.values())), "controls": controls}
    paired["default_fail_control_pass"] = [
        cid for cid in paired_ids if default[cid]["status"] == "fail"
        and any(next(r for r in arm["rows"] if r["case_id"] == cid)["status"] == "pass"
                for arm in controls.values())
    ]
    paired["lower_cost_passing_control"] = []
    for cid in paired_ids:
        original = default[cid]
        if original["status"] != "pass" or original["reference_cost_usd"] is None:
            continue
        alternatives = [
            {"arm": arm, "reference_cost_usd": r["reference_cost_usd"]}
            for arm, data in controls.items() for r in data["rows"]
            if r["case_id"] == cid and r["status"] == "pass" and r["reference_cost_usd"] is not None
            and float(r["reference_cost_usd"]) < float(original["reference_cost_usd"])
        ]
        if alternatives:
            paired["lower_cost_passing_control"].append({
                "case_id": cid, "default_reference_cost_usd": original["reference_cost_usd"],
                "alternatives": alternatives,
            })
    start = read(folder / "catalog-start.json.gz")
    end_path = folder / "catalog-end.json.gz"
    end = read(end_path) if end_path.exists() else {}
    labels = defaultdict(list)
    for row in rows:
        for k, v in row.get("profile_checks", {}).items():
            labels[k].append(v)
    cost = [float(h["reference_cost"]) for h in histories if h.get("reference_cost") is not None]
    summary = {
        "suite_version": suite["version"], "overall": counts(rows),
        "categories": {name: counts([r for r in rows if r["category"] == name])
                       for name in sorted({r["category"] for r in rows})},
        "business_categories": {name: counts([r for r in rows if r["subcategory"] == name and
                                             r["category"] == "24类业务"])
                                for name in sorted({r["subcategory"] for r in rows if r["category"] == "24类业务"})},
        "profile_checks": {k: {"passed": sum(v), "checked": len(v)} for k, v in labels.items()},
        "agent_chains": chains, "paired": paired,
        "agent_turn_decision_ms": stats([r["decision_total_ms"] for r in agent_rows]),
        "agent_by_turn": {
            str(i): {"quality": counts([r for r in agent_rows if r["turn_number"] == i]),
                     "decision_ms": stats([r["decision_total_ms"] for r in agent_rows if r["turn_number"] == i])}
            for i in range(1, 5)
        },
        "performance": {name: {k: v for k, v in p.items() if k not in {"rows", "decision_calls"}}
                        for name, p in perf.items()},
        "known_reference_cost_usd": round(sum(cost), 9), "cost_known_histories": len(cost),
        "model_counts": dict(Counter(h.get("model_id") for h in histories)),
        "catalog_stable": bool(end) and all(start[k] == end[k] for k in (
            "catalog_version", "ranking_version", "policy_version", "model_routing")),
        "routing": start["model_routing"], "rows": rows,
        "decision_models": dict(Counter(c["model"] for c in perf["all"]["decision_calls"])),
        "adapter_sha256": dict(Counter((c.get("adapter") or {}).get("sha256")
                                      for c in perf["all"]["decision_calls"])),
        "adapter_active_calls": dict(Counter(str((c.get("adapter") or {}).get("active"))
                                            for c in perf["all"]["decision_calls"])),
        "limits": suite["protocol"]["limits"] + [
            "Four frozen profile dimensions only; not complete seven-label accuracy.",
            "Control models are tested after the default arm, with rotating order within each pair.",
            "Open answers use unblinded assistant review, bound to output hashes.",
        ],
    }
    save(folder.parent / "summary.json", summary)
    lines = ["# 广泛场景逐项结果", "", "| 用例 | 严格 | 内容 | 执行 |", "|---|---|---|---|"]
    lines += [f"| {r['case_id']} | {r['status']} | {r['content_status']} | {r['execution_status']} |" for r in rows]
    (folder.parent / "cases.zh.md").write_text("\n".join(lines) + "\n")
    print(summary["overall"])
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", required=True, type=Path)
    args = p.parse_args()
    report(args.input)


if __name__ == "__main__":
    main()
