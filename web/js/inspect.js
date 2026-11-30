(function () {
  "use strict";

  const state = {
    projects: [],
    currentId: null,
    context: null,
    toastTimer: null
  };

  const $ = (selector, root) => (root || document).querySelector(selector);

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function showToast(message) {
    const toast = $("#toast");
    if (!toast) return;
    toast.textContent = message;
    toast.classList.add("is-visible");
    window.clearTimeout(state.toastTimer);
    state.toastTimer = window.setTimeout(() => toast.classList.remove("is-visible"), 3200);
  }

  function badge(text, kind) {
    return el("span", "badge badge--" + (kind || "open"), text || "—");
  }

  function table(headers, rows) {
    const wrap = el("div", "table-wrap");
    const node = el("table", "data-table");
    const thead = el("thead");
    const headRow = el("tr");
    headers.forEach((header) => headRow.append(el("th", "", header)));
    thead.append(headRow);
    const tbody = el("tbody");
    rows.forEach((row) => {
      const tr = el("tr");
      row.forEach((cell) => {
        const td = el("td");
        if (cell instanceof Node) td.append(cell);
        else td.textContent = cell === undefined || cell === null ? "" : String(cell);
        tr.append(td);
      });
      tbody.append(tr);
    });
    node.append(thead, tbody);
    wrap.append(node);
    return wrap;
  }

  function panel(title) {
    const node = el("section", "inspect-panel");
    if (title) node.append(el("h2", "", title));
    return node;
  }

  function emptyText(text) {
    const node = el("p", "muted", text);
    return node;
  }

  function renderSummary(data) {
    const root = $("#summary");
    if (!root) return;
    root.replaceChildren();
    const project = data.project || {};
    const quality = data.quality || {};
    const stats = quality.stats || {};
    const params = project.params || {};
    const cards = [
      {
        label: "项目",
        value: project.title || "—",
        small: `${project.id || ""} · ${project.mode || ""}`
      },
      {
        label: "状态",
        value: project.status || "—",
        small: `dial ${params.dial ?? "—"} · ${params.style || "auto"}`
      },
      {
        label: "质量",
        value: quality.score !== undefined && quality.score !== null ? `${quality.score} 分` : "—",
        small: quality.verdict ? `裁决 ${quality.verdict}` : "尚未生成质量报告"
      },
      {
        label: "章节 / 字数",
        value: `${stats.chapters || 0} / ${stats.chars || 0}`,
        small: `修复 ${stats.fixed_issues || 0} · 未解决 ${stats.open_issues || 0}`
      },
      {
        label: "记忆",
        value: `${(data.decisions || []).length} 决策`,
        small: `${(data.canon_updates || []).length} 设定变更 · ${data.chat_count || 0} 条对话`
      }
    ];
    cards.forEach((card) => {
      const node = el("article", "summary-card");
      node.append(el("span", "", card.label), el("strong", "", card.value), el("small", "", card.small));
      root.append(node);
    });
  }

  function renderQuality(payload) {
    const root = $("#quality-content");
    if (!root) return;
    root.replaceChildren();
    const quality = payload.quality;
    if (!quality) {
      const node = panel("质量报告");
      node.append(emptyText("该项目还没有质量报告（可能停在澄清或失败阶段）。"));
      root.append(node);
      return;
    }
    const head = panel("质量报告");
    const line = el("div", "quality-line");
    line.append(
      el("strong", "quality-score", String(quality.score ?? "—")),
      badge(quality.verdict || "—", quality.verdict === "pass" ? "pass" : "needs"),
      el("span", "muted", quality.summary || "")
    );
    head.append(line);

    const stats = quality.stats || {};
    const statsTable = table(
      ["章节", "字数", "修复", "未解决", "设定变更", "澄清决策"],
      [[
        stats.chapters ?? 0,
        stats.chars ?? 0,
        stats.fixed_issues ?? 0,
        stats.open_issues ?? 0,
        stats.canon_updates ?? 0,
        stats.decisions ?? 0
      ]]
    );
    head.append(statsTable);
    root.append(head);

    const issuePanel = panel("问题");
    const issues = quality.issues || [];
    if (!issues.length) {
      issuePanel.append(emptyText("没有记录到问题。"));
    } else {
      issuePanel.append(
        table(
          ["状态", "级别", "章节", "规则", "证据"],
          issues.map((issue) => [
            badge(issue.status || "open", issue.status === "fixed" ? "fixed" : "open"),
            issue.severity || "",
            issue.artifact_id || "",
            issue.rule_id || "",
            issue.evidence || ""
          ])
        )
      );
    }
    root.append(issuePanel);

    const reviewPanel = panel("审查记录");
    const reviews = quality.reviews || [];
    if (!reviews.length) {
      reviewPanel.append(emptyText("没有审查记录。"));
    } else {
      reviewPanel.append(
        table(
          ["产物", "轮次", "裁决", "分数", "摘要"],
          reviews.map((review) => [
            review.artifact_id || "",
            review.round ?? 1,
            badge(review.verdict || "—", review.verdict === "pass" ? "pass" : "needs"),
            review.score ?? "",
            review.summary || ""
          ])
        )
      );
    }
    root.append(reviewPanel);

    if (payload.markdown) {
      const details = el("details", "context-run");
      const summary = el("summary", "", "查看质量报告 Markdown");
      const pre = el("pre", "manuscript", payload.markdown);
      details.append(summary, pre);
      root.append(details);
    }
  }

  function renderContext(payload) {
    const root = $("#context-content");
    if (!root) return;
    state.context = payload;
    root.replaceChildren();
    const manifests = payload.manifests || [];
    const head = panel("上下文清单");
    head.append(
      el("p", "", `共 ${manifests.length} 次生成的上下文清单。每条记录只包含块 ID、类型、token 估算与丢弃原因；不包含密钥。`)
    );
    if (!manifests.length) head.append(emptyText("还没有上下文清单。"));
    root.append(head);

    manifests.forEach((entry) => {
      const manifest = entry.manifest || {};
      const details = el("details", "context-run");
      const summary = el("summary");
      summary.append(
        el("span", "", entry.run_id || "run"),
        el("span", "muted", `${manifest.total_tokens ?? 0} / ${manifest.budget ?? 0} tokens`)
      );
      details.append(summary);

      const body = el("div", "context-run__body");
      const meta = el("div", "context-run__meta");
      meta.append(
        el("span", "", `块：${(manifest.blocks || []).length}`),
        el("span", "", `预算：${manifest.budget ?? 0}`),
        el("span", "", `丢弃：${(manifest.dropped || []).length}`)
      );
      body.append(meta);

      const blocks = manifest.blocks || [];
      if (blocks.length) {
        body.append(
          table(
            ["ID", "类型", "优先级", "tokens", "外部数据", "预览"],
            blocks.map((block) => [
              block.id || "",
              block.kind || "",
              block.priority ?? "",
              block.tokens ?? "",
              block.untrusted ? "是" : "否",
              block.preview || ""
            ])
          )
        );
      }
      const dropped = manifest.dropped || [];
      if (dropped.length) {
        body.append(el("h3", "", "因预算丢弃"));
        body.append(
          table(
            ["ID", "类型", "tokens", "原因"],
            dropped.map((item) => [item.id || "", item.kind || "", item.tokens ?? "", item.reason || ""])
          )
        );
      }
      details.append(body);
      root.append(details);
    });
  }

  function renderManuscript(payload) {
    const root = $("#manuscript-content");
    if (!root) return;
    root.replaceChildren();
    const head = panel("正文");
    head.append(el("p", "", `《${payload.title || "未命名"}》 · ${(payload.chapters || []).length} 个章节文件`));
    root.append(head);
    const pre = el("pre", "manuscript", payload.full_text || "还没有成稿。");
    root.append(pre);
  }

  function renderChat(payload) {
    const root = $("#chat-content");
    if (!root) return;
    root.replaceChildren();
    const head = panel("制作人对话");
    const messages = payload.messages || [];
    head.append(el("p", "", `共 ${messages.length} 条消息；对话保存在项目 chat.jsonl。`));
    root.append(head);
    if (!messages.length) {
      root.append(emptyText("还没有对话。运行 python scripts/chat_project.py --project <id> 开始。"));
      return;
    }
    const list = el("div", "chat-list");
    messages.forEach((message) => {
      const node = el("article", "chat-message" + (message.role === "user" ? " chat-message--user" : ""));
      const meta = el("div", "chat-message__meta");
      meta.append(
        el("span", "", message.role === "user" ? "用户" : "制作人"),
        el("span", "", message.time || "")
      );
      node.append(meta, el("div", "", message.content || ""));
      list.append(node);
    });
    root.append(list);
  }

  function renderDecisions(payload) {
    const root = $("#decisions-content");
    if (!root) return;
    root.replaceChildren();
    const decisions = payload.decisions || [];
    const head = panel("决策留痕");
    head.append(el("p", "", `共 ${decisions.length} 条 decision。默认答案、用户回答与暂停原因都会留痕。`));
    if (!decisions.length) {
      head.append(emptyText("还没有决策记录。"));
    } else {
      head.append(
        table(
          ["时间", "类型", "问题/阶段", "回答/消息", "来源"],
          decisions.map((decision) => [
            decision.time || "",
            decision.kind || "",
            decision.question || decision.stage || "",
            decision.answer || decision.message || "",
            decision.source || ""
          ])
        )
      );
    }
    root.append(head);

    const clarification = payload.clarification;
    if (clarification) {
      const node = panel("澄清状态");
      const round = clarification.round ? `第 ${clarification.round} 轮 · ` : "";
      node.append(
        el("p", "", `${round}状态：${clarification.status || "—"}；问题 ${(clarification.questions || []).length} 个。`)
      );
      const questions = clarification.questions || [];
      if (questions.length) {
        node.append(
          table(
            ["ID", "问题", "选项", "默认", "影响"],
            questions.map((question) => [
              question.id || "",
              question.question || "",
              (question.options || []).join(" / "),
              question.default || "",
              question.impact || ""
            ])
          )
        );
      }
      root.append(node);
    }

    const canon = payload.canon_updates || [];
    const canonPanel = panel("设定变更");
    canonPanel.append(el("p", "", `共 ${canon.length} 条 world_update 审批记录。`));
    if (!canon.length) {
      canonPanel.append(emptyText("还没有设定变更。"));
    } else {
      canonPanel.append(
        table(
          ["状态", "类型", "章节", "内容"],
          canon.map((update) => [
            badge(update.status || "—", update.status === "approved" ? "pass" : "needs"),
            update.kind || "",
            update.chapter_id || "",
            update.statement || ""
          ])
        )
      );
    }
    root.append(canonPanel);
  }

  async function loadProject(id) {
    if (!id) return;
    state.currentId = id;
    const select = $("#project-select");
    if (select) select.value = id;
    try {
      const [summary, quality, context, manuscript, chat, decisions] = await Promise.all([
        window.StellarAPI.project(id),
        window.StellarAPI.quality(id),
        window.StellarAPI.context(id),
        window.StellarAPI.manuscript(id),
        window.StellarAPI.chat(id),
        window.StellarAPI.decisions(id)
      ]);
      renderSummary(summary);
      renderQuality(quality);
      renderContext(context);
      renderManuscript(manuscript);
      renderChat(chat);
      renderDecisions(decisions);
      $("#empty").hidden = true;
      $("#content").hidden = false;
      const url = new URL(window.location.href);
      url.searchParams.set("id", id);
      window.history.replaceState({}, "", url);
    } catch (error) {
      showToast("加载项目失败：" + (error && error.message ? error.message : "未知错误"));
    }
  }

  async function loadProjects() {
    const empty = $("#empty");
    const content = $("#content");
    try {
      const projects = await window.StellarAPI.projects();
      state.projects = Array.isArray(projects) ? projects : [];
      const select = $("#project-select");
      select.replaceChildren();
      if (!state.projects.length) {
        empty.hidden = false;
        content.hidden = true;
        select.disabled = true;
        $("#export-context").disabled = true;
        return;
      }
      select.disabled = false;
      $("#export-context").disabled = false;
      state.projects.forEach((project) => {
        const option = el("option", "", `${project.title || "未命名"} · ${project.id} · ${project.status || ""}`);
        option.value = project.id;
        select.append(option);
      });
      const requested = new URLSearchParams(window.location.search).get("id");
      const exists = state.projects.some((project) => project.id === requested);
      await loadProject(exists ? requested : state.projects[0].id);
    } catch (error) {
      empty.hidden = false;
      content.hidden = true;
      empty.querySelector("h2").textContent = "无法读取项目列表";
      empty.querySelector("p").textContent = error && error.message ? error.message : "请确认后端正在运行。";
    }
  }

  function exportContext() {
    if (!state.context || !state.currentId) {
      showToast("还没有可导出的上下文清单。");
      return;
    }
    const blob = new Blob([JSON.stringify(state.context, null, 2)], {
      type: "application/json;charset=utf-8"
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "context_" + state.currentId + ".json";
    document.body.append(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    showToast("上下文清单已导出。");
  }

  function setupTabs() {
    const tabs = Array.from(document.querySelectorAll(".tab"));
    const panels = Array.from(document.querySelectorAll(".tab-panel"));
    tabs.forEach((tab) => {
      tab.addEventListener("click", () => {
        const name = tab.getAttribute("data-tab");
        tabs.forEach((item) => item.classList.toggle("is-active", item === tab));
        panels.forEach((panelNode) => {
          panelNode.classList.toggle("is-active", panelNode.getAttribute("data-panel") === name);
        });
      });
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    setupTabs();
    $("#project-select").addEventListener("change", (event) => loadProject(event.target.value));
    $("#refresh").addEventListener("click", () => {
      if (state.currentId) loadProject(state.currentId);
      else loadProjects();
    });
    $("#export-context").addEventListener("click", exportContext);
    loadProjects();
  });
})();
