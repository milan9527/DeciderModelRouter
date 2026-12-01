"""Bounded live module audit. Uses disposable users; never edits existing accounts.

Requires AWS access to the named admin secret. Writes synthetic request evidence,
never credentials. Each failed check is retained and independent checks continue.
This is integration acceptance, not a routing accuracy benchmark or load test.
"""

import argparse
import hashlib
import json
import secrets
import sys
import time
from pathlib import Path
from uuid import uuid4

import boto3
import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

def main():
    from app.gateway_store import clean
    from app.industry_scenarios import SCENARIOS

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="https://d3eipg2g3l3an3.cloudfront.net")
    parser.add_argument("--secret", default="DeciderModelRouter/admin-credentials")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--only", action="append", help="Run named checks and their prerequisites (repeatable)")
    args = parser.parse_args()
    if args.only:
        dependencies = {
            "request-boundaries": ["route-liquid"],
            "memory-followup": ["memory-first"],
            "cache-followup": ["cache-first"],
            "history-performance-and-review": ["text-streaming"],
            "live-browser": ["memory-first", "memory-followup"],
            "agent-retail-followup": ["agent-retail"],
        }
        selected = set(args.only)
        for name in list(selected):
            if name.startswith("media-") and name != "media-upload-download-isolation":
                selected.add("media-upload-download-isolation")
        while True:
            expanded = selected | {d for n in selected for d in dependencies.get(n, [])}
            if expanded == selected:
                break
            selected = expanded
        args.only = sorted(selected)
    args.output.mkdir(parents=True, exist_ok=False)
    report = {"scope": "live module acceptance, synthetic data, no accuracy claims",
              "selected_checks": args.only, "completed": False, "checks": []}

    def save(name, data):
        (args.output / (name + ".json")).write_text(
            json.dumps(clean(data), ensure_ascii=False, indent=2) + "\n")

    def check(name, action):
        if args.only and name not in args.only and not name.startswith("cleanup-"):
            return None
        print("START " + name, flush=True)
        try:
            data = action()
            row = {"name": name, "passed": True, "details": data}
        except Exception as exc:
            row = {"name": name, "passed": False, "error": f"{type(exc).__name__}: {exc}"[:4000]}
        report["checks"].append(row)
        save("verification", report)
        print(json.dumps(row, ensure_ascii=False), flush=True)
        return row.get("details")

    def expect(value, message):
        if not value:
            raise AssertionError(message)

    def call(client, method, path, *, status=200, **kwargs):
        response = client.request(method, path, **kwargs)
        expect(response.status_code == status,
               f"{method} {path}: HTTP {response.status_code}, expected {status}; {response.text[:700]}")
        return response.json() if response.content else None

    def client():
        return httpx.Client(base_url=args.base, timeout=240, trust_env=False,
                            headers={"X-Decider-Client": "web"})

    credentials = json.loads(boto3.client("secretsmanager", region_name="us-east-1").get_secret_value(
        SecretId=args.secret)["SecretString"])
    admin, user, other = client(), client(), client()
    accounts = []
    refs, runs, jobs = {}, {}, {}
    try:
        call(admin, "POST", "/api/auth/login", json=credentials)
        for connection in (user, other):
            account = {"username": "audit-" + secrets.token_hex(5), "password": secrets.token_urlsafe(24)}
            call(admin, "POST", "/api/gateway/users", status=201, json={**account, "admin": False})
            accounts.append(account)
            call(connection, "POST", "/api/auth/login", json=account)
        catalog = call(user, "GET", "/api/gateway/catalog")
        versions = {k: catalog[k] for k in ("catalog_version", "ranking_version", "policy_version")}
        report["versions"] = versions
        save("catalog", catalog)

        def infrastructure():
            states = {p: call(user, "GET", "/api/gateway/status?provider=" + p)
                      for p in ("liquid", "decider", "h2o")}
            expect(all(s["decision"]["connected"] and s["api"] == "ready" for s in states.values()), states)
            expect(len(catalog["models"]) > 20 and len(catalog["examples"]) > 20, "Empty catalog/templates")
            return {"states": states, "models": len(catalog["models"]), "templates": len(catalog["examples"])}

        check("infrastructure-and-catalog", infrastructure)
        check("ordinary-account-admin-denied", lambda: call(user, "GET", "/api/gateway/users", status=403))

        def session(title):
            return call(user, "POST", "/api/gateway/sessions", status=201, json={"title": title})["id"]

        def run(name, task, *, provider="liquid", sid=None, execute=True, mode="live",
                expected=None, options=None, history=None):
            body = {**versions, "provider": provider, "mode": mode, "execute_target": execute,
                    "client_request_id": uuid4().hex, "session_id": sid or session("模块验收 · " + name),
                    "session": {"use_history": False, "stream": True, **(options or {})},
                    "task": {"routing_preferences": {"expected_output_tokens": 128, "max_output_tokens": 4096},
                             **task}}
            if history is not None:
                body["history"] = history
            with user.stream("POST", "/api/gateway/runs", json=body) as response:
                if response.status_code != 200:
                    raise AssertionError(f"Run HTTP {response.status_code}: {response.read()[:500]}")
                events = [json.loads(line) for line in response.iter_lines() if line.strip()]
            save(name, {"request": body, "events": events})
            route = next((e["data"] for e in events if e["type"] == "route"), {})
            output = next((e["data"] for e in events if e.get("stage") == "execution"
                           and e.get("status") == "completed"), {})
            row = {"id": events[0]["request_id"], "session_id": body["session_id"],
                   "status": events[-1]["data"].get("status"), "terminal": events[-1]["type"],
                   "workflow": route.get("steps", [{}])[0].get("choice"),
                   "output": output, "route": route,
                   "deltas": sum(e["type"] == "delta" for e in events),
                   "context": next((e["data"] for e in events if e["type"] == "context"), {}),
                   "body": body}
            runs[name] = row
            detail = call(user, "GET", "/api/gateway/history/" + row["id"])
            expect(detail["events"] == clean(events), "Stored events differ from emitted events")
            expect(events[-1]["type"] == "completed", events[-1])
            if expected:
                expect(row["status"] == expected, row["status"])
            elif execute:
                expect(row["status"] == "executed" and output.get("complete"), output or events[-1])
            for artifact in output.get("artifacts", []):
                response = user.get(artifact["url"])
                expect(response.status_code == 200, "Artifact download failed")
                expect(hashlib.sha256(response.content).hexdigest() == artifact["sha256"], "Artifact digest mismatch")
                call(other, "GET", artifact["url"], status=404)
            selection = route.get("steps", [{}, {}])[-1].get("selection", {})
            return {"id": row["id"], "status": row["status"], "model": output.get("model_id"),
                    "workflow": row["workflow"], "text": output.get("text"),
                    "deltas": row["deltas"], "cache": output.get("cache"),
                    "decision_ms": selection.get("decision_ms"),
                    "decision_calls": len(selection.get("decision_calls", [])),
                    "artifact_count": len(output.get("artifacts", [])),
                    "retry_count": output.get("retry_count"), "fallback_count": output.get("fallback_count")}

        for provider in ("liquid", "decider", "h2o"):
            check("route-" + provider, lambda p=provider: run(
                "route-" + p, {"text": "请只回复模块测试通过。"}, provider=p, execute=False))
        check("replay", lambda: run("replay", {"text": "Write a Python addition function."},
                                   mode="replay", execute=False))
        check("no-eligible-model", lambda: run("no-eligible-model", {
            "text": "Hello", "routing_preferences": {"allowed_models": []}},
            execute=False, expected="no_route"))

        def payload_boundaries():
            body = runs["route-liquid"]["body"]
            call(user, "POST", "/api/gateway/runs", status=409, json=body)
            call(user, "POST", "/api/gateway/runs", status=422,
                 json={**body, "mode": "replay", "execute_target": True, "client_request_id": uuid4().hex})
            call(user, "POST", "/api/gateway/runs", status=409,
                 json={**body, "catalog_version": "stale-audit-version", "client_request_id": uuid4().hex})
            return {"duplicate": 409, "invalid_replay": 422, "stale_catalog": 409}

        check("request-boundaries", payload_boundaries)
        check("text-streaming", lambda: run("text-streaming", {"text": "请只回复：模块测试通过。"}))
        check("text-nonstream", lambda: run("text-nonstream", {"text": 'Return only JSON: {"sum":7}'},
                                            options={"stream": False}))

        pinned = {"expected_output_tokens": 128, "max_output_tokens": 1024,
                  "allowed_models": ["amazon.nova-micro-v1:0"], "benchmark_release": "2025-04-02"}
        memory_sid = session("模块验收 · 记忆")
        check("memory-first", lambda: run("memory-first", {
            "text": "Remember the project code ORBIT-742. Reply only ACK."},
            sid=memory_sid, options={"use_history": True}))

        def memory():
            result = run("memory-followup", {"text": "What project code did I give you? Reply only the code."},
                         sid=memory_sid, options={"use_history": True})
            expect("ORBIT-742" in (result["text"] or ""), result)
            expect(runs["memory-followup"]["context"]["history_turns"] == 1, "History not carried")
            return result

        check("memory-followup", memory)
        reference = "Reference catalog. The project code is ORBIT-742.\n" + "\n".join(
            f"Item {i:03d}: sample record alpha beta gamma delta." for i in range(160))
        cache_sid = session("模块验收 · 缓存")
        check("cache-first", lambda: run("cache-first", {
            "text": "From the reference catalog, reply only with the project code.", "routing_preferences": pinned},
            provider="h2o", sid=cache_sid, history=[{"role": "user", "text": reference},
                                   {"role": "assistant", "text": "I will use this reference catalog."}]))

        def cache():
            result = run("cache-followup", {"text": "Repeat only that project code.", "routing_preferences": pinned},
                         provider="h2o", sid=cache_sid, options={"use_history": True})
            expect((result["cache"] or {}).get("read_tokens", 0) > 0, "No cache hit observed")
            expect("ORBIT-742" in (result["text"] or ""), result)
            return result

        check("cache-followup", cache)
        def new_conversation():
            result = run("new-session", {
                "text": "If I have given no project code in this conversation, reply only NEW."},
                options={"use_history": True})
            expect(result["text"].strip() == "NEW", result)
            expect(runs["new-session"]["context"]["history_turns"] == 0, "New session inherited history")
            return result

        check("new-session", new_conversation)

        def upload():
            for kind, filename, mime in (("image", "red.png", "image/png"), ("audio", "speech.wav", "audio/wav"),
                                         ("video", "flower.mp4", "video/mp4")):
                raw = (ROOT / "app/evaluation_assets" / filename).read_bytes()
                asset = call(user, "POST", "/api/gateway/media", content=raw,
                             headers={"Content-Type": mime})
                refs[kind] = [{"id": asset["id"], "kind": kind}]
                response = user.get(asset["url"])
                expect(response.content == raw and "no-store" in response.headers["cache-control"], filename)
                call(other, "GET", asset["url"], status=404)
            return {k: v for k, v in refs.items()}

        check("media-upload-download-isolation", upload)
        media_cases = [
            ("vision", {"text": "What is the main color? Reply with one color word.", "attachments": refs.get("image", [])}),
            ("video", {"text": "Describe this video in one sentence.", "attachments": refs.get("video", [])}),
            ("audio", {"text": "Transcribe the spoken words.", "attachments": refs.get("audio", [])}),
            ("speech", {"text": "Read aloud: Hello, welcome to the model gateway.", "output_modality": "audio"}),
            ("embedding", {"text": "A dog is an animal.", "output_modality": "embedding"}),
            ("rerank", {"text": "Which animal barks?", "output_modality": "rerank",
                        "media_options": {"documents": ["Cats meow.", "Dogs bark.", "Birds sing."]}}),
            ("image-edit", {"text": "Remove the background.", "attachments": refs.get("image", []),
                            "output_modality": "image", "media_options": {"image_operation": "remove_background"}}),
        ]
        for name, task in media_cases:
            check("media-" + name, lambda n=name, t=task: run("media-" + n, t))
        for modality in ("image", "video"):
            check("unsupported-" + modality, lambda m=modality: run(
                "unsupported-" + m, {"text": "Generate a flower.", "output_modality": m},
                execute=False, expected="no_route"))

        def poll(path, name, deadline=650):
            stop = time.monotonic() + deadline
            while time.monotonic() < stop:
                job = call(user, "GET", path)
                if job["status"] != "running":
                    save(name, job)
                    return job
                time.sleep(2)
            raise TimeoutError(path)

        def classification():
            cases = call(user, "GET", "/api/gateway/evaluations/cases")
            job = call(user, "POST", "/api/gateway/evaluations", status=202,
                       json={"providers": ["liquid", "decider", "h2o"], "case_ids": [cases["items"][0]["id"]]})
            jobs["classification"] = job["id"]
            job = poll("/api/gateway/evaluations/" + job["id"], "classification", 180)
            expect(job["status"] == "completed" and len(job["results"]) == 3, job)
            expect(all(r["status"] == "completed" for r in job["results"]), job["results"])
            call(other, "GET", "/api/gateway/evaluations/" + job["id"], status=404)
            return {"id": job["id"], "summary": job["summary"], "target_model_calls": job["target_model_calls"]}

        check("classification-evaluation", classification)

        def effect():
            job = call(user, "POST", "/api/gateway/effects", status=202, json={
                "providers": ["liquid"], "max_target_calls": 1, "max_output_tokens": 4096,
                "custom_cases": [{"title": "模块验收精确回复", "task": {"text": "Reply only AUDIT_OK."},
                                  "rubric": "Output exactly AUDIT_OK.", "expected_text": "AUDIT_OK"}]})
            jobs["effect"] = job["id"]
            job = poll("/api/gateway/effects/" + job["id"], "effect", 240)
            expect(job["status"] == "completed" and len(job["results"]) == 1, job)
            row = job["results"][0]
            expect(row["status"] == "completed" and row["grade"]["status"] == "pass",
                   {"status": row["status"], "grade": row["grade"], "error": row.get("error")})
            reviewed = call(user, "POST", f"/api/gateway/effects/{job['id']}/reviews/{row['id']}", json={
                "status": "pass", "method": "assistant_review",
                "reason": "Synthetic acceptance output inspected against the exact expected AUDIT_OK string."})
            call(other, "GET", "/api/gateway/effects/" + job["id"], status=404)
            return {"id": job["id"], "summary": job["summary"], "review_saved": bool(reviewed)}

        check("effect-evaluation-and-review", effect)

        def agent(item, followup=None):
            name = "agent-" + item["id"] + ("-followup" if followup else "")
            body = {"scenario_id": item["id"], "client_request_id": uuid4().hex,
                    "prompt": item["turns"][3] if followup else item["turns"][0],
                    "routing_preferences": {"cost_tier": "medium", "max_output_tokens": 16384}}
            if followup:
                body["session_id"] = followup
            job = call(user, "POST", "/api/gateway/agent/jobs", status=202, json=body)
            jobs[name] = job["id"]
            job = poll("/api/gateway/agent/jobs/" + job["id"], name)
            expect(job["status"] == "completed" and job.get("answer"), job.get("error", job["status"]))
            expect(job["metrics"]["model_calls"] >= 1, "Missing model calls")
            if not followup:
                expect(job["metrics"]["tool_calls"] >= 1, "No real tool call")
            expect(all(s.get("decision_mode") == "two_stage" for s in job["steps"]), "Unexpected decision mode")
            call(other, "GET", "/api/gateway/agent/jobs/" + job["id"], status=404)
            return {"id": job["id"], "session_id": job["session_id"],
                    "metrics": job["metrics"], "answer": job["answer"],
                    "models": [s.get("model_id") for s in job["steps"]]}

        for item in SCENARIOS:
            result = check("agent-" + item["id"], lambda i=item: agent(i))
            if item["id"] == "retail" and result:
                check("agent-retail-followup", lambda i=item, sid=result["session_id"]: agent(i, sid))

        def history():
            first = runs["text-streaming"]
            call(other, "GET", "/api/gateway/history/" + first["id"], status=404)
            call(other, "POST", "/api/gateway/sessions/" + first["session_id"],
                 status=404, json={"title": "forbidden"})
            renamed = call(user, "POST", "/api/gateway/sessions/" + first["session_id"],
                           json={"title": "模块验收 · 已重命名"})
            stats = call(user, "GET", "/api/gateway/performance")
            save("performance", stats)
            reviewed = call(user, "POST", "/api/gateway/history/" + first["id"] + "/review", json={
                "passed": True, "rubric": "回复模块测试通过", "notes": "Synthetic module acceptance."})
            listed = call(user, "GET", "/api/gateway/history?limit=1")
            expect(listed["next_cursor"], "Missing history pagination")
            page2 = call(user, "GET", "/api/gateway/history", params={"limit": 1, "cursor": listed["next_cursor"]})
            expect(page2["items"][0]["id"] != listed["items"][0]["id"], "Pagination repeated a row")
            return {"renamed": renamed["title"], "review": reviewed, "pagination": True, "statistics": stats}

        check("history-performance-and-review", history)
        check("live-browser", lambda: browser_check(args.base, accounts[0], args.output, runs, jobs))

        def account_lifecycle():
            fresh = secrets.token_urlsafe(24)
            call(user, "POST", "/api/gateway/account/password",
                 json={"current_password": accounts[0]["password"], "new_password": fresh})
            call(user, "GET", "/api/gateway/account", status=401)
            call(user, "POST", "/api/auth/login", json={"username": accounts[0]["username"], "password": fresh})
            reset = secrets.token_urlsafe(24)
            call(admin, "POST", "/api/gateway/users/" + accounts[0]["username"],
                 json={"enabled": True, "new_password": reset})
            call(user, "GET", "/api/gateway/account", status=401)
            call(user, "POST", "/api/auth/login", json={"username": accounts[0]["username"], "password": reset})
            call(admin, "POST", "/api/gateway/users/" + accounts[0]["username"], json={"enabled": False})
            call(user, "GET", "/api/gateway/account", status=401)
            return {"password_change": True, "admin_reset": True, "disable_invalidates_session": True}

        check("account-lifecycle", account_lifecycle)
        report["completed"] = True
    finally:
        # Only accounts created by this invocation are ever disabled.
        for account in accounts:
            check("cleanup-" + account["username"], lambda a=account: call(
                admin, "POST", "/api/gateway/users/" + a["username"], json={"enabled": False}))
        for connection in (user, other, admin):
            try:
                connection.post("/api/auth/logout", json={})
            finally:
                connection.close()
        recorded = {c["name"] for c in report["checks"]}
        for name in set(args.only or []) - recorded:
            report["checks"].append({"name": name, "passed": False,
                                     "error": "Check not run: unknown name or prerequisite failed"})
        report["passed"] = report["completed"] and all(c["passed"] for c in report["checks"])
        save("verification", report)
    return 0 if report["passed"] else 1


def browser_check(base, credentials, output, runs, jobs):
    from playwright.sync_api import expect, sync_playwright

    errors, failed_requests, pages = [], [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 1000})
        response = context.request.post(base + "/api/auth/login", data=credentials,
                                        headers={"X-Decider-Client": "web"})
        assert response.ok
        page = context.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("response", lambda r: failed_requests.append({"url": r.url, "status": r.status})
                if r.status >= 400 and "/api/" in r.url else None)
        page.goto(base)
        expect(page.locator("#app")).to_be_visible()
        for name in ("workspace", "models", "agents", "performance", "evaluations", "account"):
            page.locator(f'[data-page="{name}"]').click()
            page.wait_for_timeout(1200)
            page.screenshot(path=str(output / f"live-{name}.png"), full_page=True)
            pages.append(name)
        page.locator('[data-page="workspace"]').click()
        conversation = runs.get("memory-followup")
        if not conversation or conversation["status"] != "executed":
            conversation = runs["text-streaming"]
        text = "ORBIT-742" if conversation is runs.get("memory-followup") else "模块测试通过"
        page.locator("#session-select").select_option(conversation["session_id"])
        expect(page.locator("#conversation-thread")).to_contain_text(text)
        page.reload()
        expect(page.locator("#session-select")).to_have_value(conversation["session_id"])
        expect(page.locator("#conversation-thread")).to_contain_text(text)
        page.locator("#open-settings").click()
        expect(page.locator("#request-settings")).to_be_visible()
        page.locator('label:has(#use-history) .hint-label').hover()
        expect(page.locator("#option-tooltip")).to_contain_text("连续追问")
        page.locator("#request-settings [data-close-dialog]").first.click()
        page.locator("#open-templates").click()
        expect(page.locator("#template-dialog")).to_be_visible()
        page.locator("#examples button[data-example]").first.click()
        expect(page.locator("#template-dialog")).not_to_be_visible()
        page.locator("#media-upload").set_input_files(str(ROOT / "app/evaluation_assets/red.png"))
        expect(page.locator("#media-inputs")).to_contain_text("red.png")
        expect(page.locator("#media-inputs img")).to_be_visible()
        page.locator("[data-remove-media]").click()
        expect(page.locator("#media-inputs .media-input")).to_have_count(0)
        page.locator('[data-page="performance"]').click()
        page.locator("#history-scope").select_option("session")
        page.locator(f'[data-run="{conversation["id"]}"]').click()
        expect(page.locator("#history-detail-content")).to_contain_text(text)
        exports = []

        def download(selector, kind):
            with page.expect_download() as downloaded:
                page.locator(selector).click()
            raw = Path(downloaded.value.path()).read_text()
            data = json.loads(raw)
            assert "route_token" not in raw and "callback_token" not in raw
            assert data["id"]
            exports.append(kind)

        download("#history-export", "history")
        page.locator("#close-history-detail").click()
        page.locator('[data-page="evaluations"]').click()
        for kind, selector, button in (
            ("effect", "data-effect", "#export-effect"),
            ("classification", "data-evaluation", "#export-evaluation"),
        ):
            if kind in jobs:
                page.locator(f'[{selector}="{jobs[kind]}"]').click()
                download(button, kind)
        if jobs.get("agent-retail-followup"):
            page.locator('[data-page="agents"]').click()
            page.locator(".agent-history-panel summary").click()
            page.locator(f'[data-agent-job="{jobs["agent-retail-followup"]}"]').click()
            expect(page.locator("#agent-chat [data-agent-message]")).to_have_count(2)
            expect(page.locator("#agent-chat .chat-message")).to_have_count(4)
            expect(page.locator("#agent-chat")).to_contain_text("O101")
            expect(page.locator("#agent-result")).to_contain_text("决策")
            page.screenshot(path=str(output / "live-agent-history.png"), full_page=True)
        page.set_viewport_size({"width": 390, "height": 844})
        for name in pages:
            page.locator(f'[data-page="{name}"]').click()
            page.wait_for_timeout(300)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name
        page.screenshot(path=str(output / "live-mobile.png"), full_page=True)
        assert not errors, errors
        assert not failed_requests, failed_requests
        context.request.post(base + "/api/auth/logout", data={}, headers={"X-Decider-Client": "web"})
        browser.close()
    return {"pages": pages, "browser_errors": errors, "failed_api_requests": failed_requests,
            "mobile_overflow": False, "additional_model_calls": 0, "exports": exports,
            "attachment_preview_and_removal": True, "session_restored_after_reload": True,
            "agent_history_loaded": bool(jobs.get("agent-retail-followup"))}


if __name__ == "__main__":
    raise SystemExit(main())
