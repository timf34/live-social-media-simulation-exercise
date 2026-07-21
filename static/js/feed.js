/* Signal feed: initial load, SSE live inserts, presentation mode. */
(function () {
  "use strict";

  const feedEl = document.getElementById("feed");
  const loadingEl = document.getElementById("feed-loading");
  const pillEl = document.getElementById("new-posts-pill");
  const trendsEl = document.getElementById("trends");
  const connEl = document.getElementById("conn-status");
  const bannerEl = document.getElementById("autoscroll-banner");

  let lastPostId = 0;
  const seenIds = new Set();
  const pending = []; // posts waiting behind the "N new posts" pill

  // ---------- rendering ----------

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }

  function linkify(text) {
    return esc(text)
      .replace(/(^|\s)(#[\w\d_]+)/g, '$1<span class="hashtag">$2</span>')
      .replace(/(^|\s)(@[\w\d_]+)/g, '$1<span class="mention">$2</span>');
  }

  function avatarSvg(account, size) {
    const color = (account && account.avatar_color) || "#1d9bf0";
    const name = (account && account.display_name) || "?";
    const initials = name.split(/\s+/).slice(0, 2).map((w) => w[0] || "").join("").toUpperCase();
    return `<svg width="${size}" height="${size}" viewBox="0 0 48 48">` +
      `<rect width="48" height="48" fill="${esc(color)}"/>` +
      `<text x="24" y="31" font-size="19" font-weight="700" font-family="sans-serif" fill="#fff" text-anchor="middle">${esc(initials)}</text></svg>`;
  }

  function fmtCount(n) {
    if (n == null) return "";
    if (n >= 1e6) return (n / 1e6).toFixed(1).replace(/\.0$/, "") + "M";
    if (n >= 1e3) return (n / 1e3).toFixed(1).replace(/\.0$/, "") + "K";
    return String(n);
  }

  function relTime(iso) {
    if (!iso) return "";
    const then = new Date(iso);
    const secs = Math.max(0, (Date.now() - then.getTime()) / 1000);
    if (secs < 60) return Math.floor(secs) + "s";
    if (secs < 3600) return Math.floor(secs / 60) + "m";
    if (secs < 86400) return Math.floor(secs / 3600) + "h";
    return then.toLocaleDateString(undefined, { month: "short", day: "numeric" });
  }

  const ICONS = {
    reply: '<svg viewBox="0 0 24 24"><path d="M1.751 10c0-4.42 3.584-8 8.005-8h4.366c4.49 0 8.129 3.64 8.129 8.13 0 2.96-1.607 5.68-4.196 7.11l-8.054 4.46v-3.69h-.067c-4.49.1-8.183-3.51-8.183-8.01z"/></svg>',
    repost: '<svg viewBox="0 0 24 24"><path d="M4.5 3.88l4.432 4.14-1.364 1.46L5.5 7.55V16c0 1.1.896 2 2 2H13v2H7.5c-2.209 0-4-1.79-4-4V7.55L1.432 9.48.068 8.02 4.5 3.88zM16.5 6H11V4h5.5c2.209 0 4 1.79 4 4v8.45l2.068-1.93 1.364 1.46-4.432 4.14-4.432-4.14 1.364-1.46 2.068 1.93V8c0-1.1-.896-2-2-2z"/></svg>',
    like: '<svg viewBox="0 0 24 24"><path d="M16.697 5.5c-1.222-.06-2.679.51-3.89 2.16l-.805 1.09-.806-1.09C9.984 6.01 8.526 5.44 7.304 5.5c-1.243.07-2.349.78-2.91 1.91-.552 1.12-.633 2.78.479 4.82 1.074 1.97 3.257 4.27 7.129 6.61 3.87-2.34 6.052-4.64 7.126-6.61 1.111-2.04 1.03-3.7.477-4.82-.561-1.13-1.666-1.84-2.908-1.91z"/></svg>',
    views: '<svg viewBox="0 0 24 24"><path d="M8.75 21V3h2v18h-2zM18 21V8.5h2V21h-2zM4 21l.004-10h2L6 21H4zm9.248 0v-7h2v7h-2z"/></svg>',
  };

  function quotedHtml(q) {
    if (!q) return "";
    const acct = q.account || {};
    return `<div class="quoted">
      <div class="q-head"><span class="avatar">${avatarSvg(acct, 18)}</span>
        <span class="q-name">${esc(acct.display_name || q.account_username)}</span>${acct.verified ? '<span class="verified-badge">✔</span>' : ""}
        <span class="q-handle">@${esc(q.account_username)}</span>
        <span class="q-time">· ${relTime(q.published_at)}</span></div>
      <div class="q-text">${linkify(q.text)}</div></div>`;
  }

  function postHtml(p) {
    const acct = p.account || {};
    const replying = p.reply_to
      ? `<div class="replying-to">Replying to <b>@${esc(p.reply_to.account_username)}</b></div>` : "";
    return `<article class="post" data-id="${p.id}">
      <div class="avatar">${avatarSvg(acct, 42)}</div>
      <div class="post-body">
        <div class="post-head">
          <span class="post-name">${esc(acct.display_name || p.account_username)}</span>${acct.verified ? '<span class="verified-badge">✔</span>' : ""}
          <span class="post-handle">@${esc(p.account_username)}</span>
          <span class="post-dot">·</span>
          <span class="post-time" data-time="${esc(p.published_at || "")}">${relTime(p.published_at)}</span>
        </div>
        ${replying}
        <div class="post-text">${linkify(p.text)}</div>
        ${quotedHtml(p.quoted_post)}
        <div class="post-actions">
          <span class="action a-reply">${ICONS.reply}<span>${fmtCount(p.reply_count)}</span></span>
          <span class="action a-repost">${ICONS.repost}<span>${fmtCount(p.repost_count)}</span></span>
          <span class="action a-like">${ICONS.like}<span>${fmtCount(p.like_count)}</span></span>
          <span class="action a-views">${ICONS.views}<span>${fmtCount(p.view_count)}</span></span>
        </div>
      </div>
    </article>`;
  }

  function addPosts(posts, { prepend = false, animate = false } = {}) {
    const fresh = posts.filter((p) => !seenIds.has(p.id));
    if (!fresh.length) return;
    fresh.forEach((p) => {
      seenIds.add(p.id);
      if (p.id > lastPostId) lastPostId = p.id;
    });
    const html = fresh.map(postHtml).join("");
    if (prepend) {
      feedEl.insertAdjacentHTML("afterbegin", html);
      if (animate) {
        fresh.forEach((p) => {
          const el = feedEl.querySelector(`.post[data-id="${p.id}"]`);
          if (el) el.classList.add("post-new");
        });
      }
    } else {
      feedEl.insertAdjacentHTML("beforeend", html);
    }
  }

  // ---------- trending ----------

  function renderTrends(topics) {
    if (!trendsEl) return;
    trendsEl.innerHTML = (topics || []).map((t, i) => `<div class="trend">
        <div class="t-meta">${i + 1} · Trending</div>
        <div class="t-topic">${esc(t.topic)}</div>
        <div class="t-posts">${esc(t.posts || "")} posts</div>
      </div>`).join("");
  }

  // ---------- new-post arrival ----------

  function nearTop() {
    return window.scrollY < 200;
  }

  function flushPending() {
    if (!pending.length) return;
    pending.sort((a, b) => a.id - b.id); // oldest first; prepend keeps newest on top
    while (pending.length) addPosts([pending.shift()], { prepend: true, animate: true });
    pillEl.hidden = true;
  }

  function onNewPost(p) {
    if (seenIds.has(p.id)) return;
    if (nearTop() || presentation.autoScrolling) {
      addPosts([p], { prepend: true, animate: true });
      if (presentation.autoScrolling) presentation.noticeNewPost();
    } else {
      pending.push(p);
      pillEl.textContent = `↑ ${pending.length} new post${pending.length > 1 ? "s" : ""}`;
      pillEl.hidden = false;
    }
  }

  pillEl.addEventListener("click", () => {
    flushPending();
    window.scrollTo({ top: 0, behavior: "smooth" });
  });
  window.addEventListener("scroll", () => {
    if (nearTop() && pending.length) flushPending();
  });

  // ---------- SSE ----------

  let es = null;
  function connect() {
    es = new EventSource("/events");
    es.onopen = () => {
      connEl.textContent = "● live";
      connEl.className = "conn-status conn-live";
      backfill();
    };
    es.onerror = () => {
      connEl.textContent = "● reconnecting…";
      connEl.className = "conn-status conn-down";
      // EventSource retries automatically.
    };
    es.addEventListener("post", (e) => onNewPost(JSON.parse(e.data)));
    es.addEventListener("state", (e) => {
      const s = JSON.parse(e.data);
      if (s.trending_topics) renderTrends(s.trending_topics);
    });
  }

  async function backfill() {
    try {
      const url = lastPostId ? `/api/posts?since=${lastPostId}` : "/api/posts?limit=100";
      const res = await fetch(url);
      const data = await res.json();
      const posts = data.posts || [];
      if (!lastPostId) {
        addPosts(posts); // newest-first from API, append in order
      } else {
        posts.sort((a, b) => a.id - b.id).forEach(onNewPost);
      }
      loadingEl.hidden = true;
    } catch (err) {
      loadingEl.textContent = "Could not load feed — retrying…";
      setTimeout(backfill, 3000);
    }
  }

  async function loadState() {
    try {
      const res = await fetch("/api/state");
      const s = await res.json();
      renderTrends(s.trending_topics);
    } catch (err) { /* trends stay empty; SSE will fill them later */ }
  }

  // ---------- timestamps ----------

  setInterval(() => {
    document.querySelectorAll(".post-time[data-time]").forEach((el) => {
      if (el.dataset.time) el.textContent = relTime(el.dataset.time);
    });
  }, 30000);

  // ---------- presentation mode ----------

  const presentation = {
    on: false,
    autoScrolling: false,
    scrollTimer: null,
    cursorTimer: null,
    toggle() {
      this.on = !this.on;
      document.body.classList.toggle("presentation", this.on);
      if (this.on) {
        if (document.documentElement.requestFullscreen) {
          document.documentElement.requestFullscreen().catch(() => {});
        }
        this.startScroll();
        this.watchCursor();
      } else {
        if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
        this.stopScroll();
        document.body.classList.remove("hide-cursor");
        clearTimeout(this.cursorTimer);
      }
    },
    startScroll() {
      this.autoScrolling = true;
      clearInterval(this.scrollTimer);
      this.scrollTimer = setInterval(() => {
        if (!this.autoScrolling) return;
        const bottom = window.innerHeight + window.scrollY >= document.body.scrollHeight - 4;
        if (bottom) {
          window.scrollTo({ top: 0, behavior: "smooth" });
        } else {
          window.scrollBy(0, 1);
        }
      }, 40);
    },
    stopScroll() {
      this.autoScrolling = false;
      clearInterval(this.scrollTimer);
    },
    noticeNewPost() {
      // A new post arrived mid-scroll: show banner, jump to top shortly after.
      bannerEl.hidden = false;
      clearTimeout(this._bannerTimer);
      this._bannerTimer = setTimeout(() => {
        bannerEl.hidden = true;
        if (this.autoScrolling) window.scrollTo({ top: 0, behavior: "smooth" });
      }, 1500);
    },
    watchCursor() {
      const arm = () => {
        document.body.classList.remove("hide-cursor");
        clearTimeout(this.cursorTimer);
        this.cursorTimer = setTimeout(() => {
          if (this.on) document.body.classList.add("hide-cursor");
        }, 3000);
      };
      document.addEventListener("mousemove", arm);
      arm();
    },
  };

  document.addEventListener("keydown", (e) => {
    if (e.target.matches("input, textarea, select")) return;
    if (e.key === "f" || e.key === "F") presentation.toggle();
    if (e.code === "Space" && presentation.on) {
      e.preventDefault();
      if (presentation.autoScrolling) presentation.stopScroll();
      else presentation.startScroll();
    }
  });

  // ---------- boot ----------
  loadState();
  connect();
})();
