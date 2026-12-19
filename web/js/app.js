(function () {
  "use strict";

  var API = window.StellarAPI;
  var MODE_NAMES = { wish: "许愿式创作", continue: "残篇续写", vn: "视觉小说" };
  var STATUS_NAMES = {
    created: "已创建", running: "运行中", done: "已完成", failed: "失败",
    cancelled: "已取消", needs_user: "待用户决定", needs_clarification: "待澄清",
    awaiting_confirmation: "待确认剧本"
  };
  var state = {
    health: null,
    projects: [],
    styles: [],
    profiles: [],
    eventSource: null,
    currentProjectId: null,
    liveEvents: []
  };

  var $ = function (selector, root) { return (root || document).querySelector(selector); };

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clear(node) { if (node) node.replaceChildren(); }

  function append(parent) {
    for (var i = 1; i < arguments.length; i += 1) {
      if (arguments[i]) parent.appendChild(arguments[i]);
    }
    return parent;
  }

  function button(label, onclick, className) {
    var node = el("button", className || "btn", label);
    node.type = "button";
    node.addEventListener("click", onclick);
    return node;
  }

  function link(label, href, className) {
    var node = el("a", className || "link", label);
    node.href = href;
    return node;
  }

  function showToast(message) {
    var toast = $("#toast");
    if (!toast) return;
    toast.textContent = message;
    toast.classList.add("is-visible");
    window.clearTimeout(showToast.timer);
    showToast.timer = window.setTimeout(function () { toast.classList.remove("is-visible"); }, 3600);
  }

  function setStatus(stateName, text) {
    var pill = $("#status-pill");
    var label = $("#status-text");
    if (pill) pill.dataset.state = stateName;
    if (label) label.textContent = text;
  }

  function shortTime(value) {
    if (!value) return "—";
    return String(value).replace("T", " ").slice(0, 16);
  }

  function modeName(mode) { return MODE_NAMES[mode] || mode || "—"; }
  function statusName(status) { return STATUS_NAMES[status] || status || "—"; }

  function statusClass(status) {
    if (status === "done") return "is-ok";
    if (status === "running") return "is-running";
    if (status === "failed") return "is-bad";
    if (status === "needs_user" || status === "needs_clarification" || status === "awaiting_confirmation") return "is-warn";
    return "";
  }

  function safeHref(href) {
    var value = String(href || "").trim();
    if (/^(https?:|#|\/)/i.test(value)) return value;
    if (/^[\w./-]+$/.test(value) && !value.startsWith("//")) return value;
    return "#";
  }

  function inlineNodes(text) {
    var fragment = document.createDocumentFragment();
    var value = String(text || "");
    var pattern = /(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\)|\*[^*]+\*)/g;
    var last = 0;
    var match;
    while ((match = pattern.exec(value)) !== null) {
      if (match.index > last) fragment.appendChild(document.createTextNode(value.slice(last, match.index)));
      var token = match[0];
      if (token.startsWith("**")) {
        fragment.appendChild(el("strong", "", token.slice(2, -2)));
      } else if (token.startsWith("`")) {
        fragment.appendChild(el("code", "", token.slice(1, -1)));
      } else if (token.startsWith("[")) {
        var linkMatch = token.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
        var anchor = link(linkMatch[1], safeHref(linkMatch[2]), "inline-link");
        fragment.appendChild(anchor);
      } else {
        fragment.appendChild(el("em", "", token.slice(1, -1)));
      }
      last = pattern.lastIndex;
    }
    if (last < value.length) fragment.appendChild(document.createTextNode(value.slice(last)));
    return fragment;
  }

  function appendInline(parent, text) { parent.appendChild(inlineNodes(text)); }

  function mdBlock(text, className) {
    var box = el("div", className || "prose");
    var value = String(text || "");
    if (className && className.indexOf("code-block") >= 0) {
      var pre = el("pre", "code-block__pre", value);
      box.appendChild(pre);
      return box;
    }
    if (!value.trim()) {
      box.appendChild(el("p", "empty", "暂无内容。"));
      return box;
    }
    var lines = value.split(/\r?\n/);
    var paragraph = [];

    function flushParagraph() {
      if (!paragraph.length) return;
      var p = el("p", "");
      appendInline(p, paragraph.join(" "));
      box.appendChild(p);
      paragraph = [];
    }

    function tableAt(index) {
      if (index + 1 >= lines.length) return null;
      var header = lines[index].trim();
      var divider = lines[index + 1].trim();
      if (!header.startsWith("|") || !/^\|?[\s:|-]+\|?$/.test(divider) || divider.indexOf("-") < 0) return null;
      var rows = [];
      var cursor = index + 2;
      while (cursor < lines.length && lines[cursor].trim().startsWith("|")) {
        rows.push(lines[cursor].trim());
        cursor += 1;
      }
      return { header: header, rows: rows, next: cursor };
    }

    function cells(line) {
      var value = line.trim();
      if (value.startsWith("|")) value = value.slice(1);
      if (value.endsWith("|")) value = value.slice(0, -1);
      return value.split("|").map(function (cell) { return cell.trim(); });
    }

    for (var index = 0; index < lines.length; index += 1) {
      var raw = lines[index];
      var trimmed = raw.trim();
      if (!trimmed) { flushParagraph(); continue; }

      if (trimmed.startsWith("```")) {
        flushParagraph();
        var codeLines = [];
        index += 1;
        while (index < lines.length && !lines[index].trim().startsWith("```")) {
          codeLines.push(lines[index]);
          index += 1;
        }
        var pre = el("pre", "prose__code");
        pre.appendChild(el("code", "", codeLines.join("\n")));
        box.appendChild(pre);
        continue;
      }

      var table = tableAt(index);
      if (table) {
        flushParagraph();
        var node = el("table", "prose__table");
        var thead = el("thead", "");
        var headRow = el("tr", "");
        cells(table.header).forEach(function (cell) {
          var th = el("th", "");
          appendInline(th, cell);
          headRow.appendChild(th);
        });
        thead.appendChild(headRow);
        node.appendChild(thead);
        var tbody = el("tbody", "");
        table.rows.forEach(function (row) {
          var tr = el("tr", "");
          cells(row).forEach(function (cell) {
            var td = el("td", "");
            appendInline(td, cell);
            tr.appendChild(td);
          });
          tbody.appendChild(tr);
        });
        node.appendChild(tbody);
        box.appendChild(node);
        index = table.next - 1;
        continue;
      }

      var heading = trimmed.match(/^(#{1,6})\s+(.*)$/);
      if (heading) {
        flushParagraph();
        var h = el("h" + Math.min(5, heading[1].length + 1), "prose__heading");
        appendInline(h, heading[2]);
        box.appendChild(h);
        continue;
      }

      if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
        flushParagraph();
        box.appendChild(el("hr", ""));
        continue;
      }

      if (/^[-*+]\s+/.test(trimmed) || /^\d+\.\s+/.test(trimmed)) {
        flushParagraph();
        var ordered = /^\d+\.\s+/.test(trimmed);
        var list = el(ordered ? "ol" : "ul", "prose__list");
        while (index < lines.length) {
          var item = lines[index].trim();
          var itemMatch = ordered ? item.match(/^\d+\.\s+(.*)$/) : item.match(/^[-*+]\s+(.*)$/);
          if (!itemMatch) break;
          var li = el("li", "");
          appendInline(li, itemMatch[1]);
          list.appendChild(li);
          index += 1;
        }
        index -= 1;
        box.appendChild(list);
        continue;
      }

      if (trimmed.startsWith(">")) {
        flushParagraph();
        var quoteLines = [];
        while (index < lines.length && lines[index].trim().startsWith(">")) {
          quoteLines.push(lines[index].trim().replace(/^>\s?/, ""));
          index += 1;
        }
        index -= 1;
        var quote = el("blockquote", "");
        appendInline(quote, quoteLines.join(" "));
        box.appendChild(quote);
        continue;
      }

      paragraph.push(trimmed);
    }
    flushParagraph();
    return box;
  }

  function field(labelText, control, hint) {
    var wrap = el("label", "field");
    wrap.appendChild(el("span", "field__label", labelText));
    wrap.appendChild(control);
    if (hint) wrap.appendChild(el("small", "field__hint", hint));
    return wrap;
  }

  function input(name, value, type, attrs) {
    var node = document.createElement(type === "textarea" ? "textarea" : "input");
    if (type !== "textarea") node.type = type || "text";
    node.name = name;
    node.value = value === undefined || value === null ? "" : String(value);
    Object.keys(attrs || {}).forEach(function (key) { node.setAttribute(key, attrs[key]); });
    return node;
  }

  function select(name, value, options) {
    var node = el("select", "");
    node.name = name;
    (options || []).forEach(function (option) {
      var item = typeof option === "string" ? { value: option, label: option } : option;
      var optionNode = el("option", "", item.label || item.value);
      optionNode.value = item.value;
      if (String(value) === String(item.value)) optionNode.selected = true;
      node.appendChild(optionNode);
    });
    return node;
  }

  function card(title, body, extraClass) {
    var node = el("article", "panel " + (extraClass || ""));
    if (title) node.appendChild(el("h3", "", title));
    if (body) node.appendChild(body);
    return node;
  }

  function actionRow(actions) {
    var row = el("div", "action-row");
    (actions || []).forEach(function (item) { if (item) row.appendChild(item); });
    return row;
  }

  function openModal(title, body) {
    $("#modal-title").textContent = title;
    var box = $("#modal-body");
    clear(box);
    box.appendChild(body);
    $("#modal").hidden = false;
  }

  function closeModal() {
    $("#modal").hidden = true;
    clear($("#modal-body"));
  }

  function setNav(name) {
    document.querySelectorAll("[data-nav]").forEach(function (node) {
      node.classList.toggle("is-active", node.getAttribute("data-nav") === name);
    });
  }

  function renderError(error) {
    var view = $("#view");
    clear(view);
    var panel = card("页面加载失败", null, "panel--error");
    panel.appendChild(el("p", "", error && error.message ? error.message : "未知错误"));
    if (error && error.hint) panel.appendChild(el("p", "muted", error.hint));
    panel.appendChild(actionRow([button("返回创作台", function () { location.hash = "#/"; }, "btn btn--primary")]));
    view.appendChild(panel);
  }

  function openEvents(projectId) {
    if (state.eventSource) { state.eventSource.close(); state.eventSource = null; }
    try {
      var source = new EventSource(API.eventsUrl(projectId));
      state.eventSource = source;
      source.onmessage = function (event) {
        var data = null;
        try { data = JSON.parse(event.data); } catch (error) { return; }
        // 重连/新任务时服务端会回放历史；历史里的 done/error 不能当成当前任务结束，
        // 否则“重新构建”或“开始/继续”会触发 reload 循环。
        if (data.replay && ["done", "error", "cancelled"].indexOf(data.type) >= 0) return;
        state.liveEvents.push(data);
        var log = $("#live-log");
        if (log) {
          var line = el("div", "live-line live-line--" + (data.type || "stage"));
          line.textContent = "[" + shortTime(data.time) + "] " + (data.message || data.type || "");
          log.appendChild(line);
          log.scrollTop = log.scrollHeight;
        }
        if (data.type === "stage" && data.stage) {
          var note = $("#live-status");
          if (note) note.textContent = data.message || data.stage;
        }
        if (["done", "error", "cancelled"].indexOf(data.type) >= 0) {
          source.close();
          state.eventSource = null;
          window.setTimeout(function () { route(); }, 500);
        }
      };
      source.onerror = function () {
        // 浏览器会自动重连；页面刷新时会重新对齐项目状态。
      };
    } catch (error) {
      // EventSource 不可用时，用户仍可手动刷新。
    }
  }

  function closeEvents() {
    if (state.eventSource) { state.eventSource.close(); state.eventSource = null; }
  }

  // ------------------------------------------------------------------
  // 首页
  // ------------------------------------------------------------------
  async function renderHome() {
    setNav("home");
    closeEvents();
    var view = $("#view");
    clear(view);
    view.appendChild(homeHero());
    view.appendChild(homeModes());
    var recent = el("section", "section");
    var head = el("div", "section-head");
    var left = el("div", "");
    left.appendChild(el("p", "eyebrow", "RECENT PROJECTS"));
    left.appendChild(el("h2", "", "最近项目"));
    head.appendChild(left);
    head.appendChild(link("查看全部 →", "#/projects", "section-head__link"));
    recent.appendChild(head);
    var grid = el("div", "project-grid");
    grid.id = "recent-projects";
    grid.appendChild(el("p", "muted", "正在读取项目…"));
    recent.appendChild(grid);
    view.appendChild(recent);
    try {
      state.projects = await API.projects();
      renderProjectGrid(grid, state.projects.slice(0, 6));
    } catch (error) {
      clear(grid);
      grid.appendChild(el("p", "muted", error.message));
    }
    view.appendChild(homeStatus());
  }

  function homeHero() {
    var section = el("section", "hero");
    var copy = el("div", "hero__copy");
    copy.appendChild(el("p", "eyebrow", "AUTOMATED VISUAL NOVEL STUDIO"));
    var title = el("h1", "", "从一句愿望，");
    title.appendChild(document.createElement("br"));
    var em = el("em", "", "织");
    title.appendChild(em);
    title.appendChild(document.createTextNode("成一部可以玩的视觉小说。"));
    copy.appendChild(title);
    copy.appendChild(el("p", "hero__lead", "六个角色分工协作：预处理、编剧、监督、导演、作画、配音。你只需要给出起点。"));
    copy.appendChild(el("p", "hero__lead hero__lead--small", "P5 工坊：三种模式、视觉小说、离线播放器、Web 设置与项目管理。"));
    copy.appendChild(actionRow([
      button("开始许愿", function () { location.hash = "#/new/wish"; }, "btn btn--primary"),
      button("残篇续写", function () { location.hash = "#/new/continue"; }, "btn btn--ghost"),
      button("做视觉小说", function () { location.hash = "#/new/vn"; }, "btn btn--ghost")
    ]));
    var stats = el("dl", "hero__stats");
    [["三种模式", "许愿 · 续写 · 视觉小说"], ["六个 Skill", "分工、记忆与证据化监督"], ["本地优先", "密钥只在后端"]].forEach(function (item) {
      var block = el("div", "");
      block.appendChild(el("dt", "", item[0]));
      block.appendChild(el("dd", "", item[1]));
      stats.appendChild(block);
    });
    copy.appendChild(stats);
    var visual = el("div", "hero__visual");
    var img = el("img", "");
    img.src = "/assets/hero-weave.svg";
    img.alt = "星轨与织线的抽象图形";
    img.width = 560; img.height = 560;
    visual.appendChild(img);
    var caption = el("div", "hero__caption");
    caption.appendChild(el("span", "", "以星辰为线"));
    caption.appendChild(el("span", "", "织故事之影"));
    visual.appendChild(caption);
    section.appendChild(copy);
    section.appendChild(visual);
    return section;
  }

  function homeModes() {
    var section = el("section", "section");
    var head = el("div", "section-head");
    var left = el("div", "");
    left.appendChild(el("p", "eyebrow", "THREE WAYS TO BEGIN"));
    left.appendChild(el("h2", "", "三种创作方式"));
    head.appendChild(left);
    head.appendChild(el("p", "section-head__note", "全部可在 Web 创建；Mock 模式无需密钥。"));
    section.appendChild(head);
    var grid = el("div", "mode-grid");
    [
      { mode: "wish", icon: "✦", title: "许愿式创作", text: "一句愿望，扩写成结构完整、人物一致的纯文本小说。", tag: "WISH" },
      { mode: "continue", icon: "◐", title: "残篇续写", text: "保留原文与笔触，把未完成的残篇续成完整故事。", tag: "CONTINUE" },
      { mode: "vn", icon: "▷", title: "视觉小说", text: "把完整小说改编成场景、立绘、配音齐备的 HTML5 视觉小说。", tag: "VISUAL NOVEL" }
    ].forEach(function (item) {
      var cardNode = el("article", "mode-card");
      var top = el("div", "mode-card__top");
      top.appendChild(el("span", "mode-card__icon mode-card__icon--text", item.icon));
      top.appendChild(el("span", "tag tag--p3", item.tag));
      cardNode.appendChild(top);
      cardNode.appendChild(el("h3", "", item.title));
      cardNode.appendChild(el("p", "", item.text));
      cardNode.appendChild(button("创建 →", function () { location.hash = "#/new/" + item.mode; }, "mode-card__action"));
      grid.appendChild(cardNode);
    });
    section.appendChild(grid);
    return section;
  }

  function homeStatus() {
    var section = el("section", "section");
    var head = el("div", "section-head");
    var left = el("div", "");
    left.appendChild(el("p", "eyebrow", "SYSTEM STATUS"));
    left.appendChild(el("h2", "", "服务与能力"));
    head.appendChild(left);
    section.appendChild(head);
    var grid = el("div", "status-grid");
    var health = state.health || {};
    var backend = card("后端", null);
    var dl = el("dl", "kv");
    [["版本", health.version || "—"], ["阶段", health.phase || "—"], ["运行", health.mock ? "Mock（无外部调用）" : "真实服务"], ["Python", health.python || "—"]].forEach(function (item) {
      var row = el("div", "");
      row.appendChild(el("dt", "", item[0]));
      row.appendChild(el("dd", "", item[1]));
      dl.appendChild(row);
    });
    backend.appendChild(dl);
    grid.appendChild(backend);
    var config = card("模型配置", null);
    var list = el("ul", "config-list");
    var items = [
      ["主模型", health.config && health.config.main],
      ["图像模型", health.config && health.config.image],
      ["语音模型", health.config && health.config.voice],
      ["网络搜索", health.config && health.config.search]
    ];
    items.forEach(function (pair) {
      var service = pair[1] || {};
      var li = el("li", "");
      li.appendChild(el("span", "dot " + (service.configured ? "dot--ok" : "dot--muted")));
      var text = el("span", "config-item");
      text.appendChild(el("b", "", pair[0]));
      text.appendChild(el("small", "", service.configured ? (service.model || "已配置") : "未配置"));
      li.appendChild(text);
      list.appendChild(li);
    });
    config.appendChild(list);
    grid.appendChild(config);
    var skills = card("六角色", null);
    var ul = el("ul", "checklist");
    ["预处理 · 圣经/人设/风格", "编剧 · 正文与元信息", "监督 · 证据化裁决", "导演 · 场景与人物 subagent", "作画 · 双 provider 与占位", "配音 · 选角与缓存"].forEach(function (line) {
      ul.appendChild(el("li", "", line));
    });
    skills.appendChild(ul);
    grid.appendChild(skills);
    section.appendChild(grid);
    return section;
  }

  function renderProjectGrid(container, projects) {
    clear(container);
    if (!projects.length) {
      var empty = el("div", "empty-state");
      empty.appendChild(el("p", "", "还没有项目。从一句愿望开始吧。"));
      empty.appendChild(button("新建项目", function () { location.hash = "#/new/wish"; }, "btn btn--primary"));
      container.appendChild(empty);
      return;
    }
    projects.forEach(function (project) {
      var linkNode = el("a", "project-card");
      linkNode.href = "#/project/" + encodeURIComponent(project.id);
      var top = el("div", "project-card__top");
      top.appendChild(el("span", "tag", modeName(project.mode)));
      top.appendChild(el("span", "status-badge " + statusClass(project.status), statusName(project.status)));
      linkNode.appendChild(top);
      linkNode.appendChild(el("h3", "", project.title || "未命名"));
      var meta = el("p", "muted", shortTime(project.updated_at || project.created_at));
      if (project.score !== undefined && project.score !== null) meta.textContent += " · " + project.score + " 分";
      linkNode.appendChild(meta);
      container.appendChild(linkNode);
    });
  }

  // ------------------------------------------------------------------
  // 项目列表
  // ------------------------------------------------------------------
  async function renderProjects() {
    setNav("projects");
    closeEvents();
    var view = $("#view");
    clear(view);
    var head = el("div", "page-head");
    var left = el("div", "");
    left.appendChild(el("p", "eyebrow", "PROJECTS"));
    left.appendChild(el("h1", "", "项目"));
    left.appendChild(el("p", "muted", "本地数据目录里的全部作品。"));
    head.appendChild(left);
    head.appendChild(button("新建项目", function () { location.hash = "#/new/wish"; }, "btn btn--primary"));
    view.appendChild(head);
    try {
      state.projects = await API.projects();
      var grid = el("div", "project-grid");
      renderProjectGrid(grid, state.projects);
      view.appendChild(grid);
    } catch (error) {
      renderError(error);
    }
  }

  // ------------------------------------------------------------------
  // 新建项目
  // ------------------------------------------------------------------
  async function renderNew(mode) {
    setNav("home");
    closeEvents();
    var view = $("#view");
    clear(view);
    var head = el("div", "page-head");
    var left = el("div", "");
    left.appendChild(el("p", "eyebrow", "NEW PROJECT"));
    left.appendChild(el("h1", "", "新建 · " + modeName(mode)));
    left.appendChild(el("p", "muted", "参数可以先用默认值，之后在项目页继续调整。"));
    head.appendChild(left);
    view.appendChild(head);

    if (!state.styles.length) { try { state.styles = await API.styles(); } catch (error) { state.styles = []; } }
    if (!state.profiles.length) { try { state.profiles = await API.profiles(); } catch (error) { state.profiles = []; } }

    var form = el("form", "panel form-panel");
    form.addEventListener("submit", function (event) { event.preventDefault(); submitNew(mode, form); });
    var title = input("title", "", "text", { placeholder: "可选；留空则用作品标题" });
    form.appendChild(field("标题", title));
    var isVn = mode === "vn";
    var brief = input(
      isVn ? "original" : "brief",
      "",
      "textarea",
      {
        rows: isVn ? 16 : 4,
        placeholder: isVn
          ? "把完整小说全文粘贴到这里。系统只做视觉小说改编，不会替你从一句愿望写小说。"
          : (mode === "continue" ? "续写方向：例如“他决定去后院查看枯井，结局偏释然”" : "一句愿望：题材、主角、氛围、想要的结尾…")
      }
    );
    if (isVn) brief.required = true;
    form.appendChild(field(
      isVn ? "完整小说全文（必填）" : (mode === "continue" ? "续写方向" : "创作简报"),
      brief,
      isVn ? "必须是完整小说；改编、分镜、作画、配音都基于这段全文。" : (mode === "continue" ? "原文在下面单独粘贴；方向可留空。" : "写得越具体，预处理越少猜测。")
    ));
    var original = null;
    if (mode === "continue") {
      original = input("original", "", "textarea", { rows: 10, placeholder: "把已写好的原文粘贴到这里。原文会被逐字冻结，不能改写。" });
      original.required = true;
      form.appendChild(field("原文（必须逐字保留）", original));
    }
    var grid = el("div", "form-grid");
    if (!isVn) grid.appendChild(field("章数", input("chapters", 3, "number", { min: 1, max: 12 })));
    if (!isVn) {
      grid.appendChild(field("长度", select("length", "short", [
        { value: "short", label: "短篇（3–5 千字）" },
        { value: "medium", label: "中篇" },
        { value: "long", label: "长篇" }
      ])));
    }
    grid.appendChild(field("内容分级", select("rating", "general", [
      { value: "general", label: "大众" }, { value: "mild", label: "轻度" }
    ])));
    var profileOptions = state.profiles.map(function (p) { return { value: p.id, label: p.label }; });
    if (!profileOptions.some(function (item) { return item.value === "default"; })) {
      profileOptions.unshift({ value: "default", label: "默认创作者" });
    }
    grid.appendChild(field("用户画像", select("profile", "default", profileOptions)));
    form.appendChild(grid);
    var styleSelect = select("style", "auto", [{ value: "auto", label: "自动匹配" }].concat(state.styles.filter(function (s) { return s.id !== "auto"; }).map(function (s) { return { value: s.id, label: s.label }; })));
    if (!isVn) form.appendChild(field("风格", styleSelect));
    var dial = input("dial", 50, "range", { min: 0, max: 100, step: 5 });
    var dialValue = el("output", "range-value", "50");
    dial.addEventListener("input", function () { dialValue.textContent = dial.value; });
    var dialWrap = el("div", "range-row");
    dialWrap.appendChild(dial);
    dialWrap.appendChild(dialValue);
    if (!isVn) form.appendChild(field("保守 — 发散", dialWrap, "映射为分角色 temperature；监督始终低温。"));
    if (mode === "vn") {
      var vnGrid = el("div", "form-grid");
      vnGrid.appendChild(field("VN 档位", select("tier", "preview", [
        { value: "preview", label: "预览（少图）" },
        { value: "standard", label: "标准" },
        { value: "full", label: "完整" }
      ])));
      vnGrid.appendChild(field("配音档位", select("voice", "key", [
        { value: "off", label: "关闭" }, { value: "key", label: "关键台词" }, { value: "full", label: "全量" }
      ])));
      form.appendChild(vnGrid);
      var note = el("p", "note", "视觉小说输入必须是完整小说全文；系统只做改编、分镜、作画、配音与构建，不会先替你写小说。Mock 模式用本地占位资源，不产生费用。");
      form.appendChild(note);
    }
    var runMode = el("div", "form-grid");
    var backendMode = state.health && state.health.mock ? "Mock（无外部调用）" : "真实服务（会产生费用）";
    var modeNote = el("div", "field");
    modeNote.appendChild(el("span", "field__label", "运行模式"));
    modeNote.appendChild(el("p", "note", backendMode + "；由服务启动参数决定。"));
    runMode.appendChild(modeNote);
    if (mode === "wish") {
      runMode.appendChild(field("澄清方式", select("assume_defaults", "ask", [
        { value: "ask", label: "先让我选择澄清问题" },
        { value: "default", label: "自动采用默认值" }
      ])));
    }
    runMode.appendChild(field("开始时", select("start", "yes", [
      { value: "yes", label: "立即开始" }, { value: "no", label: "只创建项目" }
    ])));
    form.appendChild(runMode);
    var msg = el("p", "form-message");
    msg.id = "form-message";
    form.appendChild(msg);
    var actions = actionRow([
      button("创建项目", function () { form.requestSubmit(); }, "btn btn--primary"),
      link("返回", "#/", "btn btn--ghost")
    ]);
    form.appendChild(actions);
    view.appendChild(form);
  }

  async function submitNew(mode, form) {
    var msg = $("#form-message");
    var data = new FormData(form);
    var value = function (name) { return data.get(name) || ""; };
    var sourceText = mode === "wish" ? value("brief") : value("original");
    var body = {
      mode: mode,
      brief: mode === "vn" ? "根据用户提供的完整小说改编视觉小说" : value("brief"),
      title: value("title"),
      original: mode === "wish" ? undefined : sourceText,
      direction: mode === "continue" ? value("brief") : undefined,
      profile: value("profile"),
      tier: value("tier") || "preview",
      voice: value("voice") || "key",
      start: value("start") === "yes",
      assume_defaults: value("assume_defaults") === "default",
      params: {
        chapters: Number(value("chapters") || 3),
        length: value("length") || "short",
        rating: value("rating") || "general",
        style: value("style") || "auto",
        dial: Number(value("dial") || 50)
      }
    };
    if (mode === "continue" && !String(body.original || "").trim()) {
      msg.textContent = "请粘贴原文。";
      return;
    }
    if (mode === "vn" && String(body.original || "").trim().length < 200) {
      msg.textContent = "视觉小说需要完整小说全文（至少 200 字）；不接受一句愿望。";
      return;
    }
    if (mode === "wish" && !String(body.brief || "").trim()) {
      msg.textContent = "请先写一句愿望或简报。";
      return;
    }
    msg.textContent = "正在创建…";
    try {
      var result = await API.createProject(body);
      var id = result.project.id;
      showToast("项目已创建：" + id);
      location.hash = "#/project/" + encodeURIComponent(id);
    } catch (error) {
      msg.textContent = error.message + (error.hint ? "（" + error.hint + "）" : "");
    }
  }

  // ------------------------------------------------------------------
  // 项目工作台
  // ------------------------------------------------------------------
  async function renderProject(projectId, tab) {
    setNav("projects");
    closeEvents();
    state.currentProjectId = projectId;
    state.liveEvents = [];
    var view = $("#view");
    clear(view);
    view.appendChild(el("p", "muted", "正在读取项目…"));
    var summary, manuscript, quality, vn, bible, cost;
    try {
      var results = await Promise.all([
        API.project(projectId), API.manuscript(projectId), API.quality(projectId),
        API.vn(projectId).catch(function () { return null; }),
        API.bible(projectId).catch(function () { return null; }),
        API.cost(projectId).catch(function () { return null; })
      ]);
      summary = results[0]; manuscript = results[1]; quality = results[2];
      vn = results[3]; bible = results[4]; cost = results[5];
    } catch (error) {
      renderError(error);
      return;
    }
    clear(view);
    view.appendChild(projectHeader(summary.project, summary, tab));
    var tabs = ["overview", "manuscript", "quality", "vn", "bible", "context", "chat"];
    view.appendChild(projectTabs(projectId, tab, tabs, vn));
    var body = el("div", "project-body");
    body.id = "project-body";
    view.appendChild(body);
    if (tab === "manuscript") renderManuscriptTab(body, projectId, manuscript);
    else if (tab === "quality") renderQualityTab(body, projectId, quality, summary);
    else if (tab === "vn") renderVnTab(body, projectId, vn, summary);
    else if (tab === "bible") renderBibleTab(body, projectId, bible);
    else if (tab === "context") await renderContextTab(body, projectId);
    else if (tab === "chat") await renderChatTab(body, projectId);
    else renderOverviewTab(body, projectId, summary, manuscript, quality, vn, cost);
    if (summary.project.status === "running") openEvents(projectId);
  }

  function projectHeader(project, summary, tab) {
    var header = el("div", "project-header");
    var left = el("div", "");
    var crumbs = el("p", "crumbs");
    crumbs.appendChild(link("项目", "#/projects"));
    crumbs.appendChild(document.createTextNode(" / " + modeName(project.mode)));
    left.appendChild(crumbs);
    left.appendChild(el("h1", "", project.title || "未命名"));
    var meta = el("p", "muted", [project.id, modeName(project.mode), shortTime(project.created_at)].join(" · "));
    left.appendChild(meta);
    header.appendChild(left);
    var actions = el("div", "project-header__actions");
    actions.appendChild(el("span", "status-badge " + statusClass(project.status), statusName(project.status)));
    if (project.status === "running") {
      actions.appendChild(button("取消任务", async function () {
        if (!window.confirm("确定取消当前任务？")) return;
        try { await API.cancel(project.id); showToast("已发送取消请求"); } catch (error) { showToast(error.message); }
      }, "btn btn--ghost"));
    } else if (project.status === "needs_clarification") {
      actions.appendChild(button("去回答澄清", function () {
        if (tab !== "overview") {
          location.hash = "#/project/" + encodeURIComponent(project.id);
          window.setTimeout(function () {
            var node = document.querySelector(".clarification-card");
            if (node) node.scrollIntoView({ behavior: "smooth", block: "center" });
          }, 350);
          return;
        }
        var card = document.querySelector(".clarification-card");
        if (card) card.scrollIntoView({ behavior: "smooth", block: "center" });
      }, "btn btn--primary"));
    } else if (project.status === "awaiting_confirmation") {
      actions.appendChild(button("查看剧本并决定", function () {
        location.hash = "#/project/" + encodeURIComponent(project.id) + "/vn";
      }, "btn btn--primary"));
    } else if (project.mode === "vn" && project.status === "needs_user") {
      actions.appendChild(button("查看剧本并决定", function () {
        location.hash = "#/project/" + encodeURIComponent(project.id) + "/vn";
      }, "btn btn--primary"));
    } else if (project.status === "needs_user") {
      actions.appendChild(button("查看并决定", function () {
        location.hash = "#/project/" + encodeURIComponent(project.id);
      }, "btn btn--primary"));
    } else if (["created", "failed", "cancelled"].indexOf(project.status) >= 0) {
      actions.appendChild(button("开始 / 继续", async function () {
        try { await API.start(project.id, {}); showToast("任务已启动"); location.reload(); } catch (error) { showToast(error.message); }
      }, "btn btn--primary"));
    }
    actions.appendChild(button("导出", function () { openExport(project.id); }, "btn btn--ghost"));
    actions.appendChild(button("删除", function () { deleteProject(project.id); }, "btn btn--danger"));
    header.appendChild(actions);
    return header;
  }

  function projectTabs(projectId, active, tabs, vn) {
    var bar = el("nav", "tabbar");
    var labels = { overview: "概览", manuscript: "正文", quality: "质检", vn: "视觉小说", bible: "圣经", context: "上下文", chat: "制作人" };
    tabs.forEach(function (tab) {
      if (tab === "vn" && !vn) return;
      var node = el("a", "tab" + (tab === active ? " is-active" : ""), labels[tab] || tab);
      node.href = "#/project/" + encodeURIComponent(projectId) + (tab === "overview" ? "" : "/" + tab);
      bar.appendChild(node);
    });
    return bar;
  }

  function renderOverviewTab(body, projectId, summary, manuscript, quality, vn, cost) {
    var grid = el("div", "overview-grid");
    var project = summary.project;
    var statusCard = card("状态", null);
    statusCard.appendChild(el("p", "big-status " + statusClass(project.status), statusName(project.status)));
    var info = el("dl", "kv");
    [["模式", modeName(project.mode)], ["创建", shortTime(project.created_at)], ["更新", shortTime(project.updated_at)]].forEach(function (item) {
      var row = el("div", "");
      row.appendChild(el("dt", "", item[0])); row.appendChild(el("dd", "", item[1]));
      info.appendChild(row);
    });
    statusCard.appendChild(info);
    var live = el("div", "live-log");
    live.id = "live-log";
    statusCard.appendChild(live);
    var liveStatus = el("p", "live-status");
    liveStatus.id = "live-status";
    statusCard.appendChild(liveStatus);
    grid.appendChild(statusCard);

    var stageCard = card("阶段", null);
    var stages = project.stages || {};
    var timeline = el("ol", "timeline");
    Object.keys(stages).forEach(function (key) {
      var stage = stages[key] || {};
      var item = el("li", "timeline__item " + statusClass(stage.status));
      item.appendChild(el("b", "", key));
      item.appendChild(el("span", "", (stage.status || "") + (stage.message ? " · " + stage.message : "")));
      timeline.appendChild(item);
    });
    if (!timeline.children.length) timeline.appendChild(el("li", "muted", "还没有阶段记录。"));
    stageCard.appendChild(timeline);
    grid.appendChild(stageCard);

    var costCard = card("成本", null);
    var costValue = (cost && cost.cost) || project.cost || {};
    var budget = (cost && cost.budget) || {};
    var costDl = el("dl", "kv");
    [["文本调用", (costValue.text_calls || 0) + " / " + (budget.text_calls || "—")], ["生图", (costValue.images || 0) + " / " + (budget.images || "—")], ["TTS 字符", (costValue.tts_chars || 0) + " / " + (budget.tts_chars || "—")]].forEach(function (item) {
      var row = el("div", ""); row.appendChild(el("dt", "", item[0])); row.appendChild(el("dd", "", item[1])); costDl.appendChild(row);
    });
    costCard.appendChild(costDl);
    if (quality && quality.quality) {
      costCard.appendChild(el("p", "note", "质量：" + (quality.quality.verdict || "") + " · " + (quality.quality.score || 0) + " 分"));
    }
    if (vn && vn.index) costCard.appendChild(link("打开视觉小说 →", vn.play_url, "btn btn--ghost"));
    grid.appendChild(costCard);

    if (summary.clarification && (summary.clarification.questions || []).length) {
      grid.appendChild(clarificationCard(projectId, summary.clarification));
    }
    body.appendChild(grid);
    if (project.status === "awaiting_confirmation") {
      body.appendChild(scriptConfirmationCard(projectId, summary, vn));
    }
    if (project.status === "needs_user") {
      body.appendChild(needsUserCard(projectId, summary, quality, vn));
    }
    body.appendChild(decisionPanel(summary));
  }

  function scriptConfirmationCard(projectId, summary, vn) {
    var script = (vn && vn.script) || {};
    var scenes = script.scenes || [];
    var dialogueCount = 0;
    scenes.forEach(function (scene) {
      (scene.steps || []).forEach(function (step) {
        if (step.type === "dialogue") dialogueCount += 1;
      });
    });
    var panel = card("改编剧本已拟定", null, "panel--warn");
    var review = (vn && vn.review) || {};
    var reviewIssues = review.issues || review.blockers || [];
    var reviewPassed = (review.verdict || review.status) === "pass" && !reviewIssues.length;
    panel.appendChild(el("p", "", reviewPassed
      ? "剧本已经过改编与监督审核，尚未开始作画、配音和构建。请先查看并确认。"
      : "剧本已生成，监督仍保留意见；尚未开始作画、配音和构建。请查看后决定接受、重新生成或停止。"));
    var castNames = Object.keys(script.characters || {}).map(function (cid) {
      return (script.characters[cid] || {}).name || cid;
    });
    panel.appendChild(el("p", "muted", scenes.length + " 个场景 · " + dialogueCount + " 句台词 · " + castNames.length + " 个人物"));
    if (castNames.length) panel.appendChild(el("p", "muted", "人物：" + castNames.join("、")));
    panel.appendChild(actionRow([
      link("查看剧本并决定 →", "#/project/" + encodeURIComponent(projectId) + "/vn", "btn btn--primary")
    ]));
    return panel;
  }

  function pausedStage(project) {
    var stages = project.stages || {};
    var keys = Object.keys(stages);
    for (var i = keys.length - 1; i >= 0; i -= 1) {
      var stage = stages[keys[i]] || {};
      if (stage.status === "needs_user") return { name: keys[i], stage: stage };
    }
    return null;
  }

  function latestDecision(summary, kinds) {
    var decisions = summary.decisions || [];
    for (var i = decisions.length - 1; i >= 0; i -= 1) {
      if (kinds.indexOf(decisions[i].kind) >= 0) return decisions[i];
    }
    return null;
  }

  function needsUserCard(projectId, summary, quality, vn) {
    var paused = pausedStage(summary.project);
    var decision = latestDecision(summary, ["needs_user", "vn_script_blocked", "supervisor_advisory", "accept_warnings"]);
    var isVn = summary.project.mode === "vn";
    var message = isVn
      ? "剧本已生成，等待你选择：接受、重新生成或停止。"
      : ((paused && paused.stage.message) ||
        (decision && (decision.message || decision.summary)) ||
        "监督闸门已暂停，等待你决定是否重试或检查问题。");
    var panel = card(isVn ? "剧本等待决定" : "需要你决定", null, "panel--warn");
    if (paused && !isVn) panel.appendChild(el("p", "muted", "暂停阶段：" + paused.name));
    panel.appendChild(el("p", "", message));
    var actions = actionRow([]);
    if (isVn) {
      actions.appendChild(link("查看剧本并决定 →", "#/project/" + encodeURIComponent(projectId) + "/vn", "btn btn--primary"));
    } else {
      actions.appendChild(button("接受", async function () {
        try {
          await API.acceptProject(projectId, {});
          showToast("已接受当前成稿");
          location.reload();
        } catch (error) { showToast(error.message); }
      }, "btn btn--primary"));
      actions.appendChild(button("重新生成", async function () {
        try {
          await API.regenerateProject(projectId, {});
          showToast("已重新开始生成");
          location.reload();
        } catch (error) { showToast(error.message); }
      }, "btn btn--ghost"));
      actions.appendChild(button("停止", async function () {
        try {
          await API.stopProject(projectId, {});
          showToast("已停止项目流程");
          location.reload();
        } catch (error) { showToast(error.message); }
      }, "btn btn--danger"));
      if (quality && quality.quality) {
        actions.appendChild(link("查看质量报告 →", "#/project/" + encodeURIComponent(projectId) + "/quality", "btn btn--ghost"));
      }
    }
    panel.appendChild(actions);
    if (!isVn) panel.appendChild(el("p", "note", "接受会把项目标记为完成；重新生成会从当前输入重新执行；停止会保留项目。"));
    return panel;
  }

  function clarificationCard(projectId, clarification) {
    var questions = clarification.questions || [];
    var decisions = clarification.decisions || [];
    var answerFor = {};
    decisions.forEach(function (decision) { answerFor[decision.question_id] = decision; });
    var wrap = card("澄清问题", null, clarification.status === "pending" ? "panel--warn" : "");
    wrap.classList.add("clarification-card");
    var roundLabel = clarification.round ? "第 " + clarification.round + " 轮 · " : "";
    wrap.appendChild(el("p", "muted", roundLabel + "状态：" + (clarification.status || "unknown")));
    var resolvedCount = questions.filter(function (question) {
      var decision = answerFor[question.id];
      return decision && decision.status === "resolved";
    }).length;
    if (clarification.status === "pending" && resolvedCount > 0) {
      wrap.appendChild(el("p", "note", "本轮已确认的回答会保留；新问题请逐条回答后提交。"));
    }
    var form = el("form", "clarify-form");
    questions.forEach(function (question) {
      var item = el("div", "clarify-item");
      item.appendChild(el("b", "", question.question || question.id));
      var meta = [];
      if (question.impact) meta.push("影响：" + question.impact);
      if (question.options && question.options.length) meta.push("选项：" + question.options.join(" / "));
      if (question.default) meta.push("默认：" + question.default);
      if (meta.length) item.appendChild(el("small", "muted", meta.join(" · ")));
      var decision = answerFor[question.id];
      if (decision && decision.status === "resolved") {
        item.appendChild(el("p", "note", "回答：" + (decision.answer || "—") + "（来源：" + (decision.source || "—") + "）"));
      } else {
        var control;
        if (question.options && question.options.length) {
          control = select(question.id, question.default || question.options[0], question.options.map(function (option) { return { value: option, label: option }; }));
        } else {
          control = input(question.id, question.default || "", "text");
        }
        item.appendChild(field("你的回答", control));
      }
      form.appendChild(item);
    });
    if (clarification.status === "pending") {
      form.appendChild(actionRow([button("提交并继续", async function (event) {
        event.preventDefault();
        var data = new FormData(form);
        var answers = {};
        questions.forEach(function (question) {
          var current = data.get(question.id);
          if (current !== null) {
            answers[question.id] = current || "";
            return;
          }
          var decision = answerFor[question.id];
          if (decision && decision.status === "resolved" && decision.answer) {
            answers[question.id] = decision.answer;
          }
        });
        try { await API.clarify(projectId, answers); showToast("已提交，继续创作"); location.reload(); } catch (error) { showToast(error.message); }
      }, "btn btn--primary")]));
    }
    wrap.appendChild(form);
    return wrap;
  }

  function decisionPanel(summary) {
    var panel = card("决策与设定变更", null);
    var list = el("div", "decision-list");
    (summary.decisions || []).slice(-8).reverse().forEach(function (decision) {
      var item = el("div", "decision-item");
      item.appendChild(el("b", "", decision.kind || "decision"));
      item.appendChild(el("span", "", decision.message || decision.question || decision.statement || decision.issue_id || ""));
      item.appendChild(el("small", "muted", shortTime(decision.time)));
      list.appendChild(item);
    });
    if (!list.children.length) list.appendChild(el("p", "muted", "暂无决策记录。"));
    panel.appendChild(list);
    return panel;
  }

  function renderManuscriptTab(body, projectId, manuscript) {
    var wrap = el("div", "manuscript-layout");
    var nav = el("aside", "chapter-nav");
    nav.appendChild(el("h3", "", "章节"));
    var reader = el("div", "panel reader");
    var chapters = manuscript.chapters || [];
    if (!chapters.length) {
      reader.appendChild(mdBlock(manuscript.full_text || "暂无正文。"));
    }
    function show(chapter) {
      clear(reader);
      var title = el("div", "reader__head");
      title.appendChild(el("h2", "", chapter ? chapter.name : "全文"));
      if (chapter) {
        title.appendChild(button("编辑本章", function () { editChapter(projectId, chapter, reader); }, "btn btn--ghost"));
      }
      reader.appendChild(title);
      reader.appendChild(mdBlock(chapter ? chapter.text : manuscript.full_text));
    }
    nav.appendChild(button("全文", function () { show(null); }, "chapter-link"));
    chapters.forEach(function (chapter) {
      nav.appendChild(button(chapter.name, function () { show(chapter); }, "chapter-link"));
    });
    wrap.appendChild(nav);
    wrap.appendChild(reader);
    body.appendChild(wrap);
    show(chapters.length ? chapters[0] : null);
  }

  function editChapter(projectId, chapter, container) {
    clear(container);
    container.appendChild(el("h2", "", "编辑 " + chapter.name));
    var area = input("text", chapter.text, "textarea", { rows: 24, class: "editor" });
    container.appendChild(area);
    var msg = el("p", "form-message");
    container.appendChild(msg);
    container.appendChild(actionRow([
      button("保存并标记待复审", async function () {
        try {
          var result = await API.saveChapter(projectId, chapter.name, area.value);
          msg.textContent = "已保存；" + (result.stale || []).length + " 个章节标记 stale，等待复审。";
          showToast("章节已保存");
        } catch (error) { msg.textContent = error.message; }
      }, "btn btn--primary"),
      button("保存并立即复审", async function () {
        try {
          await API.saveChapter(projectId, chapter.name, area.value);
          msg.textContent = "正在复审…";
          var result = await API.reviewChapter(projectId, chapter.name);
          msg.textContent = "复审：" + result.review.verdict + " · " + result.review.score + " 分";
        } catch (error) { msg.textContent = error.message; }
      }, "btn btn--ghost")
    ]));
  }

  function renderQualityTab(body, projectId, quality, summary) {
    var value = quality.quality || {};
    var grid = el("div", "quality-grid");
    var score = card("质量裁决", null);
    var scoreText = value.score === null || value.score === undefined ? "—" : value.score;
    score.appendChild(el("p", "big-score " + (value.verdict === "pass" ? "is-ok" : "is-warn"), scoreText + " 分"));
    score.appendChild(el("p", "", value.verdict || "—"));
    score.appendChild(el("p", "muted", value.summary || ""));
    var stats = value.stats || {};
    var dl = el("dl", "kv");
    [["章节", stats.chapters || 0], ["字数", stats.chars || 0], ["修复", stats.fixed_issues || 0], ["未解决", stats.open_issues || 0]].forEach(function (item) {
      var row = el("div", ""); row.appendChild(el("dt", "", item[0])); row.appendChild(el("dd", "", item[1])); dl.appendChild(row);
    });
    score.appendChild(dl);
    grid.appendChild(score);
    if (summary.project.mode === "vn") {
      body.appendChild(grid);
      return;
    }
    var issues = card("问题", null);
    var list = el("div", "issue-list");
    (value.issues || []).forEach(function (issue) {
      var item = el("div", "issue " + (issue.severity === "major" || issue.severity === "blocker" ? "is-major" : ""));
      item.appendChild(el("b", "", (issue.id || "") + " · " + (issue.artifact_id || "")));
      item.appendChild(el("span", "", issue.evidence || ""));
      item.appendChild(el("small", "", "状态：" + (issue.status || "open") + " · 规则：" + (issue.rule_id || "—")));
      list.appendChild(item);
    });
    if (!list.children.length) list.appendChild(el("p", "muted", "没有记录问题。"));
    issues.appendChild(list);
    grid.appendChild(issues);
    body.appendChild(grid);
    var report = card("质量报告原文", null);
    report.appendChild(mdBlock(quality.markdown || "暂无 Markdown 报告。"));
    body.appendChild(report);
  }

  function vnScriptCard(projectId, script, summary, options) {
    options = options || {};
    var scenes = script.scenes || [];
    var characters = script.characters || {};
    var dialogueCount = 0;
    var panel = card("改编剧本", null, summary.project.status === "awaiting_confirmation" ? "panel--warn" : "");
    scenes.forEach(function (scene) {
      (scene.steps || []).forEach(function (step) { if (step.type === "dialogue") dialogueCount += 1; });
    });
    var castNames = Object.keys(characters).map(function (cid) {
      return (characters[cid] || {}).name || cid;
    });
    panel.appendChild(el("p", "muted", scenes.length + " 个场景 · " + dialogueCount + " 句台词 · 监督意见随剧本保留；确认后进入作画、配音与构建"));
    if (castNames.length) panel.appendChild(el("p", "muted", "人物：" + castNames.join("、")));
    var list = el("div", "script-scenes");
    scenes.forEach(function (scene, index) {
      var item = el("details", "script-scene");
      if (index === 0) item.open = true;
      var staging = scene.staging || {};
      var head = (scene.title || scene.id || ("场景 " + (index + 1)));
      if (staging.location) head += " · " + staging.location;
      item.appendChild(el("summary", "", head));
      (scene.steps || []).forEach(function (step) {
        if (step.type === "dialogue") {
          var line = el("div", "script-line");
          var speaker = (characters[step.speaker] || {}).name || step.speaker || "？";
          line.appendChild(el("b", "script-speaker", speaker));
          var body = el("div", "");
          body.appendChild(el("span", "", step.text || ""));
          if (options.showSources !== false && step.source) {
            body.appendChild(el("small", "script-source", "来源：" + step.source));
          }
          if (options.showSources !== false && step.speaker_evidence) {
            body.appendChild(el("small", "script-source", "依据：" + step.speaker_evidence));
          }
          line.appendChild(body);
          item.appendChild(line);
        } else if (step.type === "narration") {
          var narration = el("div", "script-line script-line--narration");
          var who = step.mode === "thought"
            ? ((characters[step.speaker] || {}).name || step.speaker || "人物") + "（心声）"
            : "旁白";
          narration.appendChild(el("b", "script-speaker", who));
          narration.appendChild(el("span", "", step.text || ""));
          item.appendChild(narration);
        }
      });
      list.appendChild(item);
    });
    panel.appendChild(list);
    return panel;
  }

  function vnDecisionCard(projectId, summary) {
    var status = summary.project.status;
    var panel = card("由你决定", null, "panel--warn");
    panel.appendChild(el("p", "", "请先查看上面的改编剧本，然后选择下一步。"));
    panel.appendChild(el("p", "muted", "接受：带着当前剧本进入作画、配音和构建。重新生成：重新改编剧本。停止：保留项目，停止本次流程。"));
    panel.appendChild(actionRow([
      button("接受", async function () {
        try {
          await API.acceptVn(projectId, {});
          showToast("已接受剧本，开始生成视觉小说");
          location.reload();
        } catch (error) { showToast(error.message); }
      }, "btn btn--primary"),
      button("重新生成", async function () {
        try {
          await API.regenerateVn(projectId, {});
          showToast("已重新开始生成剧本");
          location.reload();
        } catch (error) { showToast(error.message); }
      }, "btn btn--ghost"),
      button("停止", async function () {
        try {
          await API.stopVn(projectId, {});
          showToast("已停止视觉小说流程");
          location.reload();
        } catch (error) { showToast(error.message); }
      }, "btn btn--danger")
    ]));
    return panel;
  }

  function renderVnTab(body, projectId, vn, summary) {
    if (!vn || !vn.index) {
      var status = summary.project.status;
      if (vn && vn.script) {
        body.appendChild(vnScriptCard(projectId, vn.script, summary, { showSources: false }));
      }
      if (status === "awaiting_confirmation" || status === "needs_user") {
        body.appendChild(vnDecisionCard(projectId, summary));
        return;
      }
      if (status === "running") {
        body.appendChild(card("正在生成", null));
        return;
      }
      if (status === "cancelled") {
        body.appendChild(card("已停止", null, "panel--warn"));
        return;
      }
      if ((!vn || !vn.script) && (status === "needs_user" || status === "awaiting_confirmation")) {
        body.appendChild(vnDecisionCard(projectId, summary));
        return;
      }
      var empty = card("还没有视觉小说", null);
      empty.appendChild(el("p", "", "从当前正文改编，生成可双击的 HTML5 播放器。Mock 模式用占位资源。"));
      var form = el("div", "vn-controls");
      form.appendChild(field("档位", select("tier", "preview", [
        { value: "preview", label: "预览" }, { value: "standard", label: "标准" }, { value: "full", label: "完整" }
      ])));
      form.appendChild(field("配音", select("voice", "key", [
        { value: "off", label: "关闭" }, { value: "key", label: "关键台词" }, { value: "full", label: "全量" }
      ])));
      empty.appendChild(form);
      empty.appendChild(actionRow([button("构建视觉小说", async function () {
        var data = new FormData(form);
        try { await API.buildVn(projectId, { tier: data.get("tier"), voice: data.get("voice") }); showToast("已开始构建"); location.reload(); } catch (error) { showToast(error.message); }
      }, "btn btn--primary")]));
      body.appendChild(empty);
      return;
    }
    var top = card("试玩", null);
    top.appendChild(actionRow([
      link("打开播放器 →", vn.play_url, "btn btn--primary"),
      button("重新构建", function () {
        openVnBuild(projectId);
      }, "btn btn--ghost"),
      button("导出 zip", async function () {
        try { var result = await API.exportVn(projectId); showToast("已导出：" + result.path); window.location = result.download; } catch (error) { showToast(error.message); }
      }, "btn btn--ghost")
    ]));
    var frame = el("iframe", "vn-frame");
    frame.src = vn.play_url;
    frame.title = "视觉小说试玩";
    top.appendChild(frame);
    body.appendChild(top);
    var stats = (vn.build && vn.build.stats) || {};
    var review = vn.build && vn.build.supervisor;
    var grid = el("div", "vn-meta-grid");
    if (review) {
      var reviewCard = card("脚本监督", null);
      reviewCard.appendChild(el("p", "big-status " + (review.verdict === "pass" ? "is-ok" : "is-warn"), review.verdict + " · " + (review.score || 0) + " 分"));
      reviewCard.appendChild(el("p", "", review.summary || ""));
      var reviewList = el("div", "decision-list");
      (review.issues || []).slice(0, 6).forEach(function (issue) {
        var row = el("div", "decision-item");
        row.appendChild(el("b", "", issue.id || ""));
        row.appendChild(el("span", "", issue.evidence || issue.category || ""));
        row.appendChild(el("small", "muted", issue.severity || ""));
        reviewList.appendChild(row);
      });
      reviewCard.appendChild(reviewList);
      grid.appendChild(reviewCard);
    }
    var statCard = card("脚本", null);
    statCard.appendChild(el("p", "", (stats.scenes || 0) + " 个场景 · " + (stats.backgrounds || 0) + " 张背景 · " + (stats.dialogue || 0) + " 句台词 · " + (stats.thoughts || 0) + " 条心声 · " + (stats.text_chars || 0) + " 字"));
    statCard.appendChild(el("p", "muted", "资源清单：" + ((vn.assets && vn.assets.resources) || []).length + " 项"));
    grid.appendChild(statCard);
    var artCard = card("资产", null);
    var artList = el("div", "asset-grid");
    ((vn.art && vn.art.assets) || []).forEach(function (asset) {
      var item = el("div", "asset-card");
      var img = el("img", "");
      img.src = "/api/projects/" + encodeURIComponent(projectId) + "/files/" + encodeURIComponent(asset.file);
      img.alt = asset.kind || "asset";
      item.appendChild(img);
      item.appendChild(el("b", "", asset.kind || "asset"));
      item.appendChild(el("small", "", asset.provider + " · " + asset.status));
      if (asset.status === "placeholder") {
        item.appendChild(button("重绘", async function () {
          try {
            await API.retryAsset(projectId, asset.id);
            showToast("已重绘：" + asset.id);
            location.reload();
          } catch (error) { showToast(error.message); }
        }, "btn btn--ghost asset-retry"));
      }
      artList.appendChild(item);
    });
    artCard.appendChild(artList);
    grid.appendChild(artCard);
    var cast = (vn.voice && vn.voice.cast) || null;
    if (cast) {
      var castCard = card("选角", null);
      var castList = el("div", "decision-list");
      (cast.cast || []).forEach(function (item) {
        var row = el("div", "decision-item");
        row.appendChild(el("b", "", item.character_id));
        row.appendChild(el("span", "", item.voice_id + " · " + (item.reason || "")));
        row.appendChild(el("small", "muted", "语速 " + (item.speed || 1)));
        castList.appendChild(row);
      });
      if (cast.narration) {
        var row = el("div", "decision-item");
        row.appendChild(el("b", "", "旁白"));
        row.appendChild(el("span", "", cast.narration.voice_id));
        castList.appendChild(row);
      }
      castCard.appendChild(castList);
      grid.appendChild(castCard);
    }
    body.appendChild(grid);
    var script = card("脚本预览", null);
    script.appendChild(mdBlock(JSON.stringify(vn.script || {}, null, 2), "code-block"));
    body.appendChild(script);
  }

  function openVnBuild(projectId) {
    var form = el("form", "form-panel");
    form.appendChild(field("档位", select("tier", "preview", [
      { value: "preview", label: "预览" }, { value: "standard", label: "标准" }, { value: "full", label: "完整" }
    ])));
    form.appendChild(field("配音", select("voice", "key", [
      { value: "off", label: "关闭" }, { value: "key", label: "关键台词" }, { value: "full", label: "全量" }
    ])));
    form.appendChild(actionRow([button("开始构建", async function () {
      var data = new FormData(form);
      try { await API.buildVn(projectId, { tier: data.get("tier"), voice: data.get("voice") }); closeModal(); showToast("已开始构建"); location.reload(); } catch (error) { showToast(error.message); }
    }, "btn btn--primary")]));
    openModal("重新构建视觉小说", form);
  }

  function renderBibleTab(body, projectId, bible) {
    var value = (bible && bible.bible) || {};
    var panel = card("世界观圣经", null);
    panel.appendChild(el("p", "muted", "保存后会标记章节 stale，等待复审。直接编辑 JSON，请保持结构。"));
    var area = input("bible", JSON.stringify(value, null, 2), "textarea", { rows: 28, class: "editor code-editor" });
    panel.appendChild(area);
    var msg = el("p", "form-message");
    panel.appendChild(msg);
    panel.appendChild(actionRow([button("保存圣经", async function () {
      try {
        var parsed = JSON.parse(area.value);
        var result = await API.saveBible(projectId, parsed);
        msg.textContent = "已保存；本地规则问题 " + (result.issues || []).length + " 项。";
        showToast("圣经已保存");
      } catch (error) { msg.textContent = error.message; }
    }, "btn btn--primary")]));
    body.appendChild(panel);
    var questions = Array.isArray(value.questions) ? value.questions : [];
    if (questions.length) {
      var qCard = card("圣经中的澄清问题", null);
      qCard.appendChild(el("p", "muted", "逐题选择或填写答案；应用后会写入圣经，并加入后续创作假设。"));
      var qList = el("div", "question-list");
      var questionControls = [];
      questions.forEach(function (question, index) {
        var item = el("fieldset", "question-item");
        var title = (question.field ? question.field + " · " : "") + (question.question || ("问题 " + (index + 1)));
        item.appendChild(el("legend", "", title));
        var selected = question.answer || question.default || "";
        var controls = [];
        var options = Array.isArray(question.options) ? question.options : [];
        if (options.length) {
          var group = el("div", "question-options");
          options.forEach(function (option) {
            var optionLabel = el("label", "question-option");
            var radio = input("bible_question_" + index, option, "radio", {
              name: "bible_question_" + index
            });
            radio.checked = String(option) === String(selected);
            optionLabel.appendChild(radio);
            optionLabel.appendChild(document.createTextNode(option));
            group.appendChild(optionLabel);
            controls.push(radio);
          });
          item.appendChild(group);
        } else {
          var freeText = input("bible_question_" + index, selected, "text");
          item.appendChild(field("你的回答", freeText));
          controls.push(freeText);
        }
        var bits = [];
        if (question.default) bits.push("默认：" + question.default);
        if (question.impact) bits.push("影响：" + question.impact);
        if (bits.length) item.appendChild(el("small", "muted", bits.join(" · ")));
        if (question.answer) item.appendChild(el("p", "note", "已记录：" + question.answer));
        qList.appendChild(item);
        questionControls.push(controls);
      });
      qCard.appendChild(qList);
      qCard.appendChild(actionRow([button("应用选择并保存", async function () {
        var parsed;
        try {
          parsed = JSON.parse(area.value);
        } catch (error) {
          msg.textContent = "JSON 解析失败：" + error.message;
          return;
        }
        var parsedQuestions = Array.isArray(parsed.questions) ? parsed.questions : [];
        questions.forEach(function (question, index) {
          var controls = questionControls[index] || [];
          var answer = "";
          for (var i = 0; i < controls.length; i += 1) {
            if (controls[i].type === "radio") {
              if (controls[i].checked) { answer = controls[i].value; break; }
            } else {
              answer = String(controls[i].value || "").trim();
              break;
            }
          }
          if (!answer) return;
          var target = parsedQuestions[index];
          if (!target || typeof target !== "object") {
            target = {};
            parsedQuestions[index] = target;
          }
          target.answer = answer;
          target.answer_source = "user";
          var note = (question.question || question.field || ("问题 " + (index + 1))) +
            " → " + answer + "（用户选择）";
          parsed.assumptions = Array.isArray(parsed.assumptions) ? parsed.assumptions : [];
          if (parsed.assumptions.indexOf(note) < 0) parsed.assumptions.push(note);
        });
        parsed.questions = parsedQuestions;
        try {
          var result = await API.saveBible(projectId, parsed);
          area.value = JSON.stringify(parsed, null, 2);
          msg.textContent = "已应用选择并保存；本地规则问题 " + (result.issues || []).length + " 项。";
          showToast("澄清选择已保存");
        } catch (error) {
          msg.textContent = error.message;
        }
      }, "btn btn--primary")]));
      body.appendChild(qCard);
    }
  }

  async function renderContextTab(body, projectId) {
    var panel = card("上下文清单", null);
    panel.appendChild(el("p", "muted", "每次模型调用前的上下文装配记录；可检查裁剪顺序与 token 预算。"));
    body.appendChild(panel);
    try {
      var value = await API.context(projectId);
      var list = el("div", "context-list");
      (value.manifests || []).slice().reverse().forEach(function (entry) {
        var item = el("details", "context-item");
        item.appendChild(el("summary", "", entry.run_id + " · " + ((entry.manifest && entry.manifest.blocks) || []).length + " blocks"));
        item.appendChild(mdBlock(JSON.stringify(entry.manifest, null, 2), "code-block"));
        list.appendChild(item);
      });
      if (!list.children.length) list.appendChild(el("p", "muted", "暂无上下文清单。"));
      panel.appendChild(list);
    } catch (error) {
      panel.appendChild(el("p", "muted", error.message));
    }
  }

  async function renderChatTab(body, projectId) {
    var panel = card("制作人", null, "chat-panel");
    panel.appendChild(el("p", "muted chat-intro", "制作人会结合项目状态、监督意见与下一步行动回答。对话只保存在本地项目里。"));
    var list = el("div", "chat-list");
    var empty = el("p", "empty-state chat-empty", "读取对话中…");
    list.appendChild(empty);
    var form = el("form", "chat-form");
    var area = input("message", "", "textarea", {
      rows: 3,
      placeholder: "例如：第 2 章为什么被打回？下一步先修哪里？"
    });
    form.appendChild(field("询问制作人", area, "Ctrl/⌘ + Enter 发送；对话会作为后续项目的上下文。"));
    var send = button("发送", async function (event) {
      event.preventDefault();
      var message = area.value.trim();
      if (!message || send.disabled) return;
      area.value = "";
      appendMessage("user", message);
      send.disabled = true;
      try {
        var result = await API.chatSend(projectId, message);
        appendMessage("assistant", result.reply);
      } catch (error) {
        appendMessage("assistant", "错误：" + error.message);
      } finally {
        send.disabled = false;
        area.focus();
      }
    }, "btn btn--primary");
    form.appendChild(actionRow([send, el("span", "muted chat-hint", "对话按项目隔离，不会上传到其他项目。")]));
    panel.appendChild(list);
    panel.appendChild(form);
    body.appendChild(panel);

    function appendMessage(role, content, time) {
      if (empty.parentNode) empty.remove();
      list.appendChild(chatLine(role, content, time));
      list.scrollTop = list.scrollHeight;
    }

    area.addEventListener("keydown", function (event) {
      if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
        event.preventDefault();
        send.click();
      }
    });

    try {
      var history = await API.chat(projectId);
      var messages = history.messages || [];
      if (!messages.length) {
        empty.textContent = "还没有对话。可以先问制作人项目现在卡在哪里，或下一步该做什么。";
      }
      messages.forEach(function (message) {
        appendMessage(message.role, message.content, message.time);
      });
    } catch (error) {
      empty.textContent = "对话读取失败：" + error.message;
    }
  }

  function chatLine(role, content, time) {
    var line = el("div", "chat-line chat-line--" + role);
    line.appendChild(el("b", "", role === "user" ? "你" : "制作人"));
    line.appendChild(el("p", "", content));
    if (time) line.appendChild(el("small", "chat-time", shortTime(time)));
    return line;
  }

  function openExport(projectId) {
    var form = el("form", "form-panel");
    form.appendChild(field("格式", select("format", "zip", [
      { value: "md", label: "Markdown" }, { value: "txt", label: "纯文本" }, { value: "zip", label: "ZIP（成稿 + 圣经 + VN）" }
    ])));
    form.appendChild(actionRow([button("导出", async function () {
      var data = new FormData(form);
      try {
        var result = await API.exportProject(projectId, data.get("format"));
        closeModal();
        showToast("已导出：" + result.path);
        window.location = result.download;
      } catch (error) { showToast(error.message); }
    }, "btn btn--primary")]));
    openModal("导出项目", form);
  }

  async function deleteProject(projectId) {
    if (!window.confirm("删除项目会移除本地目录，无法撤销。确定？")) return;
    try {
      await API.deleteProject(projectId);
      showToast("项目已删除");
      location.hash = "#/projects";
    } catch (error) { showToast(error.message); }
  }

  // ------------------------------------------------------------------
  // 技能库 / 设置
  // ------------------------------------------------------------------
  async function renderSkills() {
    setNav("skills");
    closeEvents();
    var view = $("#view");
    clear(view);
    var head = el("div", "page-head");
    var left = el("div", "");
    left.appendChild(el("p", "eyebrow", "SKILL LIBRARY"));
    left.appendChild(el("h1", "", "六个角色"));
    left.appendChild(el("p", "muted", "Skill 文件是权限上限与系统提示词；运行时通过 SubAgent 装配上下文。"));
    head.appendChild(left);
    view.appendChild(head);
    try {
      var skills = await API.skills();
      var grid = el("div", "skill-grid");
      skills.forEach(function (skill) {
        var panel = el("article", "panel skill-card");
        var top = el("div", "skill-card__top");
        top.appendChild(el("span", "tag", skill.role));
        top.appendChild(el("span", "muted", "v" + skill.version));
        panel.appendChild(top);
        panel.appendChild(el("h3", "", skill.name));
        panel.appendChild(el("p", "", skill.description));
        var meta = el("p", "muted", "工具：" + (skill.tools || []).join("、") + " · 温度 " + skill.temperature);
        panel.appendChild(meta);
        var details = el("details", "");
        details.appendChild(el("summary", "", "查看 Skill 正文"));
        details.appendChild(mdBlock(skill.body, "skill-body"));
        panel.appendChild(details);
        grid.appendChild(panel);
      });
      view.appendChild(grid);
    } catch (error) { renderError(error); }
  }

  async function renderSettings() {
    setNav("settings");
    closeEvents();
    var view = $("#view");
    clear(view);
    var head = el("div", "page-head");
    var left = el("div", "");
    left.appendChild(el("p", "eyebrow", "SETTINGS"));
    left.appendChild(el("h1", "", "设置"));
    left.appendChild(el("p", "muted", "密钥只写本地 .env；页面只显示掩码。保存后立即重载配置。"));
    head.appendChild(left);
    view.appendChild(head);
    var panel = el("div", "panel settings-panel");
    panel.appendChild(el("p", "muted", "读取中…"));
    view.appendChild(panel);
    try {
      var data = await API.settings();
      clear(panel);
      var form = el("form", "settings-form");
      (data.groups || []).forEach(function (group) {
        var block = el("section", "settings-group");
        block.appendChild(el("h3", "", group.label));
        var grid = el("div", "form-grid");
        group.fields.forEach(function (fieldDef) {
          var control;
          if (fieldDef.type === "select") {
            control = select(fieldDef.key, fieldDef.value, fieldDef.choices || []);
          } else if (fieldDef.type === "bool") {
            control = select(fieldDef.key, fieldDef.value ? "true" : "false", [{ value: "true", label: "开" }, { value: "false", label: "关" }]);
          } else {
            control = input(fieldDef.key, fieldDef.value, fieldDef.type === "password" ? "password" : (fieldDef.type === "number" ? "number" : "text"));
          }
          control.dataset.secret = fieldDef.secret ? "1" : "";
          grid.appendChild(field(fieldDef.label, control, fieldDef.configured ? "已配置" : "未配置"));
        });
        block.appendChild(grid);
        form.appendChild(block);
      });
      var msg = el("p", "form-message");
      form.appendChild(msg);
      form.appendChild(actionRow([
        button("保存设置", async function (event) {
          event.preventDefault();
          var values = {};
          form.querySelectorAll("input,select,textarea").forEach(function (node) {
            if (node.name) values[node.name] = node.value;
          });
          try {
            await API.saveSettings(values, []);
            msg.textContent = "已保存并重载。";
            showToast("设置已保存");
            route();
          } catch (error) { msg.textContent = error.message; }
        }, "btn btn--primary"),
        button("测试文本/搜索", async function () {
          try {
            var result = await API.testSettings(["text", "search"]);
            openModal("连接测试", testResultView(result.results));
          } catch (error) { showToast(error.message); }
        }, "btn btn--ghost"),
        button("测试图像/语音", async function () {
          if (!window.confirm("图像/语音测试会产生真实调用费用，继续？")) return;
          try {
            var result = await API.testSettings(["image", "voice"]);
            openModal("连接测试", testResultView(result.results));
          } catch (error) { showToast(error.message); }
        }, "btn btn--ghost")
      ]));
      panel.appendChild(form);
      panel.appendChild(envImportPanel());
      panel.appendChild(el("p", "muted", "缺失配置：" + ((data.missing || []).join("、") || "无")));
    } catch (error) {
      clear(panel);
      panel.appendChild(el("p", "", error.message));
    }
  }

  function testResultView(results) {
    var wrap = el("div", "test-results");
    (results || []).forEach(function (item) {
      var row = el("div", "test-result " + (item.status === "ok" ? "is-ok" : "is-warn"));
      row.appendChild(el("b", "", item.service));
      row.appendChild(el("span", "", item.status + " · " + (item.latency_ms || 0) + "ms"));
      row.appendChild(el("small", "", item.message || item.code || ""));
      wrap.appendChild(row);
    });
    return wrap;
  }

  function envImportPanel() {
    var panel = el("section", "settings-group");
    panel.appendChild(el("h3", "", "导入 .env"));
    panel.appendChild(el("p", "muted", "只导入白名单内的键；预览不会写入。"));
    var area = input("env", "", "textarea", { rows: 6, placeholder: "MAIN_API_URL=...\nMAIN_API_KEY=..." });
    panel.appendChild(area);
    var preview = el("div", "env-preview");
    panel.appendChild(preview);
    panel.appendChild(actionRow([
      button("预览", async function () {
        try {
          var result = await API.previewEnv(area.value);
          clear(preview);
          preview.appendChild(el("p", "", "可导入 " + result.count + " 项；忽略 " + result.ignored.length + " 项。"));
          Object.keys(result.updates || {}).forEach(function (key) {
            preview.appendChild(el("p", "muted", key + " = " + result.updates[key]));
          });
        } catch (error) { preview.textContent = error.message; }
      }, "btn btn--ghost"),
      button("确认导入", async function () {
        try {
          var result = await API.applyEnv(area.value);
          showToast("已导入 " + result.updated.length + " 项");
          route();
        } catch (error) { showToast(error.message); }
      }, "btn btn--primary")
    ]));
    return panel;
  }

  // ------------------------------------------------------------------
  // 路由
  // ------------------------------------------------------------------
  async function route() {
    closeModal();
    var hash = location.hash.replace(/^#/, "") || "/";
    var path = hash.split("?")[0];
    if (path === "/" || path === "") return renderHome();
    if (path === "/projects") return renderProjects();
    if (path === "/skills") return renderSkills();
    if (path === "/settings") return renderSettings();
    var match = path.match(/^\/new\/(wish|continue|vn)$/);
    if (match) return renderNew(match[1]);
    match = path.match(/^\/project\/([^/]+)(?:\/([A-Za-z]+))?$/);
    if (match) return renderProject(decodeURIComponent(match[1]), match[2] || "overview");
    renderError({ message: "页面不存在：" + path });
  }

  async function boot() {
    try {
      state.health = await API.health();
      setStatus(state.health.mock ? "mock" : "online", state.health.mock ? "Mock 模式" : "后端在线");
    } catch (error) {
      setStatus("offline", "后端离线");
    }
    window.addEventListener("hashchange", route);
    $("#modal-close").addEventListener("click", closeModal);
    $("#modal").addEventListener("click", function (event) {
      if (event.target === $("#modal")) closeModal();
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape") closeModal();
    });
    route();
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
