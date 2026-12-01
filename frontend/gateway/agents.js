import { decisionConfidenceHTML, selectionAdapterHTML } from "./decision-details.js";
import { nearBottom, scrollChat, resizeComposer } from "./chat-ui.js";
const $ = (s) => document.querySelector(s);
const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const ADVANCED_BILLING = "针对刚才T2重复计费，设计可落地的跨区域幂等方案：PostgreSQL是账务真源，Kafka至少一次投递，消费者可能在扣款提交后、ACK前崩溃。两个区域在网络分区时都可接收请求，相同tenant+event可能携带冲突金额，退款事件可早于扣款，旧事件在30天后重放，租户迁移期间有双写。明确线性化点、事务边界、隔离级别、outbox/inbox状态机与恢复顺序。证明任何故障交错下至多扣款一次且不会遗漏合法退款；说明不能同时保证的性质、如何检测和人工解决冲突。提供核心伪代码、两条反例执行轨迹、故障注入测试矩阵和不停止服务的迁移回滚方案。不要声称单个唯一索引就能保证外部支付exactly once。";

export class IndustryAgents {
  constructor({ api, esc, ms, usd, notify }) {
    Object.assign(this, { api, esc, ms, usd, notify, epoch: 0, busy: false });
    $("#agent-scenario").addEventListener("change", () => this.newSession());
    $("#agent-new").addEventListener("click", () => this.newSession());
    $("#agent-form").addEventListener("submit", (e) => { e.preventDefault(); this.execute(false); });
    $("#agent-run-all").addEventListener("click", () => this.execute(true));
    $("#agent-advanced").addEventListener("click", () => { $("#agent-prompt").value = ADVANCED_BILLING; $("#agent-template-dialog").close(); resizeComposer($("#agent-prompt")); });
    $("#agent-summary").addEventListener("click", () => {
      $("#agent-prompt").value = "请用一段120字以内的中文总结你上一条回答，只保留主要结论和限制条件，不添加任何新事实，不调用工具。";
      resizeComposer($("#agent-prompt"));
      $("#agent-prompt").focus();
    });
    $("#agent-turns").addEventListener("click", (e) => {
      const button = e.target.closest("[data-agent-turn]");
      if (button && !this.busy) {
        $("#agent-prompt").value = this.item.turns[Number(button.dataset.agentTurn)];
        $("#agent-template-dialog").close();
        resizeComposer($("#agent-prompt"));
        $("#agent-prompt").focus();
      }
    });
    $("#agent-history").addEventListener("click", (e) => {
      const button = e.target.closest("[data-agent-job]");
      if (button && !this.busy) this.load(button.dataset.agentJob).catch((e) => this.notify(e.message));
    });
  }
  reset() {
    this.epoch++;
    this.session = null;
    this.busy = false;
    this.catalog = null;
    this.jobs = [];
    this.historyItems = [];
    $("#agent-prompt").value = "";
    for (const id of ["agent-result", "agent-history", "agent-metrics", "agent-chat"]) $("#" + id).innerHTML = "";
  }
  async enter() {
    const epoch = this.epoch;
    const catalog = await this.api("/gateway/agent/scenarios");
    if (epoch !== this.epoch) return;
    this.catalog = catalog;
    $("#agent-scenario").innerHTML = catalog.items.map((s) =>
      `<option value="${this.esc(s.id)}">${this.esc(s.industry)} · ${this.esc(s.title)}</option>`).join("");
    $("#agent-runtime-state").textContent = catalog.configured
      ? "Liquid 决策模型 · 每次调用都先选模，再回答或使用工具"
      : "Agent服务尚未就绪";
    this.newSession();
    await this.history();
  }
  newSession() {
    if (this.busy || !this.catalog) return;
    this.navigation = (this.navigation || 0) + 1;
    this.session = null;
    this.jobs = [];
    this.item = this.catalog.items.find((s) => s.id === $("#agent-scenario").value);
    $("#agent-context").textContent = this.item.context;
    $("#agent-data").textContent = JSON.stringify(this.item.datasets, null, 2);
    $("#agent-policy").textContent = this.item.policy;
    $("#agent-acceptance").textContent = this.item.acceptance.join("；");
    $("#agent-turns").innerHTML = this.item.turns.map((t, i) =>
      `<button type="button" class="agent-turn" data-agent-turn="${i}"><strong>第 ${i + 1} 轮</strong><span>${this.esc(t)}</span></button>`).join("");
    $("#agent-prompt").value = "";
    $("#agent-advanced").hidden = this.item.id !== "saas";
    $("#agent-session-label").textContent = "新会话 · 可使用建议任务或输入自己的连续追问";
    $("#agent-result").innerHTML = "";
    $("#agent-metrics").innerHTML = "";
    $("#agent-chat").innerHTML = "";
    resizeComposer($("#agent-prompt"));
    this.controls();
  }
  controls() {
    for (const id of ["agent-send", "agent-run-all", "agent-new", "agent-scenario", "agent-prompt", "agent-budget", "agent-tier", "agent-advanced", "agent-summary", "agent-open-templates"])
      $("#" + id).disabled = this.busy || !this.catalog?.configured;
    $("#agent-summary").disabled ||= !this.session;
  }
  async execute(all) {
    if (this.busy) return;
    if (!all && !$("#agent-form").reportValidity()) return;
    for (const dialog of document.querySelectorAll("#agent-form dialog[open]")) dialog.close();
    this.busy = true; this.controls();
    const epoch = this.epoch;
    // A four-turn exercise always starts its own conversation.
    if (all) { this.session = null; this.jobs = []; }
    const prompts = all ? [...this.item.turns] : [$("#agent-prompt").value.trim()];
    try {
      for (let i = 0; i < prompts.length && epoch === this.epoch; i++) {
        if (!prompts[i]) throw new Error("请输入业务任务");
        $("#agent-session-label").textContent = all ? `正在验证第 ${i + 1} / 4 轮` : "Agent正在处理…";
        this.render({ id: "pending", prompt: prompts[i], turn: (this.jobs.at(-1)?.turn || 0) + 1,
          status: "running", created_at: Date.now(), industry: this.item.industry });
        scrollChat("#agent-chat-feed");
        const job = await this.api("/gateway/agent/jobs", {
          scenario_id: this.item.id, prompt: prompts[i], session_id: this.session,
          client_request_id: crypto.randomUUID(),
          routing_preferences: { cost_tier: $("#agent-tier").value, expected_output_tokens: 1024,
            max_output_tokens: Number($("#agent-budget").value) },
        });
        if (epoch !== this.epoch) return;
        this.jobs = this.jobs.filter((item) => item.id !== "pending");
        this.session = job.session_id;
        let current = job;
        while (epoch === this.epoch) {
          this.render(current);
          if (current.status !== "running") break;
          await delay(1500);
          if (epoch !== this.epoch) return;
          current = await this.api("/gateway/agent/jobs/" + job.id);
        }
        if (current.status !== "completed") throw new Error(current.error || "本轮未完成，已停止后续轮次");
      }
      if (epoch === this.epoch) {
        $("#agent-session-label").textContent = "会话已保留 · 可继续追问，模型会按新任务重新评估";
        $("#agent-prompt").value = "";
        resizeComposer($("#agent-prompt"));
      }
    } catch (error) {
      if (epoch === this.epoch) {
        const pending = this.jobs.find((item) => item.id === "pending");
        if (pending) this.render({ ...pending, status: "error", error: error.message, updated_at: Date.now() });
        this.notify(error.message);
      }
    } finally {
      if (epoch === this.epoch) {
        this.busy = false; this.controls();
        await this.history().catch((e) => this.notify(e.message));
      }
    }
  }
  render(job) {
    const follow = nearBottom("#agent-chat-feed");
    const index = this.jobs.findIndex((item) => item.id === job.id);
    if (index < 0) this.jobs.push(job); else this.jobs[index] = job;
    this.jobs = this.jobs.slice(-16);
    const states = { running: "处理中", completed: "已完成", error: "失败", interrupted: "已中断" };
    $("#agent-chat").innerHTML = this.jobs.map((item) => `<div class="conversation-turn" data-agent-message="${this.esc(item.id)}"><article class="chat-message user-message"><div class="message-avatar">你</div><div class="message-body"><div class="message-author">你 <span>第 ${item.turn} 轮</span></div><pre>${this.esc(item.prompt)}</pre></div></article>
      <article class="chat-message assistant-message"><div class="message-avatar">↔</div><div class="message-body"><div class="message-author"><strong>${this.esc(item.industry || this.item.industry)} Agent</strong><span>${this.esc(states[item.status] || item.status)}</span></div>${item.answer ? `<pre class="agent-answer">${this.esc(item.answer)}</pre>` : item.error ? `<p class="chat-error" role="alert">${this.esc(item.error)}</p>` : '<p class="typing-indicator"><i></i><i></i><i></i><span>正在分析任务，执行过程见右侧路由面板。</span></p>'}</div></article></div>`).join("");
    if (follow) scrollChat("#agent-chat-feed");
    const steps = job.steps || [], events = job.events || [], m = job.metrics || {};
    const metric = (title, value) => `<div class="metric"><div class="metric-label">${title}</div><div class="metric-value">${value ?? 0}</div></div>`;
    const end = job.finished_at || (job.status === "running" ? Date.now() : job.updated_at);
    $("#agent-metrics").innerHTML = metric("本轮模型调用", m.model_calls) + metric("工具调用", m.tool_calls)
      + metric("实际模型切换", m.model_switches) + metric("沿用配置次数", m.retained_calls)
      + metric("本轮总耗时", this.ms(Math.max(0, end - job.created_at))) + metric("缓存读取 tokens", m.cache_read_tokens);
    $("#agent-result").innerHTML = `<div class="panel-heading"><h2>第 ${job.turn} 轮 · 路由执行</h2><span class="badge">${this.esc(states[job.status] || job.status)}</span></div>
      ${steps.map((step) => `<article class="agent-step"><span class="step-status">步骤 ${step.step} · ${this.esc(({ preparing: "准备决策", assessing: "判断需求", selecting: "选择模型", selected: "已选模型", executing: "模型执行中" }[step.phase]) || step.stop_reason || step.status)}</span><strong>${this.esc(step.model_id || "等待选择模型")}</strong>
      <span>${step.model_changed ? "已切换模型" : step.stickiness?.retained ? "沿用模型" : "按本轮任务选择"} · ${step.decision_mode === "two_stage" ? "两阶段决策" : step.decision_mode === "joint" ? "联合决策" : "模型决策"}</span>
      <small>${this.esc(step.profile ? `${step.profile.workflow} · ${step.profile.difficulty}` : "")}</small><small>${this.esc(step.stickiness?.reason || step.error?.message || "")}</small>
      <small>决策 ${this.ms(step.model_decision_ms)} · 目标执行 ${this.ms(step.target_ms)}<br>参考费用 ${this.usd(step.reference_cost_usd)}</small>
      <details><summary>选型依据、决策耗时与用量</summary><p>${this.esc(step.selection_reason)}</p>${selectionAdapterHTML(step.selection_adapter, this.esc)}${decisionConfidenceHTML(step.decision_distribution, this.esc)}<p>需求判断 ${this.ms(step.assessment_ms)} · 模型选择 ${this.ms(step.selection_ms)} · ${step.model_decision_calls || 0} 次决策请求</p><pre>${this.esc(JSON.stringify({ previous_model_id: step.previous_model_id, configuration_id: step.configuration_id, configuration_changed: step.configuration_changed, usage: step.usage, cache: step.cache }, null, 2))}</pre></details></article>`).join("") || '<p class="empty-copy">等待Agent开始任务；每次模型调用前会先进行路由决策。</p>'}
      <details class="agent-tools" open><summary>工具调用与业务依据 · ${events.filter((e) => e.type === "tool_result").length} 条</summary>${events.filter((e) => e.type === "tool_result").map((event) => `<article><strong>${this.esc(event.name)} · ${this.esc(event.status)}</strong><small> ${this.ms(event.elapsed_ms)}</small><details><summary>查看输入与结果</summary><pre>${this.esc(JSON.stringify({ arguments: event.arguments, result: event.result }, null, 2))}</pre></details></article>`).join("") || '<p class="muted">本轮尚无工具结果。</p>'}</details>
      ${job.trimmed_turns ? `<p class="footnote">移除了较早的 ${job.trimmed_turns} 轮对话。</p>` : ""}
      ${job.context_messages != null ? `<p class="footnote">本轮带入 ${job.context_messages} 条历史消息。</p>` : ""}`;
  }
  async history() {
    if (!this.catalog) return;
    const epoch = this.epoch, data = await this.api("/gateway/agent/jobs");
    if (epoch !== this.epoch) return;
    this.historyItems = data.items;
    $("#agent-history").innerHTML = data.items.map((j) => `<button type="button" class="agent-history-row" data-agent-job="${this.esc(j.id)}">
      <strong>${this.esc(j.industry)} · 第 ${j.turn} 轮</strong><span>${this.esc(j.prompt)}</span>
      <small>${this.esc(new Date(j.created_at).toLocaleString("zh-CN"))} · ${this.esc(j.status)}</small></button>`).join("") ||
      '<p class="empty-copy">运行记录将按账户保存，刷新后仍可查看。</p>';
  }
  async load(id) {
    const epoch = this.epoch;
    const loadNumber = this.navigation = (this.navigation || 0) + 1;
    const job = await this.api("/gateway/agent/jobs/" + id);
    if (epoch !== this.epoch || loadNumber !== this.navigation) return;
    $("#agent-scenario").value = job.scenario_id;
    this.newSession();
    const navigation = this.navigation;
    this.session = job.session_id;
    const earlier = (this.historyItems || []).filter((item) => item.session_id === job.session_id
      && item.id !== job.id && item.created_at < job.created_at).sort((a, b) => a.created_at - b.created_at).slice(-15);
    const messages = await Promise.all(earlier.map((item) => this.api("/gateway/agent/jobs/" + item.id)));
    if (epoch !== this.epoch || navigation !== this.navigation) return;
    this.jobs = messages;
    $("#agent-budget").value = String(job.routing_preferences.max_output_tokens);
    $("#agent-tier").value = job.routing_preferences.cost_tier;
    $("#agent-session-label").textContent = "已载入该Agent会话，可继续追问";
    this.render(job);
    this.controls();
  }
}
