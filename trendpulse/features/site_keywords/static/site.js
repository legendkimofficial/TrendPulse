/* Site keywords feature. Replaces <div data-tp-feature="site"></div> with its card.
   POST {api} {url, llm, k} -> statistical keywords (+ language-model keywords). Needs nothing from the page. */
(() => {
  const API = (document.currentScript && document.currentScript.dataset.api) || "/api/site";
  const mount = document.querySelector('[data-tp-feature="site"]');
  if (!mount) return;
  const ICON = {
    link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
    alert: '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
  };
  const svg = (name, cls = "") => `<svg${cls ? ` class="${cls}"` : ""} viewBox="0 0 24 24" aria-hidden="true">${ICON[name]}</svg>`;
  const escHtml = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const safeHref = (u) => (typeof u === "string" && /^https?:\/\//i.test(u) ? u : null);
  const warnBox = (msg) => `<p class="warn">${svg("alert")}<span>${escHtml(msg)}</span></p>`;
  const KIND = { "feed": "RSS·Atom 피드", "feed (page link)": "페이지가 알려 준 피드", "html": "페이지 제목·링크" };

  const card = document.createElement("section");
  card.className = "card site";
  card.id = "siteCard";
  card.setAttribute("aria-labelledby", "siteTitle");
  card.innerHTML = `
    <div class="card-head">
      <div class="card-title"><h2 id="siteTitle">${svg("link", "h-ic")}사이트 키워드</h2><span class="badge soft" id="siteMode">통계</span></div>
    </div>
    <p class="caption">뉴스 사이트나 RSS 주소를 넣으면 지금 올라와 있는 제목을 받아 화제 키워드를 셉니다. 페이지의 재생 스트림과는 따로 계산합니다.</p>
    <form id="siteForm" class="ask site-form">
      <input id="siteInput" type="text" inputmode="url" placeholder="예: https://feeds.bbci.co.uk/news/world/rss.xml" autocomplete="off" aria-label="사이트 또는 RSS 주소">
      <label class="field site-llm" title="언어 모델이 뽑은 키워드도 함께 보여 줍니다. 제목에 없는 키워드는 앱이 버립니다."><input type="checkbox" id="siteLlm" disabled><span id="siteLlmLabel">언어 모델로도 추출</span></label>
      <button class="btn primary" type="submit" id="siteGo">분석</button>
    </form>
    <div id="siteOut" class="site-out" aria-live="polite"></div>`;
  mount.replaceWith(card);
  const el = (id) => card.querySelector(`#${id}`);
  let llmInfo = { enabled: false, label: null };

  async function post(path, body) {
    const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = await res.json().catch(() => ({ error: res.statusText }));
    if (!res.ok) throw new Error(data.error || res.statusText);
    return data;
  }

  function evidence(ids, byId) {
    const rows = ids.map((i) => byId.get(i)).filter(Boolean).map((it) => {
      const href = safeHref(it.link);
      const date = it.date ? `<span class="t-hint">${escHtml(it.date.slice(0, 16).replace("T", " "))}</span>` : "";
      const title = href ? `<a href="${escHtml(href)}" target="_blank" rel="noopener noreferrer">${escHtml(it.title)}</a>` : escHtml(it.title);
      return `<li><span class="t-hint">#${it.id}</span> ${title} ${date}</li>`;
    });
    return `<ul class="site-ev">${rows.join("")}</ul>`;
  }

  function kwList(rows, byId, withNote) {
    if (!rows.length) return '<p class="empty">두 번 이상 나온 키워드가 없습니다.</p>';
    const max = Math.max(...rows.map((r) => r.count), 1);
    return `<ol class="site-kw">${rows.map((r) => `
      <li><details>
        <summary>
          <span class="rk">${r.rank}</span>
          <b class="kw">${escHtml(r.keyword)}</b>
          ${withNote && r.note ? `<span class="t-hint note">${escHtml(r.note)}</span>` : ""}
          <span class="bar" aria-hidden="true"><i style="width:${Math.round((r.count / max) * 100)}%"></i></span>
          <span class="n">${r.count}건</span>
        </summary>
        ${evidence(r.items, byId)}
      </details></li>`).join("")}</ol>`;
  }

  function render(r) {
    const s = r.source;
    const byId = new Map(r.items.map((it) => [it.id, it]));
    const href = safeHref(s.final_url);
    let host = s.final_url;
    try { host = new URL(s.final_url).host; } catch (e) { /* keep raw */ }
    const decay = s.decayed ? ` · 날짜 있는 제목 ${s.dated_items}건, 최근 제목에 가중치(반감기 ${s.half_life_days}일)` : "";
    const warns = r.warnings.map((w) => warnBox(w)).join("");
    let llmCol = "";
    if (r.llm) {
      const label = (r.llm.provider && r.llm.provider.label) || "언어 모델";
      if (r.llm.error) {
        llmCol = `<div><h3>${escHtml(label)} 키워드</h3>${warnBox(r.llm.error)}</div>`;
      } else {
        const dropped = r.llm.dropped.length ? `<details class="site-drop"><summary>제목에 없어 버린 키워드 ${r.llm.dropped.length}개</summary>
          <p class="t-hint">${r.llm.dropped.map((d) => escHtml(d.keyword)).join(", ")}</p></details>` : "";
        llmCol = `<div><h3>${escHtml(label)} 키워드 <span class="t-hint">AI 생성 · ${escHtml(r.llm.provider.model)} · 제목 ${r.llm.titles_sent}건 전달 · 건수는 앱이 다시 셈</span></h3>
          ${kwList(r.llm.keywords, byId, true)}${dropped}</div>`;
      }
    }
    el("siteOut").innerHTML = `
      <p class="site-src"><span class="badge soft">${escHtml(KIND[s.kind] || s.kind)}</span>
        ${href ? `<a href="${escHtml(href)}" target="_blank" rel="noopener noreferrer">${escHtml(host)}</a>` : escHtml(host)}
        <span class="t-hint">· 제목 ${s.items}건${decay} · 받은 시각 ${escHtml(s.fetched_at.slice(11, 16))} UTC</span></p>
      ${warns}
      <div class="site-grid${r.llm ? " two" : ""}">
        <div><h3>통계 키워드 <span class="t-hint">스트림과 같은 토크나이저 · 제목당 1회</span></h3>${kwList(r.keywords, byId, false)}</div>
        ${llmCol}
      </div>`;
  }

  async function run(ev) {
    ev.preventDefault();
    const url = el("siteInput").value.trim();
    if (!url) { el("siteInput").focus(); return; }
    const useLlm = el("siteLlm").checked && llmInfo.enabled;
    el("siteGo").disabled = true;
    el("siteOut").innerHTML = `<p class="empty"><span class="spinner"></span>${useLlm ? `제목을 받고 ${escHtml(llmInfo.label)}에 키워드를 묻는 중…` : "제목을 받아 키워드를 세는 중…"}</p>`;
    try {
      render(await post(API, { url, llm: useLlm }));
    } catch (e) {
      el("siteOut").innerHTML = warnBox(e.message);
    } finally {
      el("siteGo").disabled = false;
    }
  }

  async function init() {
    el("siteForm").addEventListener("submit", run);
    try {
      const info = await (await fetch(`${API}/info`)).json();
      llmInfo = info.llm || llmInfo;
      if (info.enabled === false) {
        el("siteInput").disabled = el("siteGo").disabled = true;
        el("siteLlm").disabled = true;
        el("siteMode").textContent = "고정 스냅샷";
        el("siteOut").textContent = info.reason;
        return;
      }
    } catch (e) { /* offline: statistics only */ }
    const box = el("siteLlm");
    box.disabled = !llmInfo.enabled;
    el("siteLlmLabel").textContent = llmInfo.enabled ? `${llmInfo.label} 추출도 함께` : "언어 모델 추출 (API 키 없음)";
    const sync = () => { el("siteMode").textContent = box.checked && llmInfo.enabled ? `통계 + ${llmInfo.label}` : "통계"; };
    box.addEventListener("change", sync);
    sync();
  }
  init();
})();
