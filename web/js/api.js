(function () {
  "use strict";

  async function getJSON(path) {
    const response = await fetch(path, {
      headers: { Accept: "application/json" },
      cache: "no-store"
    });

    let body = null;
    try {
      body = await response.json();
    } catch (error) {
      throw new Error("后端返回了非 JSON 响应");
    }

    if (!response.ok || body.ok === false) {
      const detail = body && body.error ? body.error : {};
      const err = new Error(detail.message || `HTTP ${response.status}`);
      err.code = detail.code || "HTTP_ERROR";
      err.hint = detail.hint || "";
      err.status = response.status;
      throw err;
    }

    return body.data;
  }

  window.StellarAPI = {
    health: function () {
      return getJSON("/api/health");
    },
    projects: function () {
      return getJSON("/api/projects");
    },
    project: function (id) {
      return getJSON("/api/projects/" + encodeURIComponent(id));
    },
    context: function (id) {
      return getJSON("/api/projects/" + encodeURIComponent(id) + "/context");
    },
    quality: function (id) {
      return getJSON("/api/projects/" + encodeURIComponent(id) + "/quality");
    },
    manuscript: function (id) {
      return getJSON("/api/projects/" + encodeURIComponent(id) + "/manuscript");
    },
    chat: function (id) {
      return getJSON("/api/projects/" + encodeURIComponent(id) + "/chat");
    },
    decisions: function (id) {
      return getJSON("/api/projects/" + encodeURIComponent(id) + "/decisions");
    }
  };
})();
