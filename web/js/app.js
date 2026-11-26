(function () {
  "use strict";

  const MODE_NAMES = {
    wish: "许愿式创作",
    continue: "残篇续写",
    vn: "视觉小说"
  };

  const $ = (selector, root) => (root || document).querySelector(selector);

  let toastTimer = null;

  function showToast(message) {
    const toast = $("#toast");
    if (!toast) return;
    toast.textContent = message;
    toast.classList.add("is-visible");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => {
      toast.classList.remove("is-visible");
    }, 3200);
  }

  function setStatus(state, text) {
    const pill = $("#status-pill");
    const label = $("#status-text");
    if (pill) pill.dataset.state = state;
    if (label) label.textContent = text;
  }

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function renderHealth(data) {
    const isMock = Boolean(data.mock);
    const missing = Array.isArray(data.missing_keys) ? data.missing_keys : [];
    setStatus(isMock ? "mock" : "online", isMock ? "Mock 模式" : "后端在线");

    const note = $("#health-note");
    if (note) {
      if (isMock) {
        note.textContent = "Mock 模式：页面可用，不调用任何外部 API。";
      } else if (missing.length) {
        note.textContent = `后端在线；${missing.length} 项模型配置未设置，真实调用前请补全 .env。`;
      } else {
        note.textContent = "后端在线，四类服务配置齐全。";
      }
    }

    const list = $("#health-list");
    if (list) {
      list.replaceChildren();
      [
        ["名称", `${data.name} / ${data.name_en}`],
        ["版本", `v${data.version} · ${data.phase}`],
        ["运行模式", isMock ? "Mock（无外部调用）" : "真实服务"],
        ["Python", data.python],
        ["端口", String(data.config && data.config.app ? data.config.app.port : "")],
        ["时间", data.time || "—"]
      ].forEach(([key, value]) => {
        const row = element("div");
        row.append(element("dt", "", key), element("dd", "", value));
        list.append(row);
      });
    }

    renderConfig(data.config || {});
  }

  function renderConfig(config) {
    const list = $("#config-list");
    if (!list) return;
    list.replaceChildren();

    const items = [
      {
        service: config.main,
        name: "主模型",
        detail: (service) =>
          [service.model, service.protocol, service.thinking === "off" ? "thinking off" : null]
            .filter(Boolean)
            .join(" · ")
      },
      {
        service: config.image,
        name: "图像模型",
        detail: (service) =>
          [service.model, service.size, service.quality].filter(Boolean).join(" · ")
      },
      {
        service: config.voice,
        name: "语音模型",
        detail: (service) => service.model || ""
      },
      {
        service: config.search,
        name: "网络搜索",
        detail: (service) =>
          service.configured ? `每次 ${service.count} 条 · ${service.freshness}` : ""
      }
    ];

    items.forEach((item) => {
      const service = item.service || {};
      const li = element("li");
      const dot = element("span", `dot ${service.configured ? "dot--ok" : "dot--muted"}`);
      dot.setAttribute("aria-hidden", "true");
      const text = element("span", "config-item");
      text.append(element("b", "", item.name));
      text.append(
        element(
          "small",
          "",
          service.configured ? item.detail(service) || "已配置" : "未配置（可先使用 Mock 模式）"
        )
      );
      li.append(dot, text);
      list.append(li);
    });
  }

  async function boot() {
    try {
      const health = await window.StellarAPI.health();
      renderHealth(health);
    } catch (error) {
      setStatus("offline", "后端离线");
      const note = $("#health-note");
      if (note) {
        note.textContent =
          "无法连接后端。请确认已运行 python run.py，并检查端口 14112。";
      }
      const list = $("#health-list");
      if (list) {
        list.replaceChildren();
        const row = element("div");
        row.append(
          element("dt", "", "错误"),
          element("dd", "", error && error.message ? error.message : "未知错误")
        );
        list.append(row);
      }
      const config = $("#config-list");
      if (config) {
        config.replaceChildren();
        const li = element("li");
        const dot = element("span", "dot dot--muted");
        dot.setAttribute("aria-hidden", "true");
        li.append(dot, element("span", "", "后端离线，配置不可用"));
        config.append(li);
      }
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    boot();

    document.querySelectorAll("[data-mode]").forEach((button) => {
      button.addEventListener("click", () => {
        const mode = button.getAttribute("data-mode");
        const name = MODE_NAMES[mode] || "该模式";
        if (mode === "wish") {
          showToast("P1：在终端运行 python scripts/run_wish.py --quiet；Web 创建页将在 P4 接入。");
          return;
        }
        showToast(`「${name}」将在后续里程碑开放；P1 的许愿流水线已在 CLI 可用。`);
      });
    });

    document.querySelectorAll("[data-scroll]").forEach((button) => {
      button.addEventListener("click", () => {
        const target = $(button.getAttribute("data-scroll"));
        if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    });
  });
})();
