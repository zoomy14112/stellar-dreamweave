(function () {
  "use strict";

  async function request(path, options) {
    const init = Object.assign({ headers: { Accept: "application/json" }, cache: "no-store" }, options || {});
    if (init.body && typeof init.body !== "string") {
      init.headers = Object.assign({}, init.headers, { "Content-Type": "application/json" });
      init.body = JSON.stringify(init.body);
    }
    const response = await fetch(path, init);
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

  function get(path) { return request(path); }
  function post(path, body) { return request(path, { method: "POST", body: body || {} }); }
  function put(path, body) { return request(path, { method: "PUT", body: body || {} }); }
  function del(path) { return request(path, { method: "DELETE" }); }

  function projectPath(id, suffix) {
    return "/api/projects/" + encodeURIComponent(id) + (suffix || "");
  }

  window.StellarAPI = {
    request: request,
    health: function () { return get("/api/health"); },
    projects: function () { return get("/api/projects"); },
    createProject: function (body) { return post("/api/projects", body); },
    project: function (id) { return get(projectPath(id)); },
    context: function (id) { return get(projectPath(id, "/context")); },
    quality: function (id) { return get(projectPath(id, "/quality")); },
    manuscript: function (id) { return get(projectPath(id, "/manuscript")); },
    chat: function (id) { return get(projectPath(id, "/chat")); },
    chatSend: function (id, message) { return post(projectPath(id, "/chat"), { message: message }); },
    decisions: function (id) { return get(projectPath(id, "/decisions")); },
    bible: function (id) { return get(projectPath(id, "/bible")); },
    saveBible: function (id, bible) { return put(projectPath(id, "/bible"), { bible: bible }); },
    saveChapter: function (id, chapter, text) {
      return put(projectPath(id, "/manuscript/" + encodeURIComponent(chapter)), { text: text });
    },
    reviewChapter: function (id, chapter) {
      return post(projectPath(id, "/manuscript/" + encodeURIComponent(chapter) + "/review"), {});
    },
    cost: function (id) { return get(projectPath(id, "/cost")); },
    sources: function (id) { return get(projectPath(id, "/sources")); },
    start: function (id, body) { return post(projectPath(id, "/start"), body || {}); },
    resume: function (id, body) { return post(projectPath(id, "/resume"), body || {}); },
    cancel: function (id) { return post(projectPath(id, "/cancel"), {}); },
    clarify: function (id, answers) { return post(projectPath(id, "/clarify"), { answers: answers }); },
    exportProject: function (id, format) { return post(projectPath(id, "/export"), { format: format }); },
    vn: function (id) { return get(projectPath(id, "/vn")); },
    buildVn: function (id, body) { return post(projectPath(id, "/vn/build"), body || {}); },
    acceptVn: function (id, body) { return post(projectPath(id, "/vn/accept"), body || {}); },
    regenerateVn: function (id, body) { return post(projectPath(id, "/vn/regenerate"), body || {}); },
    stopVn: function (id, body) { return post(projectPath(id, "/vn/stop"), body || {}); },
    acceptProject: function (id, body) { return post(projectPath(id, "/accept"), body || {}); },
    regenerateProject: function (id, body) { return post(projectPath(id, "/regenerate"), body || {}); },
    stopProject: function (id, body) { return post(projectPath(id, "/stop"), body || {}); },
    exportVn: function (id) { return post(projectPath(id, "/vn/export"), {}); },
    retryAsset: function (id, assetId) {
      return post(projectPath(id, "/vn/assets/" + encodeURIComponent(assetId) + "/retry"), {});
    },
    deleteProject: function (id) { return del(projectPath(id)); },
    skills: function () { return get("/api/skills"); },
    styles: function () { return get("/api/styles"); },
    profiles: function () { return get("/api/profiles"); },
    profile: function (id) { return get("/api/profiles/" + encodeURIComponent(id)); },
    saveProfile: function (id, body) { return put("/api/profiles/" + encodeURIComponent(id), body); },
    settings: function () { return get("/api/settings"); },
    saveSettings: function (values, clear) { return put("/api/settings", { values: values, clear: clear || [] }); },
    previewEnv: function (text) { return post("/api/settings/import-env", { text: text }); },
    applyEnv: function (text) { return post("/api/settings/import-env", { text: text, apply: true }); },
    testSettings: function (services) { return post("/api/settings/test", { services: services }); },
    upload: function (body) { return post("/api/uploads", body); },
    eventsUrl: function (id) { return projectPath(id, "/events") + "?stream=1"; }
  };
})();
