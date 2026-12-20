// Trend Pulse live screen: reads /api/live/status and /api/live/cards (or /api/live/tab for the
// 신규 이슈 / 반짝·꾸준 tabs) every 60 s; a row opens /api/live/key (hourly counts, rate history,
// evidence); the question box posts to /api/live/ask. All tab data comes from snapshot.json.
// On the GitHub Pages copy (body[data-static], scripts/build_static_site.py) the same GET answers are
// read from data/*.json files written from the frozen snapshot; there is no question box.
// Card text comes from news sites (GKG titles, names, URLs): it is inserted as text only, and
// only http(s) links are made clickable.
(function () {
  "use strict";
  const REFRESH_MS = 60000;
  const STATIC = document.body.dataset.static === "1";
  // FNV-1a 32-bit over UTF-8, hex: the file name of a key's detail in the static copy (same as build_static_site.fnv1a)
  function fnv1a(s) {
    let h = 0x811c9dc5;
    for (const b of new TextEncoder().encode(s)) { h ^= b; h = Math.imul(h, 0x01000193) >>> 0; }
    return h.toString(16).padStart(8, "0");
  }
  function staticPath(path) {
    const u = new URL(path, "http://x"), q = u.searchParams, name = u.pathname.split("/").pop();
    if (name === "status") return "data/status.json";
    if (name === "cards") return "data/cards_" + q.get("filter") + "_" + q.get("major") + ".json";
    if (name === "tab") return "data/tab_" + q.get("tab") + "_" + q.get("kind") + ".json";
    if (name === "key") return "data/key/" + fnv1a(q.get("key")) + ".json";
    return null;
  }
  async function getJSON(path) {
    if (!STATIC) return fetch(path).then((r) => r.json());
    const r = await fetch(staticPath(path));
    if (!r.ok) return { status: "missing", message: "이 웹 사본에는 목록에 나온 키와 그 키와 함께 나온 키만 들어 있습니다. 다른 키는 README대로 로컬에서 실행해 확인하세요." };
    return r.json();
  }
  const KST = new Intl.DateTimeFormat("ko-KR", {
    timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false,
  });
  let filter = "uncovered";
  let tab = null;          // null = card tabs; "new" | "trend" = table tabs
  let kind = "all";
  let selected = null;
  const KIND_KO = { P: "인물", O: "기관", L: "장소" };
  const GROUP_KO = { rising: "최근 급증 · ratio 큰 순", cooling: "식는 중 · ratio 작은 순", steady: "꾸준 · 168h 점수순" };
  const fx = (x, d) => (x === null || x === undefined ? "—" : Number(x).toFixed(d));
  const kstT = (t) => (t === null || t === undefined ? "—" : KST.format(new Date(t * 1000)) + " KST");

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

  // status board: .kpi tiles of style.css (v0.4)
  function stat(label, value, sub, cls) {
    return el("div", { class: "kpi" }, el("div", { class: "label", text: label }),
      el("div", { class: "value live-small " + (cls || ""), text: value }), sub ? el("div", { class: "note", text: sub }) : null);
  }

  function setLive(ok, label) {
    const dot = document.getElementById("liveDot");
    dot.dataset.state = ok ? "playing" : "paused";
    document.getElementById("liveLabel").textContent = label;
  }

  function renderStatus(s) {
    const box = document.getElementById("status");
    const err = document.getElementById("statusErr");
    box.replaceChildren();
    err.textContent = "";
    if (s.status !== "ok") {
      setLive(false, "대기 중");
      box.append(stat("수집 상태", "대기 중", s.message || ""));
      return;
    }
    if (s.frozen) {
      setLive(false, "고정 스냅샷");
      box.append(stat("스냅샷 생성", kst(s.updated_utc), "고정 스냅샷 · 실시간 아님 (갱신 없음)"));
    } else {
      setLive(true, s.demo ? "DEMO" : "실시간");
      box.append(stat("마지막 갱신", kst(s.updated_utc), "다음 갱신 예정 " + kst(s.next_expected_utc)));
    }
    for (const name of ["en", "ko"]) {
      const st = (s.streams || {})[name];
      if (!st) continue;
      const label = name === "en" ? "해외(en)" : "한국(ko)";
      const evalOnly = name === "ko" ? " (평가용, 카드 판정에 쓰지 않음)" : "";
      const cov = st.coverage || {};
      box.append(stat(label + " 누적 기사" + evalOnly, num(st.articles_total),
        "마지막 슬롯 " + kst(st.last_slot_utc)));
      box.append(stat(label + " 빠진 슬롯" + evalOnly, num(st.slots_missing_404) + " / " + num(st.slots_processed) + " (" + pct(st.missing_ratio_404) + ")",
        "서버 404 기준 · 파일은 있으나 기사 0건인 슬롯 " + num(st.empty_slots) + "개 (별도)", st.missing_ratio_404 > 0.05 ? "live-held" : ""));
    }
    const held = s.held_by_5pct_rule || [];
    box.append(stat("5% 규칙 보류 (해외 엔진)", held.length ? held.map((h) => h.window + " " + pct(h.missing_ratio)).join(", ") : "없음",
      held.length ? "이 구간을 쓰는 판정은 '근거 부족'으로 보류" : "해외 엔진의 모든 구간 빠진 슬롯 5% 이하", held.length ? "live-held" : ""));
    if (s.cards_error) err.textContent = "카드 계산 오류: " + s.cards_error;
  }

  // 재확인 row: what the Google News check did this run (limits, waiting, errors)
  // 판정 근거 (one line; the former 재확인 row is merged in): the Google News count, the search terms
  // (LLM terms; Wikidata term only when the event has no valid LLM term) and this run's check state.
  function recheckLead(c) {
    const rc = c.recheck, b = c.basis || {};
    let lead;
    const judged = rc && (rc.term_source === "llm" || rc.term_source === "wikidata_ko");
    if (rc && rc.term_source && !judged) lead = "Google 뉴스 확인 중 (한국어 검색어 없음)";
    else if (rc && rc.status === "ok") lead = "Google 뉴스 재확인 " + (rc.count_label || num(rc.count)) + "건";
    else if (b.recheck_count !== null && b.recheck_count !== undefined) lead = "Google 뉴스 재확인 " + num(b.recheck_count) + "건";
    else if (rc && rc.status === "check_failed") lead = "Google 뉴스 재확인 실패";
    else lead = "Google 뉴스 확인 중";
    let terms = "";
    if (rc && rc.term_source === "llm" && (rc.terms || rc.term)) {
      terms = "LLM 검색어 " + (rc.terms || [rc.term]).map((t) => "“" + t + "”").join(", ");
    } else if (rc && rc.term_source === "wikidata_ko" && rc.term) {
      terms = "검색어 “" + rc.term + "” (Wikidata)";
    } else if (rc && rc.term) {
      terms = "영어 이름 “" + rc.term + "”로만 검색됨 (판정에 쓰지 않음)";
    }
    let note = "";
    if (rc && rc.waiting) note = "LLM 검색어로 재확인 대기";
    else if (rc && rc.status === "not_checked_limit") note = "한 번에 50건 제한, 다음 실행에서 확인";
    else if (rc && rc.status === "not_checked_time") note = "이번 실행의 3분 한도 초과, 다음 실행에서 확인";
    else if (rc && rc.status === "check_failed" && rc.error) note = rc.error;
    return { lead: lead, terms: terms, note: note };
  }

  function basisEl(c) {
    const top = recheckLead(c);
    return el("dd", { class: "live-basis" },
      el("div", { class: "live-basis-top" }, el("strong", { text: top.lead }), top.terms ? " · " + top.terms : null,
        top.note ? el("span", { class: "live-time", text: " · " + top.note }) : null));
  }

  // Korean status (Google News) -> .badge variant of style.css (plus .live-none / .live-bad roles)
  const BADGE = { covered: "good", uncovered: "live-none", check_failed: "live-bad", checking: "soft" };
  const badgeClass = (cls) => "badge " + (BADGE[cls] === undefined ? "soft" : BADGE[cls]);

  // overseas counts = event articles (each key's surge .. + 24 h; the major-event filter and the L3h sample
  // use them too), not the engine's 72 h counts; "(집계 중)" until the 24 h have passed
  function overseasText(c) {
    const pending = c.window_24h_complete === false ? " (집계 중)" : "";
    if (!c.articles) return "급부상 후 해외 기사 없음" + pending;
    return "해외 매체 " + num(c.outlets) + "곳 · 기사 " + num(c.articles) + "건 (급부상 후 " + (c.articles_window_hours || 24) + "시간 기준)" + pending;
  }

  // headline / caution / related are added when the cards are served (trendpulse/gkg_card_view.py):
  // the entity that surged is often a side figure, so the event title goes first and the names below it
  function headEl(c) {
    const h = c.headline;
    if (!h) return null;
    const tip = h.source === "llm" ? "LLM이 근거 기사 제목으로 만든 사건 제목" : "근거 기사 중 가장 많은 매체가 실은 제목 (" + num(h.outlets) + "곳)";
    return el("h3", { class: "live-headline", title: tip, text: h.text });
  }

  function relatedEl(c) {
    if (!c.related || !c.related.length) return null;
    const box = el("div", { class: "live-related" }, el("span", { class: "live-time", text: "같은 사건일 수 있는 카드 " }));
    c.related.forEach((r, i) => {
      if (i) box.append(", ");
      box.append(el("span", { class: "live-related-name", text: r.name }), " ",
        el("span", { class: badgeClass(r["class"]), text: r.status_ko }));
    });
    return box;
  }

  function renderCard(c) {
    const k = c.korean;
    const names = el("div", { class: "live-names" + (c.headline ? " sub" : "") });
    c.names.forEach((n, i) => {
      if (i) names.append(el("span", { class: "live-plus", text: "+" }));
      names.append(el("span", { class: "live-name", text: n.name }), el("span", { class: "badge soft", text: n.kind_ko }));
    });
    if (c.card_id) names.append(el("span", { class: "live-id", title: "카드 번호 (급부상 KST 날짜·시각 + 대표 키 해시, 실행마다 같음)", text: c.card_id }));
    const meta = el("dl", { class: "live-meta" },
      el("dt", { text: "해외 급부상" }), el("dd", { text: kst(c.surge_utc) + " · " + overseasText(c) }),
      el("dt", { text: "한국 보도 (추정)" }), el("dd", {}, el("span", { class: badgeClass(k["class"]), text: k.status_ko }),
        k.time_ko ? el("span", { class: "live-time", text: " " + k.time_ko }) : null),
      el("dt", { text: "판정 근거" }), basisEl(c));
    const ev = el("ol", { class: "live-evidence" });
    const llm = c.summary_llm;
    let summary;
    if (llm) {          // numbered sources [1]..[n] are the titles the model was given
      summary = el("div", { class: "live-summary" },
        el("div", {}, el("span", { class: "badge", text: llm.label || "LLM 요약(Solar)" }), " ",
          c.headline && c.headline.source === "llm" ? null : el("strong", { text: llm.title })),   // title already on top
        ...llm.lines.map((x) => el("div", { text: x })));
    } else {
      summary = el("div", { class: "live-summary", text: c.summary });
    }
    for (const a of (llm ? c.sources : c.evidence) || []) {
      const u = safeUrl(a.url);
      ev.append(el("li", {}, u ? el("a", { href: u, target: "_blank", rel: "noopener noreferrer", text: a.title || u }) : el("span", { text: a.title }),
        el("span", { class: "live-dom", text: " · " + a.domain })));
    }
    const warn = c.caution ? el("div", { class: "live-caution", role: "note", text: "⚠ " + c.caution }) : null;
    return el("article", { class: "card live-card", "data-class": k["class"] }, headEl(c), names, warn, meta, relatedEl(c), summary, ev);
  }

  function renderCards(d) {
    const box = document.getElementById("cards");
    box.replaceChildren();
    document.getElementById("nUncovered").textContent = d.uncovered !== undefined ? d.uncovered : "";
    document.getElementById("nAll").textContent = d.total !== undefined ? d.total : "";
    if (d.major_n) document.getElementById("majorN").textContent = d.major_n;
    document.getElementById("majorHidden").textContent = d.major && d.hidden ? "숨겨진 사건 " + d.hidden + "건" : "";
    if (d.status !== "ok") { box.append(el("div", { class: "empty", text: "cards.json 이 아직 없습니다. 갱신을 기다리는 중입니다." })); return; }
    if (!d.cards.length) {
      box.append(el("div", { class: "empty", text: d.note || (filter === "uncovered" ? "지금 한국 미보도 사건이 없습니다." : "카드가 없습니다.") }));
      return;
    }
    d.cards.forEach((c) => box.append(renderCard(c)));
  }

  // ------------------------------------------------------------ 신규 이슈 / 반짝·꾸준 tabs
  function readyBox(d) {
    const sub = d.status === "warming_up"
      ? "스트림 시작 후 " + fx(d.elapsed_days, 1) + "일 경과 · 판정에 " + d.warmup_days + "일 필요"
      : d.status === "insufficient" ? "이 판정에 쓰는 창에서 빠진 15분 슬롯이 5%를 넘었습니다" : (d.message || "");
    return el("div", { class: "live-ready" }, el("div", { class: "live-big", text: d.label_ko || "준비 중" }), el("span", { class: "t-hint", text: sub }));
  }

  function nameCell(r) {
    return el("td", { class: "live-name-cell" }, el("span", { text: r.name }), " ", el("span", { class: "badge soft", text: KIND_KO[r.kind] || r.kind }),
      r.in_top_k ? el("span", { class: "badge", title: "엔진의 신규 이슈 Top K (진입 사건 기록 대상)", text: "Top K" }) : null);
  }

  function rowEl(r, cells) {
    cells.forEach((td, i) => { if (i !== 1 && !td.className) td.className = "num"; });
    const tr = el("tr", { "data-key": r.key, tabindex: "0", class: r.key === selected ? "selected" : null }, ...cells);
    tr.addEventListener("click", () => selectKey(r.key));
    tr.addEventListener("keydown", (e) => { if (e.key === "Enter") selectKey(r.key); });
    return tr;
  }

  function header(cols) {
    return el("thead", {}, el("tr", {}, ...cols.map((h, i) => el("th", { class: i === 1 ? null : "num", text: h }))));
  }

  function renderTab(d) {
    const body = document.getElementById("tabBody");
    const hint = document.getElementById("tabHint");
    body.replaceChildren();
    if (d.llm) document.getElementById("askMode").textContent = d.llm.enabled ? "· " + d.llm.label + " " + (d.llm.model || "") : "· 오프라인 응답 (LLM 키 없음)";
    if (d.status !== "ok") { hint.textContent = ""; body.append(readyBox(d)); return; }
    hint.textContent = "판정 시점 " + kstT(d.t) + " · 스냅샷 " + kst(d.built_utc);
    if (!d.rows.length) { body.append(el("div", { class: "empty", text: "표시할 행이 없습니다." })); return; }
    const table = el("table", { class: "rank-table" });
    const tb = el("tbody");
    if (d.tab === "new") {
      hint.textContent += " · 72시간 기사 " + d.min_articles + "건·매체 " + d.min_outlets + "곳 이상, lift = (72h+1)/(168h+1) 큰 순 · 자격 " + num(d.qualified) + "개";
      table.append(header(["#", "이름", "lift", "72h 기사", "매체", "보도율 72h/168h"]));
      d.rows.forEach((r, i) => tb.append(rowEl(r, [el("td", { text: i + 1 }), nameCell(r), el("td", { text: "×" + fx(r.lift, 2) }),
        el("td", { text: num(r.articles_72h) }), el("td", { text: r.outlets >= 8 ? "8+" : num(r.outlets) }),
        el("td", { text: fx(r.rate, 1) + " / " + fx(r.rate_168h, 1) })])));
    } else {
      hint.textContent += " · ratio = (168h+1)/(720h+1), " + d.factor + "배 이상 최근 급증 · 1/" + d.factor + " 이하 식는 중";
      table.append(header(["#", "이름", "분류", "ratio", "보도율 168h/720h", "근거"]));
      let last = null, gi = 0;
      for (const r of d.rows) {
        if (r.group !== last) { tb.append(el("tr", { class: "live-grp" }, el("td", { colspan: "6", text: GROUP_KO[r.group] || r.group }))); last = r.group; gi = 0; }
        gi += 1;
        tb.append(rowEl(r, [el("td", { text: gi }), nameCell(r), el("td", {}, el("span", { class: "badge " + ({ rising: "live-none", steady: "good", cooling: "soft" }[r.label] || "soft"), text: r.label_ko })),
          el("td", { text: fx(r.ratio, 2) }), el("td", { text: fx(r.rate, 1) + " / " + fx(r.rate_720h, 1) }), el("td", { text: num(r.evidence) })]));
      }
    }
    table.append(tb);
    body.append(table);
  }

  const NS = "http://www.w3.org/2000/svg";
  function svgEl(tag, attrs, text) {
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    if (text !== undefined) e.textContent = text;
    return e;
  }

  function hourlyChart(h) {
    const counts = h.counts || [];
    if (!counts.length) return el("p", { class: "empty", text: "시간별 기사 수 없음" });
    const W = 400, H = 120, L = 30, B = 18, T = 8, R = 6, n = counts.length;
    const max = Math.max(1, ...counts);
    const svg = svgEl("svg", { class: "live-chart", viewBox: "0 0 " + W + " " + H, role: "img", "aria-label": "시간별 기사 수 (최근 168시간)" });
    for (const q of [0, 0.5, 1]) {
      const y = T + (1 - q) * (H - T - B);
      svg.append(svgEl("line", { class: "live-gridline", x1: L, x2: W - R, y1: y, y2: y }), svgEl("text", { x: L - 4, y: y + 3, "text-anchor": "end" }, String(Math.round(max * q))));
    }
    const bw = (W - L - R) / n;
    counts.forEach((c, i) => {
      if (!c) return;
      const bh = (c / max) * (H - T - B);
      const r = svgEl("rect", { class: "live-bar", x: L + i * bw, y: H - B - bh, width: Math.max(1, bw - 0.4), height: bh });
      r.append(svgEl("title", {}, kstT(h.start + i * h.step) + " · " + c + "건"));
      svg.append(r);
    });
    svg.append(svgEl("text", { x: L, y: H - 4 }, kstT(h.start)), svgEl("text", { x: W - R, y: H - 4, "text-anchor": "end" }, "지금"));
    return svg;
  }

  function rateChart(ser) {
    const n = ser.t.length;
    if (n < 2 || !ser.r168.some((v) => v !== null)) {
      return el("p", { class: "empty", text: "보도율 기록이 아직 " + n + "개 시점뿐입니다. 이 키가 목록에 든 뒤 엔진 스냅샷(1시간)마다 쌓입니다." });
    }
    const W = 400, H = 130, L = 30, B = 18, T = 8, R = 6;
    const vals = ["r72", "r168", "r720"].flatMap((f) => ser[f].filter((v) => v !== null));
    const max = Math.max(...vals, 0) * 1.1 || 1;
    const x = (i) => L + (i / (n - 1)) * (W - L - R);
    const y = (v) => T + (1 - v / max) * (H - T - B);
    const svg = svgEl("svg", { class: "live-chart", viewBox: "0 0 " + W + " " + H, role: "img", "aria-label": "보정 보도율 추이" });
    for (const q of [0, 0.5, 1]) svg.append(svgEl("line", { class: "live-gridline", x1: L, x2: W - R, y1: y(max * q), y2: y(max * q) }),
      svgEl("text", { x: L - 4, y: y(max * q) + 3, "text-anchor": "end" }, fx(max * q, max < 10 ? 1 : 0)));
    for (const f of ["r720", "r72", "r168"]) {
      let d = "", pen = false;
      ser[f].forEach((v, i) => { if (v === null) { pen = false; return; } d += (pen ? "L" : "M") + x(i).toFixed(1) + "," + y(v).toFixed(1); pen = true; });
      if (d) svg.append(svgEl("path", { class: f, d: d }));
    }
    svg.append(svgEl("text", { x: L, y: H - 4 }, kstT(ser.t[0])), svgEl("text", { x: W - R, y: H - 4, "text-anchor": "end" }, kstT(ser.t[n - 1])));
    return svg;
  }

  function renderDetail(d) {
    const box = document.getElementById("detail");
    box.replaceChildren();
    if (d.status !== "ok") { box.append(el("p", { class: "empty", text: d.message || d.error || "불러오지 못했습니다." })); return; }
    const r = d.row, rates = d.rates || {};
    const where = r ? (r.tab === "new" ? "신규 이슈" : r.tab === "trend" ? "반짝·꾸준" : "7일 주요") + " 목록" : "현재 목록 밖";
    box.append(el("div", { class: "d-title" }, el("h2", { text: d.key.slice(2) })),
      el("div", { class: "d-entry" }, el("span", { class: "badge soft", text: KIND_KO[d.key[0]] }), " " + where + " · 판정 시점 " + kstT(d.t)));
    const meta = el("dl", { class: "live-meta" },
      el("dt", { text: "보정 보도율" }), el("dd", { text: "72h " + fx(rates.r72, 1) + " · 168h " + fx(rates.r168, 1) + " · 720h " + fx(rates.r720, 1) + " 건/시간" }));
    if (r && r.lift !== undefined) meta.append(el("dt", { text: "lift" }), el("dd", { text: "×" + fx(r.lift, 2) + " · 72시간 기사 " + num(r.articles_72h) + "건 · 매체 " + (r.outlets >= 8 ? "8+" : num(r.outlets)) + "곳" }));
    if (r && r.ratio !== undefined && r.ratio !== null) meta.append(el("dt", { text: "ratio" }), el("dd", { text: fx(r.ratio, 2) + " · " + r.label_ko }));
    const ents = d.entries || [];
    meta.append(el("dt", { text: "신규 진입" }), el("dd", { text: ents.length ? ents.map((e) => (e.kind === "first" ? "첫 진입 " : "재진입 ") + kstT(e.t) + " (" + e.rank + "위)").join(", ") : "최근 30일 신규 Top K 진입 없음" }));
    box.append(meta);
    const hr = d.hourly || {};
    box.append(el("div", { class: "d-sec", text: "시간별 기사 수 (최근 168시간, 1시간 단위)" }),
      hourlyChart({ start: hr.start, step: hr.step, counts: (hr.counts || {})[d.key] || [] }));
    box.append(el("div", { class: "d-sec", text: "보정 보도율 추이 (엔진 스냅샷마다, 최근 168시간)" }), rateChart(d.series),
      el("div", { class: "legend" }, ...[["org", "72h"], ["acc", "168h"], ["dash", "720h"]]
        .map(([c, t]) => el("span", {}, el("i", { class: c }), t))));
    const ev = d.evidence || { articles: [] };
    box.append(el("div", { class: "d-sec", text: "근거 기사 (최근 168시간 " + num(ev.total) + "건 중 최신 " + ev.articles.length + "건)" }));
    const ol = el("ol", { class: "live-detail-list" });
    for (const a of ev.articles) {
      const u = safeUrl(a.url);
      ol.append(el("li", {}, el("span", { class: "live-dom", text: "#" + a.idx + " " }), u ? el("a", { href: u, target: "_blank", rel: "noopener noreferrer", text: a.title || u }) : el("span", { text: a.title }),
        el("span", { class: "live-dom", text: " · " + a.domain + " · " + kstT(a.ts) })));
    }
    if (!ev.articles.length) ol.append(el("li", { class: "empty", text: "근거 기사 없음 (목록에 표시된 키만 모읍니다)" }));
    box.append(ol);
    const co = d.cooccurring || { keys: [] };
    if (co.keys.length) {
      box.append(el("div", { class: "d-sec", text: "함께 나온 키 (근거 기사 " + co.articles + "건 기준)" }),
        el("div", { class: "chips" }, ...co.keys.map(([k, c]) => { const b = el("button", { class: "chip click", type: "button", text: k.slice(2) + " " + c }); b.addEventListener("click", () => selectKey(k)); return b; })));
    }
  }

  async function selectKey(key) {
    selected = key;
    document.querySelectorAll("#tabBody tr[data-key]").forEach((tr) => tr.classList.toggle("selected", tr.dataset.key === key));
    try {
      renderDetail(await getJSON("/api/live/key?full=1&limit=20&key=" + encodeURIComponent(key)));
    } catch (e) {
      document.getElementById("detail").replaceChildren(el("p", { class: "live-err", text: "불러오기 실패: " + e }));
    }
  }

  async function ask(ev) {
    ev.preventDefault();
    const q = document.getElementById("askInput").value.trim();
    if (!q) return;
    const box = document.getElementById("answer");
    box.replaceChildren(el("span", { class: "t-hint" }, el("span", { class: "spinner" }), "확인하는 중…"));
    try {
      const res = await fetch("/api/live/ask", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: q, key: selected }) });
      const r = await res.json();
      if (!res.ok || r.status === "waiting") { box.replaceChildren(el("span", { class: "live-err", text: r.error || r.message })); return; }
      const mode = r.mode === "offline" ? "오프라인 응답 (모델 미사용)" : /fallback/.test(r.mode) ? "오프라인 응답 (모델 대체)" : r.mode;
      box.replaceChildren(el("div", { class: "live-mode", text: (r.demo ? "DEMO · " : "") + "기준 " + r.as_of + " · " + mode }),
        r.warning ? el("div", { class: "live-err", text: r.warning }) : null, el("div", { text: r.answer }));
      const cites = (r.citations || []).filter((c) => c.valid);
      if (cites.length) {
        const ol = el("ol", {});
        for (const c of cites) {
          const u = safeUrl(c.url);
          ol.append(el("li", {}, "#" + c.idx + " ", u ? el("a", { href: u, target: "_blank", rel: "noopener noreferrer", text: c.title || u }) : c.title, " · " + c.domain));
        }
        box.append(ol);
      }
      if (r.key && r.key !== selected && tab) selectKey(r.key);
    } catch (e) {
      box.replaceChildren(el("span", { class: "live-err", text: "질문 실패: " + e }));
    }
  }

  function setMode() {
    document.getElementById("cards").hidden = !!tab;
    document.getElementById("tabPanel").hidden = !tab;
    document.getElementById("majorBar").hidden = !!tab || filter !== "uncovered";
    document.getElementById("accuracyNote").hidden = !!tab;   // the note is about the card judgment
  }

  async function load() {
    try {
      const second = tab ? getJSON("/api/live/tab?tab=" + tab + "&kind=" + kind)
        : getJSON("/api/live/cards?filter=" + filter + "&major=" + (document.getElementById("majorOnly").checked ? "1" : "0"));
      const [s, c] = await Promise.all([getJSON("/api/live/status"), second]);
      renderStatus(s);
      if (tab) renderTab(c); else renderCards(c);
      document.getElementById("clock").textContent = STATIC ? "웹 사본 · 서버 없이 미리 계산한 결과" : "화면 갱신 " + KST.format(new Date()) + " KST · 60초마다";
    } catch (e) {
      document.getElementById("statusErr").textContent = "불러오기 실패: " + e;
      setLive(false, "연결 끊김");
    }
  }

  document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => {
    if (b.dataset.tab) tab = b.dataset.tab; else { tab = null; filter = b.dataset.filter; }
    document.querySelectorAll(".tab").forEach((x) => x.setAttribute("aria-selected", String(x === b)));
    setMode();
    load();
  }));
  document.querySelectorAll("#kindSeg button").forEach((b) => b.addEventListener("click", () => {
    kind = b.dataset.kind;
    document.querySelectorAll("#kindSeg button").forEach((x) => x.setAttribute("aria-checked", String(x === b)));
    load();
  }));
  if (!STATIC) document.getElementById("askForm").addEventListener("submit", ask);
  document.getElementById("majorOnly").addEventListener("change", load);
  document.getElementById("btnReload").addEventListener("click", load);
  document.getElementById("btnTheme").addEventListener("click", () => {
    const order = ["system", "light", "dark"];
    const cur = document.documentElement.dataset.theme || "system";
    const next = order[(order.indexOf(cur) + 1) % order.length];
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("tp-theme", next); } catch (e) {}
  });
  // appbar clock: KST time, every second (like the v0.4 clock)
  // Shared alert buttons open the corresponding GKG entity, including names
  // whose rule follows a hidden word (e.g. trump -> donald trump).
  window.select = async (keyword) => {
    if (STATIC) return;
    const response = await fetch("/api/live/resolve?keyword=" + encodeURIComponent(keyword));
    if (!response.ok) return;
    const result = await response.json();
    if (!result.key) return;
    tab = "new";
    document.querySelectorAll(".tab").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === tab)));
    setMode();
    await load();
    await selectKey(result.key);
    document.getElementById("detail").scrollIntoView({ behavior: "smooth", block: "center" });
  };
  const CLOCK = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
  const frozenAt = document.querySelector(".live-frozen-banner[data-generated]");
  if (frozenAt) {           // frozen snapshot: show its time, not a running clock
    document.getElementById("clockDate").textContent = frozenAt.dataset.generated.replace(/^.* (\d\d:\d\d).*$/, "$1");
    document.getElementById("clockDate").title = "고정 스냅샷 생성 시각 (KST)";
  } else {
    const tick = () => { document.getElementById("clockDate").textContent = CLOCK.format(new Date()); };
    tick();
    setInterval(tick, 1000);
  }
  load();
  if (!STATIC) setInterval(load, REFRESH_MS);
})();
