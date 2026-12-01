"""Chat UI checks. Agent responses are explicit fixtures, not model evaluations."""

import base64
import copy
import json
import time

from playwright.sync_api import expect


def check_chat(page, base, output):
    page.locator('[data-page="workspace"]').click()
    page.locator("#mode").select_option("live")
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aRfoAAAAASUVORK5CYII="
    )
    with page.expect_file_chooser() as chooser:
        page.locator("#attach-file").click()
    chooser.value.set_files({"name": "chat-attachment.png", "mimeType": "image/png", "buffer": png})
    expect(page.locator("#media-inputs")).to_contain_text("chat-attachment.png")
    expect(page.locator("#media-inputs img")).to_be_visible()
    assert page.locator("#media-inputs img").evaluate("img => img.complete && img.naturalWidth > 0")
    page.screenshot(path=str(output / "chat-attachment.png"), full_page=True)
    page.locator("[data-remove-media]").click()
    expect(page.locator("#media-inputs .media-input")).to_have_count(0)
    page.locator("#open-settings").click()
    page.locator("label:has(#use-cache) .hint-label").focus()
    expect(page.locator("#option-tooltip")).to_contain_text("相同输入前缀")
    page.keyboard.press("Escape")
    expect(page.locator("#request-settings")).not_to_be_visible()
    # An interrupted stream must retain text already delivered to the chat.
    def broken_stream(route):
        events = [
            {"type": "accepted", "data": {}},
            {"type": "delta", "data": {"text": "已经收到的部分回答。"}},
            {"type": "error", "stage": "execution", "data": {"message": "合成测试：流式连接中断"}},
        ]
        route.fulfill(
            status=200, content_type="application/x-ndjson",
            body="\n".join(json.dumps({
                **event, "sequence": index, "elapsed_ms": index,
                "request_id": "b" * 24,
            }) for index, event in enumerate(events, 1)) + "\n",
        )

    page.route("**/api/gateway/runs", broken_stream)
    page.locator("#task").fill("验证中断时保留已收到的回答。")
    page.locator("#run").click()
    expect(page.locator("#run")).to_be_enabled()
    expect(page.locator("#response")).to_contain_text("已经收到的部分回答。")
    expect(page.locator("#response .chat-error")).to_contain_text("流式连接中断")
    page.unroute("**/api/gateway/runs", broken_stream)
    catalog = page.request.get(base + "/api/gateway/agent/scenarios").json()
    catalog["configured"] = True
    jobs, submissions = {}, []

    def fixture(route):
        request = route.request
        path = request.url.split("/api/gateway/agent/")[1]
        if path == "scenarios":
            value = catalog
        elif path == "jobs" and request.method == "POST":
            body = request.post_data_json
            submissions.append(body)
            scenario = next(s for s in catalog["items"] if s["id"] == body["scenario_id"])
            turn = len(jobs) + 1
            job_id = f"{turn:024x}"
            jobs[job_id] = {
                "id": job_id, "session_id": "a" * 24, "scenario_id": scenario["id"],
                "industry": scenario["industry"], "turn": turn, "prompt": body["prompt"],
                "status": "running", "created_at": int(time.time() * 1000),
                "routing_preferences": body["routing_preferences"],
                "steps": [{"step": 1, "phase": "assessing", "status": "started"}],
            }
            value = copy.deepcopy(jobs[job_id])
        elif path.startswith("jobs/"):
            job = jobs[path.split("/")[-1]]
            job.update(
                status="completed", finished_at=int(time.time() * 1000),
                answer=f"[合成Agent界面测试] 第{job['turn']}轮已完成，查询到可用库存35件。",
                metrics={"model_calls": 2, "tool_calls": 1, "model_switches": 1},
                context_messages=(job["turn"] - 1) * 2,
                steps=[
                    {"step": 1, "phase": "completed", "status": "completed",
                     "model_id": "amazon.nova-lite-v1:0", "stop_reason": "tool_use",
                     "decision_mode": "two_stage", "assessment_ms": 3, "selection_ms": 4,
                     "model_decision_ms": 7, "model_decision_calls": 2, "target_ms": 125},
                    {"step": 2, "phase": "completed", "status": "completed",
                     "model_id": "amazon.nova-pro-v1:0", "stop_reason": "end_turn",
                     "decision_mode": "two_stage", "assessment_ms": 4, "selection_ms": 6,
                     "model_decision_ms": 10, "model_decision_calls": 2,
                     "model_changed": True, "previous_model_id": "amazon.nova-lite-v1:0"},
                ],
                events=[{"type": "tool_result", "name": "lookup_inventory",
                         "status": "completed", "elapsed_ms": 12,
                         "arguments": {"sku": "A"}, "result": {"available": 35}}],
            )
            value = job
        elif path == "jobs":
            value = {"items": list(reversed(list(jobs.values())))}
        else:
            raise AssertionError(path)
        route.fulfill(status=200, content_type="application/json", body=json.dumps(value))

    page.route("**/api/gateway/agent/**", fixture)
    page.reload()
    expect(page.locator("#app")).to_be_visible()
    page.locator('[data-page="agents"]').click()
    expect(page.locator("#agent-prompt")).to_be_empty()
    page.locator("#agent-open-templates").click()
    page.locator("[data-agent-turn]").first.click()
    expect(page.locator("#agent-template-dialog")).not_to_be_visible()
    first_prompt = page.locator("#agent-prompt").input_value()
    assert first_prompt
    page.locator("#agent-send").click()
    expect(page.locator("#agent-result")).to_contain_text("判断需求")
    expect(page.locator("#agent-send")).to_be_enabled(timeout=10000)
    expect(page.locator("#agent-chat")).to_contain_text(first_prompt)
    expect(page.locator("#agent-chat")).to_contain_text("[合成Agent界面测试]")
    expect(page.locator("#agent-chat [data-agent-message]")).to_have_count(1)
    expect(page.locator("#agent-result")).to_contain_text("lookup_inventory")
    expect(page.locator("#agent-result")).to_contain_text("两阶段决策")
    expect(page.locator("#agent-result")).to_contain_text("已切换模型")
    expect(page.locator("#agent-prompt")).to_be_empty()
    page.locator("#agent-prompt").fill("请只总结结论，不添加新事实。")
    page.locator("#agent-prompt").press("Control+Enter")
    expect(page.locator("#agent-chat [data-agent-message]")).to_have_count(2)
    expect(page.locator("#agent-send")).to_be_enabled(timeout=10000)
    assert submissions[0]["session_id"] is None
    assert submissions[1]["session_id"] == "a" * 24
    expect(page.locator("#agent-chat")).to_contain_text("第2轮已完成")
    page.screenshot(path=str(output / "agent-chat.png"), full_page=True)
    page.locator("#agent-new").click()
    expect(page.locator("#agent-chat [data-agent-message]")).to_have_count(0)
    page.locator(".agent-history-panel > summary").click()
    page.locator('[data-agent-job="000000000000000000000002"]').click()
    expect(page.locator("#agent-chat [data-agent-message]")).to_have_count(2)
    expect(page.locator("#agent-chat")).to_contain_text("第1轮已完成")
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=str(output / "agent-mobile.png"), full_page=True)
    page.set_viewport_size({"width": 1440, "height": 1100})
    page.locator('[data-page="workspace"]').click()
    (output / "chat-checks.json").write_text(json.dumps({
        "fixture": "local private media upload; intercepted synthetic Agent responses",
        "checks": [
            "attachment picker, private upload, preview, filename and removal",
            "settings hidden by default; hover and keyboard hints; Escape closes dialog",
            "editable templates and free input",
            "user and streamed answers without duplicate current history",
            "session changes clear the current turn",
            "interrupted stream keeps partial answer alongside the error",
            "Agent progressive routing, model change and tool results",
            "Agent keyboard submit, retained session and two visible turns",
            "Agent history restores both previous turns",
            "mobile Agent layout without horizontal overflow",
        ],
        "agent_fixture_submissions": len(submissions), "real_model_calls": 0,
    }, ensure_ascii=False, indent=2) + "\n")
