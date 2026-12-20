/* Keyword alerts feature. Replaces <div data-tp-feature="alerts"></div> with its card.
   sentence -> {api}/parse -> the user confirms -> {api}/rules; polls {api}?since=<last id>.
   Needs nothing from the page. Uses the page's global toast(html, onClick) / select(keyword)
   when they exist, and fires a "tp:alert" event on document for every new alert. */
(() => {
  const API = (document.currentScript && document.currentScript.dataset.api) || "/api/alerts";
  const mount = document.querySelector('[data-tp-feature="alerts"]');
  if (!mount) return;

  const ICON = {
    bell: '<path d="M10.268 21a2 2 0 0 0 3.464 0"/><path d="M3.262 15.326A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.673C19.41 13.956 18 12.499 18 8A6 6 0 0 0 6 8c0 4.499-1.411 5.956-2.738 7.326"/>',
    alert: '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
    close: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  };
  const svg = (name, cls = "") => `<svg${cls ? ` class="${cls}"` : ""} viewBox="0 0 24 24" aria-hidden="true">${ICON[name]}</svg>`;
  const escHtml = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const safeHref = (u) => (typeof u === "string" && /^https?:\/\//i.test(u) ? u : null);
  const hook = (name) => (typeof window[name] === "function" ? window[name] : null);
  const warnBox = (msg) => `<p class="warn">${svg("alert")}<span>${escHtml(msg)}</span></p>`;
  const EXAMPLES = [
    "scalia가 Top 10에 처음 들어오면 알려줘",
    "'supreme court'가 최근 3일 동안 5건 이상 나오면",
    "어떤 키워드든 3배 이상 급상승하면 하루 3개까지",
    "트럼프가 72시간 안에 급상승하면",
  ];
  const LLM_PARSERS = new Set(["glm", "claude", "solar", "llm"]);
  const PARSER = { glm: "GLM 해석", claude: "Claude 해석", solar: "Solar 해석", llm: "언어 모델 해석", offline: "간단한 규칙 해석기", manual: "직접 입력" };

  const card = document.createElement("section");
  card.className = "card alerts";
  card.id = "alertCard";
  card.setAttribute("aria-labelledby", "alertTitle");
  card.innerHTML = `
    <div class="card-head">
      <div class="card-title"><h2 id="alertTitle">${svg("bell", "h-ic")}키워드 알림</h2><span class="badge soft" id="alertCount">규칙 0개</span></div>
      <span class="t-hint" id="alertParser"></span>
    </div>
    <p class="caption" id="alertContext">조건을 문장으로 쓰면 해석해서 보여 줍니다. <b>알림 켜기</b>를 눌러야 감시를 시작하며, 시간은 재생 중인 스트림의 날짜 기준입니다(시간 단위는 일로 올림).</p>
    <form id="alertForm" class="ask">
      <input id="alertInput" placeholder="예: scalia가 Top 10에 처음 들어오면 알려줘" autocomplete="off" aria-label="알림 조건">
      <button class="btn primary" type="submit" id="alertParse">해석</button>
    </form>
    <div class="suggest" id="alertExamples"></div>
    <div id="alertDraft" class="alert-draft" hidden></div>
    <div class="alert-grid">
      <div><h3>켜 둔 규칙</h3><ul id="alertRules" class="alert-rules"><li class="empty">아직 없습니다.</li></ul></div>
      <div><h3>받은 알림 <span class="t-hint" id="alertTotal"></span></h3><ol id="alertFeed" class="alert-feed"><li class="empty">재생하면 조건이 맞을 때 여기에 쌓입니다.</li></ol></div>
    </div>`;
  mount.replaceWith(card);
  const el = (id) => card.querySelector(`#${id}`);

  let draft = null;
  let previewEnabled = true;
  let lastId = 0;
  let rulesKey = "";
  let feed = [];

  async function call(path, method = "GET", body) {
    const opts = body === undefined ? { method } : { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
    const res = await fetch(path, opts);
    const data = await res.json().catch(() => ({ error: res.statusText }));
    if (!res.ok) throw new Error(data.error || res.statusText);
    return data;
  }

  function showDraft(html) {
    const box = el("alertDraft");
    box.innerHTML = html;
    box.hidden = !html;
  }

  async function interpret(ev) {
    if (ev) ev.preventDefault();
    const text = el("alertInput").value.trim();
    if (!text) { el("alertInput").focus(); return; }
    el("alertParse").disabled = true;
    showDraft('<p class="empty"><span class="spinner"></span>문장을 규칙으로 바꾸는 중…</p>');
    try {
      draft = await call(`${API}/parse`, "POST", { text });
      const warns = draft.warnings.length ? `<ul class="w">${draft.warnings.map((w) => `<li>${escHtml(w)}</li>`).join("")}</ul>` : "";
      showDraft(`
        <div class="desc">${escHtml(draft.description)}</div>
        <div class="meta">${escHtml(PARSER[draft.parser] || draft.parser)}${LLM_PARSERS.has(draft.parser) ? " (AI 생성 · 오류 가능)" : ""} · 이렇게 이해했어요. 맞으면 켜세요.</div>
        ${warns}
        ${previewEnabled ? '<div class="preview" id="alertPreview"><span class="spinner"></span>지난 30일에 켜 두었다면 몇 번 울렸을지 계산하는 중…</div>' : ''}
        <details><summary>규칙 원본(JSON)</summary><pre>${escHtml(JSON.stringify(draft.rule, null, 2))}</pre></details>
        <div class="row"><button type="button" class="btn primary small" id="alertArm">알림 켜기</button>
          <button type="button" class="btn ghost small" id="alertCancel">취소</button></div>`);
      el("alertArm").addEventListener("click", arm);
      el("alertCancel").addEventListener("click", () => { draft = null; showDraft(""); });
      if (previewEnabled) preview(draft);
    } catch (e) {
      draft = null;
      showDraft(warnBox(e.message));
    } finally {
      el("alertParse").disabled = false;
    }
  }

  async function preview(d) {
    const box = el("alertPreview");
    try {
      const r = await call(`${API}/backtest`, "POST", { rule: d.rule, days: 30 });
      if (draft !== d || !el("alertPreview")) return;          // the user moved on
      const noisy = r.per_day >= 3 ? ' <b class="noisy">알림이 많습니다. 조건을 좁히거나 하루 상한을 두세요.</b>' : "";
      const none = r.count === 0 ? " 이 기간엔 조건이 한 번도 맞지 않았어요. 그래도 켤 수 있습니다." : "";
      const list = r.alerts.map((a) => `<li><span class="when">${escHtml(a.date)}</span> <b>${escHtml(a.keyword)}</b> · ${escHtml(a.detail)}</li>`).join("");
      box.innerHTML = `<div><b>미리보기</b> · ${escHtml(r.from)}–${escHtml(r.to)}에 켜 두었다면 <b>${r.count}번</b> 울렸어요`
        + ` (하루 ${r.per_day}번, 키워드 ${r.keywords}개).${noisy}${none}</div>`
        + (list ? `<ol class="preview-list">${list}</ol>` : "")
        + `<div class="meta">재생 스트림의 복사본으로 계산했습니다 (${r.seconds}초). 실제 알림은 켠 뒤부터입니다.</div>`;
    } catch (e) {
      if (box) box.innerHTML = `<span class="meta">미리보기를 만들지 못했어요: ${escHtml(e.message)}</span>`;
    }
  }

  async function pause(id, paused) {
    try { render(await call(`${API}/rules/${id}/pause`, "POST", { paused })); } catch (e) { /* gone */ }
  }

  async function arm() {
    if (!draft) return;
    try {
      const r = await call(`${API}/rules`, "POST", { rule: draft.rule, since: lastId });
      draft = null;
      el("alertInput").value = "";
      const warns = r.warnings || [];
      showDraft(warns.length ? `<p class="meta">${warns.map(escHtml).join("<br>")}</p>` : "");
      render(r);
      hook("toast")?.("알림 규칙을 켰습니다. 재생하면 조건을 확인합니다.");
    } catch (e) {
      showDraft(warnBox(e.message));
    }
  }

  async function remove(id) {
    try { render(await call(`${API}/rules/${id}`, "DELETE")); } catch (e) { /* already gone */ }
  }

  function pill(status) {
    const cls = status === "감시 중" ? "" : status === "대기" || status === "일시 중지" ? "wait" : "off";
    return `<span class="pill ${cls}">${escHtml(status)}</span>`;
  }

  function renderRules(rules) {
    const key = JSON.stringify(rules.map((r) => [r.id, r.status]));
    if (key === rulesKey) return;
    rulesKey = key;
    el("alertCount").textContent = `규칙 ${rules.length}개`;
    el("alertCount").classList.toggle("good", rules.some((r) => r.status === "감시 중"));
    el("alertRules").innerHTML = rules.length ? rules.map((r) => `
      <li><span>${pill(r.status)}${escHtml(r.description)}</span>
        <span class="rule-btns"><button type="button" class="btn ghost small" data-pause="${r.id}" data-paused="${r.paused ? 1 : 0}">${r.paused ? "다시 켜기" : "잠시 멈춤"}</button>
        <button type="button" class="icon-btn x" data-rid="${r.id}" aria-label="규칙 끄기" title="규칙 끄기">${svg("close")}</button></span>
        <span class="sub">감시 시작 ${escHtml(r.armed_date)} · ${escHtml(PARSER[r.parser] || r.parser)}${r.text ? ` · “${escHtml(r.text)}”` : ""}</span></li>`).join("")
      : '<li class="empty">아직 없습니다.</li>';
    el("alertRules").querySelectorAll("[data-rid]").forEach((b) => b.addEventListener("click", () => remove(b.dataset.rid)));
    el("alertRules").querySelectorAll("[data-pause]").forEach((b) => b.addEventListener("click",
      () => pause(b.dataset.pause, b.dataset.paused !== "1")));
  }

  function renderFeed(fresh) {
    feed = fresh.concat(feed).slice(0, 200);
    el("alertTotal").textContent = feed.length ? `${feed.length}건` : "";
    if (!feed.length) return;
    const freshIds = new Set(fresh.map((a) => a.id));
    el("alertFeed").innerHTML = feed.map((a) => {
      const n = a.news && a.news[0];
      const href = n && safeHref(n.link);
      const news = n ? (href ? `<a class="alert-news" href="${escHtml(href)}" target="_blank" rel="noopener noreferrer">#${n.id} ${escHtml(n.headline)}</a>`
        : `<span class="alert-news">#${n.id} ${escHtml(n.headline)}</span>`) : "";
      return `<li class="${freshIds.has(a.id) ? "fresh" : ""}"><span class="when">${escHtml(a.date)}</span>
        <button type="button" class="kw" data-kw="${escHtml(a.keyword)}">${escHtml(a.keyword)}</button> · ${escHtml(a.detail)}
        ${news}<span class="rule">${escHtml(a.rule)}</span></li>`;
    }).join("");
    el("alertFeed").querySelectorAll("[data-kw]").forEach((b) => b.addEventListener("click", () => hook("select")?.(b.dataset.kw)));
  }

  function render(r) {
    renderRules(r.rules);
    const fresh = r.alerts.filter((a) => a.id > lastId).reverse();
    if (fresh.length) {
      renderFeed(fresh);
      fresh.forEach((a) => document.dispatchEvent(new CustomEvent("tp:alert", { detail: a })));
      const toast = hook("toast");
      if (toast) {
        fresh.slice(0, 3).forEach((a) => toast(`<b>알림</b> ${escHtml(a.date)} · <b>${escHtml(a.keyword)}</b> ${escHtml(a.detail)}`,
          () => hook("select")?.(a.keyword)));
      }
    }
    lastId = Math.max(lastId, r.last_id || 0);
  }

  async function poll() {
    try { render(await call(`${API}?since=${lastId}`)); } catch (e) { /* server restarting */ }
    setTimeout(poll, document.hidden ? 4000 : 1200);
  }

  el("alertForm").addEventListener("submit", interpret);
  function examples(rows) {
    if (rows.length) el("alertInput").placeholder = "예: " + rows[0];   // the page's own example, not HuffPost's
    el("alertExamples").innerHTML = rows.map((t) => `<button type="button">${escHtml(t)}</button>`).join("");
    el("alertExamples").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => {
      el("alertInput").value = b.textContent;
      interpret();
    }));
  }
  examples(EXAMPLES);
  call(`${API}/info`).then((info) => {
    previewEnabled = info.preview !== false;
    if (!previewEnabled) el("alertFeed").firstElementChild.textContent = info.monitoring === false
      ? "고정 스냅샷에서는 새 알림이 발생하지 않습니다."
      : "새 스냅샷이 도착하면 조건이 맞을 때 여기에 쌓입니다.";
    if (info.description) el("alertContext").textContent = info.description;
    if (info.examples) examples(info.examples);
    const on = info.llm && info.llm.enabled;
    el("alertParser").textContent = on ? `해석: ${info.llm.label}` : "해석: 간단한 규칙 해석기 (API 키 없음)";
  }).catch(() => {});
  poll();
})();
