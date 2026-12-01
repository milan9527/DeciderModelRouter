const $ = (selector) => document.querySelector(selector);

export function nearBottom(id = "#chat-feed") {
  const feed = $(id);
  return feed.scrollHeight - feed.scrollTop - feed.clientHeight < 100;
}

export function scrollChat(id = "#chat-feed") {
  const feed = $(id);
  feed.scrollTop = feed.scrollHeight;
}

export function updateWelcome() {
  $("#chat-welcome").hidden = !$("#current-turn").hidden || $("#conversation-thread").childElementCount > 0;
}

export function resizeComposer(input = $("#task")) {
  input.style.height = "auto";
  input.style.height = `${Math.min(160, Math.max(76, input.scrollHeight))}px`;
}

const hints = {
  "use-history": "带入当前会话中成功完成的问答，便于连续追问。关闭不删除历史，本次成功回答将开始新的上下文链。",
  "use-stickiness": "有历史且仍适合本轮任务时，优先沿用上次模型；需求或约束变化后仍会重新选择。",
  "use-cache": "支持的模型可复用相同输入前缀，可能减少耗时和费用。是否命中以实际返回的缓存用量为准。",
  "use-stream": "支持流式输出的模型会逐段显示回答；关闭后等待完整结果，不改变选模策略。",
  "use-fallback": "明确临时错误且尚无输出时退避重试，必要时换模。最多6次调用、180秒；超时和部分输出不自动重放。",
  "history-turns": "一问一答算一轮，最多带入1–16轮。超出长度限制时先移除最早的完整轮次。",
  "output-modality": "自动判断会根据任务选择输出能力。也可以明确要求文字、图片、语音、视频、向量或文档重排。",
  "image-operation": "按任务选择生成或编辑方式。局部重绘需要原图和遮罩，风格迁移需要原图和参考图。",
  "speech-voice": "选择生成语音的音色；可用语言与格式由语音模型决定。",
  "edit-target": "指定图片中需要改色或替换的对象，例如“红色汽车”。",
  "rerank-documents": "每行一条待排序文档，最多20条；聊天中的任务内容作为检索查询。",
  "max-output": "目标模型最多生成的Token数，包含推理。过小可能无法完成回答，增大可能增加费用。",
  "expected-output": "用于估算参考费用的预期输出量，包含推理；不能超过输出上限。",
  "max-cost": "按输入与输出上限估算的参考费用约束，留空不限制。不是账单或实际扣费上限。",
  "min-success": "只接受有业务验证数据且达到此成功率的候选。缺少证据时可能没有可选模型。",
  "max-latency": "要求目标模型有满足此P95上限的实测延迟证据；不代表本次请求的完成时间保证。",
  "benchmark-release": "自动模式使用全部合格配置。指定评测批次会限制候选，不同批次分数不直接混算。",
  "cross-region": "允许使用美国跨区域推理端点；关闭后只使用满足区域限制的候选。",
  "provider": "负责判断任务需求和选择目标模型的决策模型，不是最终回答问题的模型。",
  "mode": "实时决策实际调用决策模型；流程回放只演示路径，不调用模型，也不计入模型性能。",
  "agent-tier": "每个Agent模型步骤按这一偏好，在成本与能力之间权衡；工具调用仍由Agent任务决定。",
  "agent-budget": "每次模型调用的输出上限，包含推理。一次Agent任务可能调用多次模型。",
};

export function initChatUI() {
  for (const [button, dialog] of [
    ["open-templates", "template-dialog"], ["open-settings", "request-settings"],
    ["agent-open-templates", "agent-template-dialog"], ["agent-open-settings", "agent-settings-dialog"],
  ]) {
    $("#" + button).addEventListener("click", () => $("#" + dialog).showModal());
  }
  document.querySelectorAll("[data-close-dialog]").forEach((button) =>
    button.addEventListener("click", () => button.closest("dialog").close()));
  $("#attach-file").addEventListener("click", () => $("#media-upload").click());
  document.querySelectorAll("[data-starter]").forEach((button) => button.addEventListener("click", () => {
    $("#task").value = button.dataset.starter;
    $("#task").dispatchEvent(new Event("input"));
    $("#task").focus();
  }));
  for (const id of ["task", "agent-prompt"]) {
    const input = $("#" + id);
    input.addEventListener("input", () => resizeComposer(input));
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && !event.isComposing) {
        event.preventDefault();
        input.form.requestSubmit();
      }
    });
  }
  const tooltip = document.createElement("div");
  tooltip.id = "option-tooltip";
  tooltip.className = "option-tooltip";
  tooltip.setAttribute("role", "tooltip");
  tooltip.hidden = true;
  document.body.append(tooltip);
  const options = Object.entries(hints).map(([id, hint]) => [$("#" + id)?.closest("label"), hint]);
  for (const [tier, hint] of Object.entries({
    low: "优先考虑费用，同时由决策模型评估任务是否需要更强能力。",
    medium: "由决策模型综合任务需求、能力证据、费用和延迟，平衡选择。",
    high: "优先考虑完成任务所需的能力，仍遵守你设置的预算与其他限制。",
  })) options.push([$(`input[name="tier"][value="${tier}"]`).closest("label"), hint]);
  for (const [label, hint] of options) {
    if (!label) continue;
    const text = [...label.childNodes].find((node) => node.nodeType === Node.TEXT_NODE && node.textContent.trim())
      || label.querySelector("span");
    if (!text) continue;
    const trigger = document.createElement("span");
    trigger.className = "hint-label";
    trigger.tabIndex = 0;
    trigger.textContent = text.textContent.trim() + " ⓘ";
    trigger.setAttribute("aria-describedby", tooltip.id);
    text.replaceWith(trigger);
    const show = () => {
      (trigger.closest("dialog") || document.body).append(tooltip);
      tooltip.textContent = hint;
      tooltip.hidden = false;
      const rect = trigger.getBoundingClientRect();
      const width = tooltip.offsetWidth;
      tooltip.style.left = `${Math.max(12, Math.min(rect.left, innerWidth - width - 12))}px`;
      const below = rect.bottom + 9;
      tooltip.style.top = `${below + tooltip.offsetHeight < innerHeight - 12
        ? below : Math.max(12, rect.top - tooltip.offsetHeight - 9)}px`;
    };
    trigger.addEventListener("mouseenter", show);
    trigger.addEventListener("focus", show);
    trigger.addEventListener("click", show);
    trigger.addEventListener("mouseleave", () => { tooltip.hidden = true; });
    trigger.addEventListener("blur", () => { tooltip.hidden = true; });
  }
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") tooltip.hidden = true; });
  document.querySelectorAll("dialog").forEach((dialog) =>
    dialog.addEventListener("close", () => { tooltip.hidden = true; }));
}
