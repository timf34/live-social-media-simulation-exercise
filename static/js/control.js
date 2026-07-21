/* Signal control room: generation, draft workflow, publishing, trending. */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }

  function setStatus(el, msg, cls) {
    el.textContent = msg;
    el.className = "status-msg" + (cls ? " " + cls : "");
    if (msg && cls === "ok") setTimeout(() => { if (el.textContent === msg) el.textContent = ""; }, 4000);
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...opts,
      body: opts.body ? JSON.stringify(opts.body) : undefined,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
    return data;
  }

  // ---------- drafts ----------

  const draftsEl = $("drafts");

  function draftHtml(d) {
    const sched = d.scheduled_at
      ? `<span class="d-sched">⏱ ${new Date(d.scheduled_at).toLocaleTimeString()}</span>` : "";
    const type = d.post_type !== "original"
      ? ` · ${d.post_type}${d.reply_to ? " → @" + esc(d.reply_to.account_username) : ""}` : "";
    return `<div class="draft ${d.status}" data-id="${d.id}">
      <div class="draft-head">
        <span class="d-user">@${esc(d.account_username)}</span>
        <span class="d-type">${d.status}${type}</span>
        ${sched}
      </div>
      <textarea data-orig="${esc(d.text)}">${esc(d.text)}</textarea>
      <div class="draft-actions">
        <button class="btn save-btn" hidden>Save</button>
        <button class="btn regen-btn">↻ Regenerate</button>
        <button class="btn btn-danger del-btn">Delete</button>
      </div>
    </div>`;
  }

  async function refreshDrafts() {
    const data = await api("/api/drafts");
    const editing = document.activeElement && document.activeElement.tagName === "TEXTAREA"
      ? document.activeElement.closest(".draft") : null;
    if (editing) return; // don't clobber an in-progress edit
    draftsEl.innerHTML = data.drafts.map(draftHtml).join("") ||
      '<p class="hint">No drafts. Generate posts from an event, then review them here before publishing.</p>';
    $("draft-count").textContent = data.drafts.length ? `(${data.drafts.length})` : "";
  }

  draftsEl.addEventListener("input", (e) => {
    if (e.target.tagName !== "TEXTAREA") return;
    const draft = e.target.closest(".draft");
    draft.querySelector(".save-btn").hidden = e.target.value === e.target.dataset.orig;
  });

  draftsEl.addEventListener("click", async (e) => {
    const draft = e.target.closest(".draft");
    if (!draft) return;
    const id = draft.dataset.id;
    try {
      if (e.target.classList.contains("save-btn")) {
        const text = draft.querySelector("textarea").value;
        await api(`/api/drafts/${id}`, { method: "PATCH", body: { text } });
        draft.querySelector("textarea").dataset.orig = text;
        e.target.hidden = true;
      } else if (e.target.classList.contains("del-btn")) {
        await api(`/api/drafts/${id}`, { method: "DELETE" });
        draft.remove();
      } else if (e.target.classList.contains("regen-btn")) {
        e.target.disabled = true;
        const data = await api(`/api/drafts/${id}/regenerate`, { method: "POST" });
        const ta = draft.querySelector("textarea");
        ta.value = data.draft.text;
        ta.dataset.orig = data.draft.text;
        e.target.disabled = false;
      }
    } catch (err) {
      setStatus($("publish-status"), err.message, "err");
    }
  });

  $("clear-drafts-btn").addEventListener("click", async () => {
    try {
      await api("/api/drafts/clear", { method: "POST" });
      refreshDrafts();
      setStatus($("publish-status"), "Drafts cleared.", "ok");
    } catch (err) {
      setStatus($("publish-status"), err.message, "err");
    }
  });

  // ---------- event form / generation ----------

  $("event-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.target;
    const btn = $("generate-btn");
    const body = Object.fromEntries(new FormData(form).entries());
    btn.disabled = true;
    setStatus($("generate-status"), "Generating…");
    try {
      const data = await api("/api/generate", { method: "POST", body });
      setStatus($("generate-status"), `Generated ${data.drafts.length} drafts.`, "ok");
      refreshDrafts();
    } catch (err) {
      setStatus($("generate-status"), err.message, "err");
    } finally {
      btn.disabled = false;
    }
  });

  // ---------- publish / pause ----------

  $("publish-btn").addEventListener("click", async () => {
    const window_seconds = parseInt($("publish-window").value, 10);
    try {
      const data = await api("/api/publish", { method: "POST", body: { window_seconds } });
      setStatus($("publish-status"),
        data.published ? `Published ${data.count} posts.` : `Scheduled ${data.count} posts.`, "ok");
      refreshDrafts();
      refreshPublished();
    } catch (err) {
      setStatus($("publish-status"), err.message, "err");
    }
  });

  $("pause-btn").addEventListener("click", () => api("/api/pause", { method: "POST" }).then(refreshState));
  $("resume-btn").addEventListener("click", () => api("/api/resume", { method: "POST" }).then(refreshState));

  // ---------- manual post ----------

  $("manual-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.target).entries());
    try {
      await api("/api/manual_post", { method: "POST", body });
      e.target.querySelector("textarea").value = "";
      setStatus($("manual-status"), "Posted.", "ok");
      refreshPublished();
    } catch (err) {
      setStatus($("manual-status"), err.message, "err");
    }
  });

  // ---------- trending editor ----------

  const trendEditor = $("trending-editor");

  function trendRow(t = { topic: "", posts: "" }) {
    return `<div class="trend-row">
      <input class="t-topic-input" placeholder="#Topic" value="${esc(t.topic)}">
      <input class="t-posts-input" placeholder="12.4K" value="${esc(t.posts)}">
      <button class="btn btn-danger t-del">✕</button>
    </div>`;
  }

  function renderTrendEditor(topics) {
    trendEditor.innerHTML = (topics || []).map(trendRow).join("");
  }

  trendEditor.addEventListener("click", (e) => {
    if (e.target.classList.contains("t-del")) e.target.closest(".trend-row").remove();
  });
  $("add-trend-btn").addEventListener("click", () => {
    trendEditor.insertAdjacentHTML("beforeend", trendRow());
  });
  $("save-trends-btn").addEventListener("click", async () => {
    const topics = [...trendEditor.querySelectorAll(".trend-row")].map((row) => ({
      topic: row.querySelector(".t-topic-input").value.trim(),
      posts: row.querySelector(".t-posts-input").value.trim(),
    })).filter((t) => t.topic);
    try {
      await api("/api/trending", { method: "POST", body: { topics } });
      setStatus($("trend-status"), "Saved.", "ok");
    } catch (err) {
      setStatus($("trend-status"), err.message, "err");
    }
  });

  // ---------- published list & state ----------

  async function refreshPublished() {
    const data = await api("/api/published");
    $("published").innerHTML = data.posts.map((p) => `<div class="pub-item">
        <span class="p-user">@${esc(p.account_username)}</span>
        <span class="p-time">${p.published_at ? new Date(p.published_at).toLocaleTimeString() : ""}</span>
        <div class="p-text">${esc(p.text)}</div>
      </div>`).join("") || '<p class="hint">Nothing published yet.</p>';
  }

  let trendEditorLoaded = false;

  async function refreshState() {
    const s = await api("/api/state");
    $("pause-badge").hidden = !s.is_paused;
    const parts = [];
    if (s.scheduled_count) parts.push(`${s.scheduled_count} queued`);
    if (s.next_scheduled_at) parts.push(`next ${new Date(s.next_scheduled_at).toLocaleTimeString()}`);
    parts.push(`${s.sse_clients} feed client${s.sse_clients === 1 ? "" : "s"}`);
    $("queue-badge").textContent = parts.join(" · ");
    $("scenario-summary").textContent = s.scenario_summary || "(no summary yet)";
    if (!trendEditorLoaded) {
      renderTrendEditor(s.trending_topics);
      trendEditorLoaded = true;
    }
  }

  // ---------- boot ----------
  refreshState();
  refreshDrafts();
  refreshPublished();
  setInterval(refreshState, 2000);
  setInterval(refreshDrafts, 3000);
  setInterval(refreshPublished, 5000);
})();
