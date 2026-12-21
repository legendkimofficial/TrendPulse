"use strict";

const get = (id) => document.getElementById(id);
const fieldNames = {
  "materials-science": "재료과학", "environmental-science": "환경과학",
  "computing-and-statistics": "컴퓨터·통계", biomedicine: "생명·의학",
  astronomy: "천문학", physics: "물리학", chemistry: "화학", mathematics: "수학"
};
const sourceNames = { arxiv: "arXiv", europe_pmc: "Europe PMC", openalex: "OpenAlex" };
const labels = {
  complete: "수집 완료", collection_gap: "수집 누락", not_collected: "미수집",
  no_results: "자료 0건", insufficient_sample: "비교 표본 부족", no_surge: "급상승 없음",
  solar: "Solar 평가", offline: "오프라인 기준 평가", offline_fallback: "오프라인 대체 평가",
  hot_topic: "핫토픽", watch: "관찰 중", insufficient_evidence: "근거 부족",
  solar_api_error: "Upstage 호출 실패", solar_timeout: "Upstage 응답 시간 초과",
  solar_validation_failed: "Solar 답변의 근거 검증 실패"
};
let state;
let current;
let serial = 0;

function node(tag, value) {
  const el = document.createElement(tag);
  if (value !== undefined) el.textContent = value;
  return el;
}

async function json(url, options) {
  const response = await fetch(url, options);
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || "요청을 처리하지 못했습니다.");
  return body;
}

function drawEvidence(target, rows) {
  target.replaceChildren();
  if (!rows.length) {
    target.append(node("li", "이 시점의 근거 문서가 없습니다."));
    return;
  }
  for (const row of rows) {
    const item = node("li", row.title);
    const meta = node("small", `${row.event_date} · ${row.period === "recent" ? "최근" : "직전"} 7일 · `);
    for (const record of row.records) {
      const source = sourceNames[record.source] || record.source;
      const link = record.url && /^https?:\/\//i.test(record.url);
      const label = `${source} ${record.source_id}`;
      if (link) {
        const anchor = node("a", label);
        anchor.href = record.url;
        anchor.target = "_blank";
        anchor.rel = "noopener noreferrer";
        meta.append(anchor);
      } else {
        meta.append(node("span", label));
      }
    }
    item.append(meta);
    target.append(item);
  }
}

function drawChart(daily) {
  const days = Array.from({ length: 14 }, (_, index) => {
    const day = new Date(`${state.start}T00:00:00Z`);
    day.setUTCDate(day.getUTCDate() + index);
    const key = day.toISOString().slice(0, 10);
    const counts = daily[key] || { mentions: 0, total: 0 };
    return { key, ...counts, share: counts.total ? counts.mentions / counts.total : 0 };
  });
  const max = Math.max(...days.map((day) => day.share), 0.01);
  get("chart").replaceChildren(...days.map((day, index) => {
    const bin = node("div");
    bin.className = index < 7 ? "bin" : "bin recent";
    bin.title = `${day.key} · ${day.mentions}/${day.total}`;
    bin.setAttribute("aria-label", bin.title);
    const bar = node("span");
    bar.style.height = `${100 * day.share / max}%`;
    bin.append(bar);
    return bin;
  }));
  get("axis").replaceChildren(node("span", state.start), node("span", state.recent_start),
                             node("span", state.end));
}

function metric(label, value) {
  const item = node("div", label);
  item.append(node("b", value));
  return item;
}

function signed(value) {
  return `${value > 0 ? "+" : ""}${value.toFixed(2)}%p`;
}

async function showTopic(field, term, button) {
  const generation = ++serial;
  current = null;
  get("detail").hidden = true;
  get("answer").replaceChildren();
  get("comparison").replaceChildren();
  for (const row of get("rows").querySelectorAll("tr")) row.classList.remove("selected");
  button.closest("tr").classList.add("selected");
  try {
    const topic = await json(`/api/science/topic?${new URLSearchParams({ field, term, snapshot_id: state.snapshot_id })}`);
    if (generation !== serial) return;
    current = { field, term };
    get("topic").textContent = term;
    get("score").textContent = signed(topic.stats.change_pp);
    get("metrics").replaceChildren(
      metric("직전 7일", `${topic.stats.previous.mentions} / ${topic.stats.previous.total}`),
      metric("최근 7일", `${topic.stats.recent.mentions} / ${topic.stats.recent.total}`),
      metric("7일 비중 변화", signed(topic.stats.weekly_share_change_pp)),
    );
    drawChart(topic.daily);
    drawEvidence(get("evidence"), topic.evidence);
    get("detail").hidden = false;
    get("evaluate").disabled = false;
  } catch (error) {
    if (generation === serial) showNotice(error.message);
  }
}

function drawRows() {
  const field = get("field").value;
  const data = state.fields[field];
  get("compare-field").disabled = !data.candidates.length;
  get("comparison").replaceChildren();
  const rank = data.rankings[get("ranking").value];
  const candidates = new Map(data.candidates.map((candidate) => [candidate.term, candidate]));
  const body = get("rows");
  body.replaceChildren();
  get("ranking-empty").hidden = !!rank.length;
  get("ranking-empty").textContent = labels[data.status] || "이 순위에서 표시할 용어가 없습니다.";
  for (const term of rank) {
    const stats = candidates.get(term);
    const button = node("button", term);
    button.type = "button";
    button.className = "term";
    button.addEventListener("click", () => showTopic(field, term, button));
    const row = node("tr");
    const first = node("td");
    first.append(button);
    row.append(first, node("td", `${stats.recent.mentions}/${stats.recent.total}`),
               node("td", signed(stats.change_pp)));
    body.append(row);
  }
  body.querySelector("button")?.click();
  if (!rank.length) {
    ++serial;
    current = null;
    get("detail").hidden = true;
  }
}

function showNotice(message) {
  get("notice").hidden = false;
  get("notice").textContent = message;
}

get("field").addEventListener("change", drawRows);
get("ranking").addEventListener("change", drawRows);
get("ask").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!current) return;
  const generation = serial;
  const button = get("evaluate");
  const answer = get("answer");
  button.disabled = true;
  answer.textContent = "근거를 확인하고 있습니다…";
  try {
    const assessment = await json("/api/science/assess", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...current, snapshot_id: state.snapshot_id, question: get("question").value })
    });
    if (generation !== serial) return;
    answer.replaceChildren(node("strong", `${labels[assessment.mode]} · ${labels[assessment.verdict]}`),
                           node("p", assessment.label), node("p", assessment.rationale));
    if (assessment.terms.length > 1) answer.append(node("p", assessment.terms.join(" · ")));
    if (assessment.warning) answer.append(node("p", labels[assessment.warning] || assessment.warning));
    if (assessment.citations.length) {
      const citations = node("ul");
      citations.className = "evidence";
      drawEvidence(citations, assessment.citations);
      answer.append(citations);
    }
  } catch (error) {
    if (generation === serial) answer.textContent = error.message;
  } finally {
    if (generation === serial) button.disabled = false;
  }
});

(async () => {
  try {
    state = await json("/api/science");
    get("mode").textContent = state.solar_configured ? "Solar 키 입력됨" : "평가 대기 · 오프라인 가능";
    get("window").textContent = `${state.start} — ${state.end} UTC · ${state.config.short_half_life_days}/${state.config.long_half_life_days}일 반감기`;
    for (const [source, coverage] of Object.entries(state.coverage)) {
      get("sources").append(node("span", `${sourceNames[source] || source} · ${labels[coverage.status] || coverage.status}`));
    }
    if (state.demo) showNotice("시연용 합성 자료입니다. 실제 과학 동향을 나타내지 않습니다.");
    const latest = state.latest_collection;
    if (latest && latest.snapshot_id !== state.snapshot_id) {
      showNotice(`최근 수집 ${latest.as_of} · ${labels[latest.status] || latest.status}. 화면은 이전 유효 스냅샷 ${state.as_of}을 표시합니다.`);
    }
    const fields = Object.keys(state.fields);
    if (!fields.length) {
      showNotice(labels[state.status] || "이 스냅샷에서 표시할 분야가 없습니다.");
      return;
    }
    for (const field of fields) {
      const choice = node("option", fieldNames[field] || field);
      choice.value = field;
      get("field").append(choice);
    }
    get("dashboard").hidden = false;
    drawRows();
  } catch (error) {
    showNotice(error.message);
  }
})();

async function setKey(key) {
  try {
    const result = await json("/api/science/solar-key", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key })
    });
    get("mode").textContent = result.solar_configured ? "Solar 키 입력됨" : "평가 대기 · 오프라인 가능";
    get("key-status").textContent = result.solar_configured
      ? "이번 실행에만 사용합니다." : "키 연결을 해제했습니다.";
  } catch (error) {
    get("key-status").textContent = error.message;
  }
}
get("solar-key").addEventListener("submit", (event) => {
  event.preventDefault();
  const input = get("api-key");
  if (input.value.trim()) setKey(input.value);
  input.value = "";
});
get("disconnect").addEventListener("click", () => {
  get("api-key").value = "";
  setKey("");
});

get("compare-field").addEventListener("click", async () => {
  const field = get("field").value;
  const target = get("comparison");
  const button = get("compare-field");
  const generation = serial;
  button.disabled = true;
  target.textContent = "분야별 후보와 근거를 비교하고 있습니다…";
  try {
    const result = await json("/api/science/assess", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ field, snapshot_id: state.snapshot_id, mode: "compare_field" })
    });
    if (field !== get("field").value || generation !== serial) return;
    target.replaceChildren(node("strong", `${labels[result.mode]} · ${labels[result.verdict]}`),
                           node("p", `${result.label} · ${signed(result.stats.change_pp)}`),
                           node("p", result.rationale));
    if (result.warning) target.append(node("p", result.warning === "comparison_sample_insufficient"
      ? "서로 다른 근거를 가진 후보가 2개 미만입니다."
      : labels[result.warning] || result.warning));
    if (result.mode === "solar" && result.compared_terms.length) {
      const list = node("ul");
      for (const term of result.compared_terms) {
        list.append(node("li", `${term.term} · ${signed(term.change_pp)} · 최근 ${term.recent.mentions}/${term.recent.total}건`));
      }
      target.append(list);
    }
    const citations = node("ul");
    citations.className = "evidence";
    drawEvidence(citations, result.citations);
    target.append(citations);
  } catch (error) {
    if (generation === serial) target.textContent = error.message;
  } finally {
    if (field === get("field").value) button.disabled = false;
  }
});
