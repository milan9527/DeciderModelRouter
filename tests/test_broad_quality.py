import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from app.gateway import GatewayRun
from scripts.broad_business_cases import AGENT_CHECKS, build
from scripts.check_broad_code import REFERENCE
from scripts.run_online_quality import Evaluation, save
from scripts.summarize_broad_quality import ordinary, timing


def suite():
    snapshot = {"items": [{"id": key, "industry": key} for key in AGENT_CHECKS]}
    return build(snapshot)


def test_frozen_suite_inputs_and_comparison_membership():
    data = suite()
    assert len(data["cases"]) + sum(len(s["turns"]) for s in data["industries"]) == 184
    ids = {c["id"] for c in data["cases"]}
    assert set(data["paired_controls"]["case_ids"]) <= ids
    for c in data["cases"]:
        GatewayRun(task=c["task"], catalog_version="v", ranking_version="v", policy_version="v",
                   session=c["session"])
    rerank = next(c for c in data["cases"] if c["id"] == "media-rerank")
    assert len(rerank["task"]["media_options"]["documents"]) == 3


@pytest.mark.parametrize("kind,args,expected", [
    ("net_events", [[("A", "E", 2), ("A", "E", 2), ("B", "E", -1)]], 1),
    ("merge_windows", [[(3, 4), (1, 3), (7, 7)]], [[1, 4]]),
    ("allocate", [3, [("A", 2), ("A", 9), ("B", 2)]], {"A": 2, "B": 1}),
    ("invoice_total", [[(1, 5)], 10], 6),
    ("topological", [["B", "A", "C"], [("B", "A"), ("B", "A")]], ["B", "A", "C"]),
    ("overdue", [14, [(2, 5), (4, 7)], 8], 1),
    ("weighted_mean", [[(-1, 1), (0, 1)]], "-1/2"),
    ("balance_brackets", ["a([{}])"], True),
])
def test_independent_oracles(kind, args, expected):
    scope = {}
    exec(REFERENCE, scope)  # Trusted frozen oracle, never generated model output.
    assert scope["reference"](kind, args) == expected
    assert len(scope["samples"](kind)) >= 160


@pytest.mark.parametrize("kind,args", [
    ("net_events", [[("A", "E", 2), ("A", "E", 3)]]),
    ("allocate", [3, [("A", 2), ("A", -1)]]),
    ("topological", [["A", "B"], [("A", "B"), ("B", "A")]]),
    ("overdue", [10, [(4, 2)], 1]),
])
def test_oracles_reject_invalid_inputs(kind, args):
    scope = {}
    exec(REFERENCE, scope)
    with pytest.raises(ValueError):
        scope["reference"](kind, args)


def test_runner_preserves_declared_session_policy_and_never_resubmits(tmp_path):
    seen = []

    def transport(request):
        if request.method == "POST":
            seen.append(json.loads(request.content))
            return httpx.Response(200, text='{"request_id":"rid"}\n')
        return httpx.Response(200, json={
            "status": "executed", "session_id": "sid", "events": [{
                "stage": "execution", "status": "completed", "data": {"complete": True, "text": "7"},
            }],
        })

    async def run():
        path = tmp_path / "suite.json"
        save(path, {"cases": [], "industries": []})
        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(transport)) as client:
            runner = Evaluation(SimpleNamespace(output=tmp_path, suite=path), client)
            runner.catalog = {k: "v" for k in ("catalog_version", "ranking_version", "policy_version")}
            case = {"id": "sample", "task": {"text": "Return 7."},
                    "judge": {"kind": "number", "expected": 7},
                    "session": {"use_history": False, "stickiness": True, "fallback": True}}
            await runner.one(case)
            await runner.one(case)
    asyncio.run(run())
    assert len(seen) == 1
    assert seen[0]["session"]["fallback"] is True
    assert seen[0]["session"]["stickiness"] is True
    assert seen[0]["session"]["use_history"] is False


def test_latency_excludes_target_and_public_wall_time():
    histories = [{
        "id": "a", "status": "executed", "assessment_ms": 110, "selection_ms": 520,
        "model_decision_ms": 630, "route_ms": 8000, "target_ms": 90000, "total_ms": 98000,
        "events": [{"stage": "selection", "status": "completed", "data": {"selection": {
            "selected_candidate_id": "m", "candidates": [{"candidate_id": "m"}],
            "decision_calls": [
                {"mode": "profile", "timings": {"service_reported_ms": 100, "forward_passes": 1}},
                {"mode": "selection", "timings": {"service_reported_ms": 500, "forward_passes": 1}},
            ],
        }}}],
    }]
    r = timing(histories)
    assert r["phase_call"]["total"]["p95_ms"] == 630
    assert r["service"]["total"]["p95_ms"] == 600
    assert r["calls"] == r["forward_passes"] == 2


def test_missing_cases_and_failed_execution_cannot_be_counted_as_pass(tmp_path):
    case = {"id": "gen-missing", "category": "test", "expected_profile": {"workflow": ["reasoning"]}}
    row = ordinary(tmp_path, [case], {})[0]
    assert row["status"] == row["content_status"] == "unmeasured"
    save(tmp_path / "base" / "gen-missing.json.gz", {"status": "error", "grade": {"status": "pass"}})
    row = ordinary(tmp_path, [case], {})[0]
    assert row["status"] == row["content_status"] == "fail"


def test_failed_selection_preserves_completed_assessment_but_not_zero_latency():
    h = {"id": "failed", "status": "error", "events": [
        {"stage": "classification", "status": "completed", "data": {
            "model": "LiquidAI/d1-2B",
            "timings": {"service_reported_ms": 100, "backend_total_ms": 110, "forward_passes": 1},
        }},
        {"type": "error", "stage": "selection", "data": {"code": 503}},
    ]}
    result = timing([h])
    assert result["calls"] == 1
    assert result["phase_call"]["assessment"]["p50_ms"] == 110
    assert result["phase_call"]["total"]["n"] == 0
    assert result["service"]["total"]["p50_ms"] is None
    assert result["missing_decision_timing_histories"] == 1
    assert result["decision_errors"][0]["stage"] == "selection"
