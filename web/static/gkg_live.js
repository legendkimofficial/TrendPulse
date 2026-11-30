// Trend Pulse live screen: reads /api/live/status and /api/live/cards every 60 s.
// Card text comes from news sites (GKG titles, names, URLs): it is inserted as text only, and
// only http(s) links are made clickable.
(function () {
  "use strict";
  const REFRESH_MS = 60000;
  const KST = new Intl.DateTimeFormat("ko-KR", {
    timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false,
  });
  let filter = "uncovered";

  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined) continue;
      if (k === "class") e.className = v; else if (k === "text") e.textContent = v; else e.setAttribute(k, v);
    }
    for (const k of kids) if (k !== null && k !== undefined) e.append(k instanceof Node ? k : document.createTextNode(String(k)));
    return e;
  }
  const kst = (iso) => (iso ? KST.format(new Date(iso)) + " KST" : "—");
  const pct = (x) => (x === null || x === undefined ? "—" : (100 * x).toFixed(1) + "%");
  const num = (x) => (x === null || x === undefined ? "—" : Number(x).toLocaleString("ko-KR"));
  const safeUrl = (u) => { try { const p = new URL(u); return /^https?:$/.test(p.protocol) ? p.href : null; } catch (e) { return null; } };

  function stat(label, value, sub, cls) {
    return el("div", { class: "stat" }, el("div", { class: "lbl", text: label }),
      el("div", { class: "val " + (cls || ""), text: value }), sub ? el("div", { class: "sub", text: sub }) : null);
  }

  function renderStatus(s) {
    const box = document.getElementById("status");
    const err = document.getElementById("statusErr");
    box.replaceChildren();
    err.textContent = "";
    if (s.status !== "ok") {
      box.append(stat("수집 상태", "대기 중", s.message || ""));
      return;
    }
    box.append(stat("마지막 갱신", kst(s.updated_utc), "다음 갱신 예정 " + kst(s.next_expected_utc)));
    for (const name of ["en", "ko"]) {
      const st = (s.streams || {})[name];
      if (!st) continue;
      const label = name === "en" ? "해외(en)" : "한국(ko)";
      const cov = st.coverage || {};
      box.append(stat(label + " 누적 기사", num(st.articles_total),
        "마지막 슬롯 " + kst(st.last_slot_utc)));
      box.append(stat(label + " 빠진 슬롯", num(st.slots_missing_404) + " / " + num(st.slots_processed) + " (" + pct(st.missing_ratio_404) + ")",
        "서버 404 기준 · 파일은 있으나 기사 0건인 슬롯 " + num(st.empty_slots) + "개 (별도)", st.missing_ratio_404 > 0.05 ? "held" : ""));
    }
    const held = s.held_by_5pct_rule || [];
    box.append(stat("5% 규칙 보류 (해외 엔진)", held.length ? held.map((h) => h.window + " " + pct(h.missing_ratio)).join(", ") : "없음",
      held.length ? "이 구간을 쓰는 판정은 '근거 부족'으로 보류" : "해외 엔진의 모든 구간 빠진 슬롯 5% 이하", held.length ? "held" : ""));
    if (s.cards_error) err.textContent = "카드 계산 오류: " + s.cards_error;
  }

  function recheckText(rc, cls) {
    if (!rc) return cls === "none_within_7d" ? "확인 안 함" : "해당 없음 (한국 보도 인정됨)";
    if (rc.status === "ok") return "Google 뉴스 " + (rc.count_label || rc.count) + "건 · 검색어 “" + rc.term + "”";
    if (rc.status === "check_failed") return "확인 실패" + (rc.term ? " · 검색어 “" + rc.term + "”" : "");
    if (rc.status === "not_checked_limit") return "확인 대기 (한 번에 50건 제한)";
    return rc.status;
  }

  function renderCard(c) {
    const k = c.korean;
    const names = el("div", { class: "names" });
    c.names.forEach((n, i) => {
      if (i) names.append(el("span", { class: "kind", text: "+" }));
      names.append(el("span", { class: "name", text: n.name }), el("span", { class: "kind", text: n.kind_ko }));
    });
    if (c.disaster) names.append(el("span", { class: "badge b-disaster", text: "재난 " + pct(c.disaster_share) }));
    const meta = el("dl", { class: "meta" },
      el("dt", { text: "해외 급부상" }), el("dd", { text: kst(c.surge_utc) + " · 해외 매체 " + num(c.outlets) + "곳 · 기사 " + num(c.articles) + "건" }),
      el("dt", { text: "한국 보도" }), el("dd", {}, el("span", { class: "badge b-" + k["class"], text: k.status_ko }),
        k.name_unmatched ? el("span", { class: "kind", text: " 이름 못 맞춤" }) : null),
      el("dt", { text: "재확인" }), el("dd", { text: recheckText(c.recheck, k["class"]) }));
    const ev = el("ol", { class: "evidence" });
    for (const a of c.evidence || []) {
      const u = safeUrl(a.url);
      ev.append(el("li", {}, u ? el("a", { href: u, target: "_blank", rel: "noopener noreferrer", text: a.title || u }) : el("span", { text: a.title }),
        el("span", { class: "dom", text: " · " + a.domain })));
    }
    return el("article", { class: "card", "data-class": k["class"] }, names, meta,
      el("div", { class: "summary", text: c.summary }), ev);
  }

  function renderCards(d) {
    const box = document.getElementById("cards");
    box.replaceChildren();
    document.getElementById("nUncovered").textContent = d.uncovered !== undefined ? d.uncovered : "";
    document.getElementById("nAll").textContent = d.total !== undefined ? d.total : "";
    if (d.status !== "ok") { box.append(el("div", { class: "empty", text: "cards.json 이 아직 없습니다. 갱신을 기다리는 중입니다." })); return; }
    if (!d.cards.length) {
      box.append(el("div", { class: "empty", text: d.note || (filter === "uncovered" ? "지금 한국 미보도 사건이 없습니다." : "카드가 없습니다.") }));
      return;
    }
    d.cards.forEach((c) => box.append(renderCard(c)));
  }

  async function load() {
    try {
      const [s, c] = await Promise.all([fetch("/api/live/status").then((r) => r.json()),
        fetch("/api/live/cards?filter=" + filter).then((r) => r.json())]);
      renderStatus(s);
      renderCards(c);
      document.getElementById("clock").textContent = "화면 갱신 " + KST.format(new Date());
    } catch (e) {
      document.getElementById("statusErr").textContent = "불러오기 실패: " + e;
    }
  }

  document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => {
    filter = b.dataset.filter;
    document.querySelectorAll(".tab").forEach((x) => x.setAttribute("aria-selected", String(x === b)));
    load();
  }));
  document.getElementById("btnReload").addEventListener("click", load);
  document.getElementById("btnTheme").addEventListener("click", () => {
    const order = ["system", "light", "dark"];
    const cur = document.documentElement.dataset.theme || "system";
    const next = order[(order.indexOf(cur) + 1) % order.length];
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("tp-theme", next); } catch (e) {}
  });
  load();
  setInterval(load, REFRESH_MS);
})();
