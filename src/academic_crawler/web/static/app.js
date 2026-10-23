"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

async function api(path, opts = {}) {
  const init = { ...opts };
  if (opts.json !== undefined) {
    init.method = init.method || "POST";
    init.headers = { "Content-Type": "application/json" };
    init.body = JSON.stringify(opts.json);
  }
  const res = await fetch(path, init);
  const body = res.headers.get("content-type")?.includes("json") ? await res.json() : null;
  if (!res.ok) {
    const d = body?.detail;
    throw new Error(Array.isArray(d) ? d.map((x) => `${x.loc?.slice(-1)[0]}: ${x.msg}`).join(", ") : d || `HTTP ${res.status}`);
  }
  return body;
}

let toastTimer;
function toast(msg, isErr = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = `toast show${isErr ? " err" : ""}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.className = "toast"), isErr ? 6000 : 3000);
}

async function withBusy(btn, fn) {
  btn.disabled = true;
  try { return await fn(); } catch (e) { toast(e.message, true); } finally { btn.disabled = false; }
}

/* ── tabs ─────────────────────────────────────────────── */
$$(".tab").forEach((tab) => tab.addEventListener("click", () => {
  $$(".tab").forEach((t) => { t.classList.toggle("on", t === tab); t.setAttribute("aria-selected", t === tab); });
  $$(".panel").forEach((p) => p.classList.toggle("on", p.id === `panel-${tab.dataset.tab}`));
  if (tab.dataset.tab === "local") loadSources();
}));

/* ── shared options ───────────────────────────────────── */
$$(".options-slot").forEach((slot) => slot.append($("#options-tpl").content.cloneNode(true)));

function readOptions(form) {
  const f = new FormData(form);
  return {
    pos: f.getAll("pos").concat("noun").filter((v, i, a) => a.indexOf(v) === i),
    kinds: f.getAll("kinds"),
    min_len: +f.get("min_len"), top: +f.get("top"), n: +f.get("n"),
    dedup: f.has("dedup"),
    stopwords: f.get("stopwords"), synonyms: f.get("synonyms"), user_words: f.get("user_words"),
  };
}

/* ── TEXTOM ───────────────────────────────────────────── */
const today = new Date();
const iso = (d) => d.toISOString().slice(0, 10);
$('#textom-collect-form [name="end"]').value = iso(today);
$('#textom-collect-form [name="start"]').value = iso(new Date(today.getTime() - 90 * 864e5));

async function checkSession() {
  const pill = $("#session-pill");
  try {
    const s = await api("/api/textom/session");
    pill.textContent = `${s.user_id} 로그인됨`;
    pill.className = "pill ok";
    return true;
  } catch (e) {
    pill.textContent = e.message;
    pill.className = "pill err";
    return false;
  }
}

const list = { collect: { page: 1 }, clean: { page: 1 } };

function stateCell(state) {
  const label = { finish: "완료", wait: "대기", calc: "계산 중", working: "진행 중", ready: "준비" }[state] || state;
  return `<span class="state ${esc(state)}">${esc(label)}</span>`;
}

function pager(el, kind, count, pageSize) {
  const p = list[kind].page;
  el.innerHTML = `<button class="btn sm" data-dir="-1" ${p <= 1 ? "disabled" : ""}>이전</button>
    <span>${p}쪽</span><button class="btn sm" data-dir="1" ${count < pageSize ? "disabled" : ""}>다음</button>`;
  $$("button", el).forEach((b) => b.onclick = () => { list[kind].page += +b.dataset.dir; kind === "collect" ? loadCollects() : loadCleans(); });
}

async function loadCollects() {
  const table = $("#collect-table");
  table.innerHTML = `<tbody><tr><td class="empty">불러오는 중…</td></tr></tbody>`;
  try {
    const rows = await api(`/api/textom/collects?page=${list.collect.page}&keyword=${encodeURIComponent($("#collect-search").value)}`);
    table.innerHTML = `<thead><tr><th>idx</th><th>제목</th><th>상태</th><th>기간</th><th>채널</th><th class="num">용량(KB)</th><th>등록일</th><th></th></tr></thead>
      <tbody>${rows.map((r) => `<tr>
        <td class="num">${esc(r.idx)}</td><td class="title">${esc(r.title)}</td><td>${stateCell(r.collect_state)}</td>
        <td>${esc(r.date_start)} ~ ${esc(r.date_end)}</td><td class="wrap">${esc(r.channel_kind)}</td>
        <td class="num">${r.total_size ? (+r.total_size).toFixed(1) : "—"}</td><td>${esc(r.regdate)}</td>
        <td><div class="row-actions"><button class="btn sm" data-detail="${esc(r.idx)}">상세</button>
          <button class="btn sm accent" data-refine="${esc(r.idx)}" data-title="${esc(r.title)}" ${r.collect_state !== "finish" ? "disabled" : ""}>전처리</button></div></td>
      </tr>`).join("") || `<tr><td class="empty" colspan="8">수집 내역이 없습니다</td></tr>`}</tbody>`;
    pager($("#collect-pager"), "collect", rows.length, 10);
  } catch (e) {
    table.innerHTML = `<tbody><tr><td class="empty">${esc(e.message)}</td></tr></tbody>`;
  }
}

async function loadCleans() {
  const table = $("#clean-table");
  table.innerHTML = `<tbody><tr><td class="empty">불러오는 중…</td></tr></tbody>`;
  try {
    const rows = await api(`/api/textom/cleans?page=${list.clean.page}&keyword=${encodeURIComponent($("#clean-search").value)}`);
    table.innerHTML = `<thead><tr><th>no</th><th>데이터</th><th>상태</th><th>버전</th><th>생성일</th><th></th></tr></thead>
      <tbody>${rows.map((r) => {
        const ok = r.state === "finish" ? "" : "disabled";
        return `<tr><td class="num">${esc(r.no)}</td><td class="title">${esc(r.data_name)}</td><td>${stateCell(r.state)}</td>
          <td class="num">${esc(r.version_no)}</td><td>${esc(r.created_at)}</td>
          <td><div class="row-actions">
            <button class="btn sm accent" data-results="${esc(r.no)}" data-title="${esc(r.data_name)}" ${ok}>결과 보기</button>
            <button class="btn sm" data-matrix="${esc(r.no)}" data-title="${esc(r.data_name)}" ${ok}>매트릭스</button>
            <span class="download-menu"><select data-download="${esc(r.no)}" aria-label="다운로드" ${ok}>
              <option value="">다운로드…</option><option value="content">정제 데이터</option><option value="word_freq">단어 빈도</option>
              <option value="tfidf">TF-IDF</option><option value="bigram">bigram</option><option value="trigram">trigram</option>
            </select></span>
          </div></td></tr>`;
      }).join("") || `<tr><td class="empty" colspan="6">정제 내역이 없습니다</td></tr>`}</tbody>`;
    pager($("#clean-pager"), "clean", rows.length, 5);
  } catch (e) {
    table.innerHTML = `<tbody><tr><td class="empty">${esc(e.message)}</td></tr></tbody>`;
  }
}

$("#collect-refresh").onclick = () => { list.collect.page = 1; loadCollects(); };
$("#clean-refresh").onclick = () => { list.clean.page = 1; loadCleans(); };
$("#collect-search").addEventListener("keydown", (e) => e.key === "Enter" && $("#collect-refresh").click());
$("#clean-search").addEventListener("keydown", (e) => e.key === "Enter" && $("#clean-refresh").click());

$("#textom-collect-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  const body = {
    keywords: f.get("keywords").split(",").map((k) => k.trim()).filter(Boolean),
    start: f.get("start"), end: f.get("end"), channels: f.getAll("ch"),
  };
  if (!body.channels.length) return toast("채널을 하나 이상 고르세요", true);
  if (!confirm(`TEXTOM에 수집을 등록합니다.\n키워드: ${body.keywords.join(", ")}\n기간: ${body.start} ~ ${body.end}\n채널: ${body.channels.join(", ")}\n\n계정 수집 용량을 사용합니다.`)) return;
  withBusy(e.submitter, async () => {
    await api("/api/textom/collect", { json: body });
    toast("수집을 등록했습니다. 완료되면 상태가 '완료'로 바뀝니다.");
    list.collect.page = 1;
    loadCollects();
  });
});

$("#collect-table").addEventListener("click", (e) => {
  const btn = e.target.closest("button");
  if (!btn) return;
  if (btn.dataset.detail) {
    withBusy(btn, async () => {
      const d = await api(`/api/textom/collects/${btn.dataset.detail}`);
      const ch = (d.channels || []).map((c) => `${esc(c.channel)}·${esc(c.sub_channel)} <b>${(+c.data_size).toFixed(1)}KB</b>`).join(" &nbsp;/&nbsp; ");
      const box = $("#collect-detail");
      box.hidden = false;
      box.innerHTML = `<b>${esc(d.overview?.[0]?.keyword)}</b> (idx ${esc(btn.dataset.detail)}) — ${ch || "수집된 데이터 없음"}`;
    });
  }
  if (btn.dataset.refine) {
    if (!confirm(`'${btn.dataset.title}' 수집 데이터를 TEXTOM에서 전처리합니다.\n(명사 형태소 분석 + 완전일치 중복 제거)\n\n정제리스트에 새 버전이 생깁니다.`)) return;
    withBusy(btn, async () => {
      await api("/api/textom/refine", { json: { idx: +btn.dataset.refine } });
      toast("전처리를 등록했습니다. 몇 분 뒤 정제리스트에 새 버전이 나타납니다.");
      setTimeout(loadCleans, 3000);
    });
  }
});

$("#clean-table").addEventListener("click", (e) => {
  const btn = e.target.closest("button");
  if (!btn) return;
  if (btn.dataset.results) {
    withBusy(btn, async () => {
      showResults(`TEXTOM · ${btn.dataset.title}`, null, "running", "TEXTOM에서 결과를 받는 중");
      const tables = await api(`/api/textom/results/${btn.dataset.results}?kinds=freq,tfidf,ngram`);
      showResults(`TEXTOM · ${btn.dataset.title}`, tables, "done", `정제 버전 ${btn.dataset.results}`);
    });
  }
  if (btn.dataset.matrix) {
    const top = prompt("매트릭스에 쓸 상위 단어 수 (2~200)\nTEXTOM에 1-mode 매트릭스 분석을 등록합니다.", "50");
    if (!top) return;
    withBusy(btn, async () => {
      const { job_id } = await api("/api/textom/matrix", { json: { sv_no: +btn.dataset.matrix, top: +top } });
      pollJob(job_id, `TEXTOM 매트릭스 · ${btn.dataset.title}`);
    });
  }
});

$("#clean-table").addEventListener("change", (e) => {
  const sel = e.target.closest("select[data-download]");
  if (!sel || !sel.value) return;
  window.location.href = `/api/textom/download/${sel.dataset.download}/${sel.value}`;
  toast("TEXTOM에서 파일을 받는 중입니다");
  sel.value = "";
});

/* ── 독립 수집 ─────────────────────────────────────────── */
let sourcesLoaded = false;
async function loadSources() {
  if (sourcesLoaded) return;
  sourcesLoaded = true;
  const names = { naver: "네이버", daum: "다음", youtube: "YouTube" };
  const kinds = { blog: "블로그", news: "뉴스", cafe: "카페", kin: "지식iN", web: "웹문서", video: "동영상" };
  // 포털별 수집 한계 (2026-10 실측·공식 문서 기준) — 포털 이름 hover/focus 툴팁
  const tips = {
    naver: "네이버 검색 API (NAVER API HUB)\n· 소스마다 최근 최대 1,000건까지만 받습니다.\n· 기간을 넣으면 최신순으로 받아 기간 밖은 버립니다. 오래전 기간은 적게 나옵니다.\n· 기간이 없으면 정확도순.\n· 하루 25,000회 호출 한도.",
    daum: "카카오(다음) 검색 API\n· 뉴스는 없습니다. 네이버 뉴스와 대부분 겹치고, 꼭 필요하면 TEXTOM 탭으로 수집하세요.\n· 블로그 = 티스토리·브런치 글.\n· 최대치 예 (키워드마다 다름): 블로그 588 · 카페 973 · 웹문서 621 · 동영상 450건.\n· 기간을 넣으면 최신순, 없으면 정확도순.",
    youtube: "YouTube Data API\n· 기간을 서버에서 걸러 주므로 오래전 기간도 됩니다.\n· 50건 검색 1회에 할당량 100, 하루 10,000 → 약 100회.",
  };
  try {
    const rows = await api("/api/sources");
    const groups = {};
    for (const s of rows) (groups[s.id.split(":")[0]] ??= []).push(s);
    $("#source-list").innerHTML = Object.entries(groups).map(([p, list]) => `<div class="channel-group">
      <b class="portal" tabindex="0" data-tip="${esc(tips[p] || "")}" aria-label="${esc(names[p] + ". " + (tips[p] || ""))}">${esc(names[p])}</b>
      ${list.map((s) => {
        const k = s.id.split(":")[1];
        return `<label class="${s.has_key ? "" : "disabled"}" title="${s.has_key ? "" : ".env 에 API 키가 없습니다"}">
        <input type="checkbox" name="sources" value="${esc(s.id)}" ${s.has_key ? "" : "disabled"} ${s.has_key && p === "naver" && (k === "blog" || k === "news") ? "checked" : ""}>
        ${esc(k ? kinds[k] : "동영상")}${s.has_key ? "" : ' <span class="tag">키 없음</span>'}</label>`;
      }).join("")}</div>`).join("");
    $("#key-note").textContent = rows.some((s) => !s.has_key) ? "· 키가 없는 소스는 .env 에 API 키를 넣으면 켜집니다 (README 참고)" : "";
  } catch (e) {
    sourcesLoaded = false;
    toast(e.message, true);
  }
}

$("#local-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  const sources = f.getAll("sources");
  if (!sources.length) return toast("사용할 수 있는 소스가 없습니다. .env 에 API 키를 넣어 주세요.", true);
  const body = {
    keyword: f.get("keyword").trim(), sources, limit: +f.get("limit"),
    start: f.get("start") || null, end: f.get("end") || null, full_text: f.has("full_text"),
    options: readOptions(e.target),
  };
  withBusy(e.submitter, async () => {
    const { job_id } = await api("/api/local/run", { json: body });
    pollJob(job_id, `독립 수집 · ${body.keyword}`);
  });
});

/* ── 파일 분석 ─────────────────────────────────────────── */
let uploadId = null;
const drop = $("#drop");
const fileInput = $('#upload-form [name="file"]');
["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, () => drop.classList.remove("over")));
drop.addEventListener("drop", (e) => {
  e.preventDefault();
  if (e.dataTransfer.files.length) { fileInput.files = e.dataTransfer.files; fileInput.dispatchEvent(new Event("change")); }
});

fileInput.addEventListener("change", async () => {
  const file = fileInput.files[0];
  if (!file) return;
  const form = $("#upload-form");
  const [titleSel, contentSel, submit] = [form.title_col, form.content_col, $('button[type="submit"]', form)];
  $(".drop-text", drop).textContent = `${file.name} 올리는 중…`;
  try {
    const fd = new FormData();
    fd.append("file", file);
    const up = await api("/api/upload", { method: "POST", body: fd });
    uploadId = up.upload_id;
    const opts = up.columns.map((c) => `<option>${esc(c)}</option>`).join("");
    titleSel.innerHTML = `<option value="">(없음)</option>${opts}`;
    contentSel.innerHTML = opts;
    titleSel.value = up.detected.title || "";
    contentSel.value = up.detected.content || up.columns[0];
    titleSel.disabled = contentSel.disabled = submit.disabled = false;
    drop.classList.add("has-file");
    $(".drop-text", drop).innerHTML = `${esc(file.name)} <small>컬럼 ${up.columns.length}개${up.detected.content ? " · 제목/본문 자동 인식" : ""}</small>`;
  } catch (e) {
    $(".drop-text", drop).textContent = "파일을 끌어다 놓거나 눌러서 고르세요";
    toast(e.message, true);
  }
});

$("#upload-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  const body = { upload_id: uploadId, title_col: f.get("title_col") || null, content_col: f.get("content_col"), options: readOptions(e.target) };
  withBusy(e.submitter, async () => {
    const { job_id } = await api("/api/upload/analyze", { json: body });
    pollJob(job_id, `파일 분석 · ${fileInput.files[0]?.name || ""}`);
  });
});

/* ── jobs ─────────────────────────────────────────────── */
let pollToken = 0;
async function pollJob(jobId, title) {
  const token = ++pollToken;
  showResults(title, null, "running", "시작하는 중");
  while (token === pollToken) {
    let job;
    try { job = await api(`/api/jobs/${jobId}`); } catch (e) { return showResults(title, null, "error", e.message); }
    if (job.state === "done") return showResults(title, job.result, "done", "완료", `/api/jobs/${jobId}/download`);
    if (job.state === "error") return showResults(title, null, "error", job.message);
    setStatus("running", job.message);
    await new Promise((r) => setTimeout(r, 2000));
  }
}

/* ── results ──────────────────────────────────────────── */
const LABELS = {
  word: "단어", freq: "빈도", percent: "비율(%)", cum_percent: "누적(%)", tfidf: "TF-IDF", df: "DF", idf: "IDF",
  ngram: "N-gram", source: "소스", title: "제목", content: "본문", url: "URL", date: "날짜", tokens: "토큰", keyword: "키워드",
};
const TAB_NAMES = { freq: "빈도", tfidf: "TF-IDF", ngram: "N-gram", matrix: "매트릭스", documents: "문서" };
let current = { tables: {}, tab: null };
const charts = [];

function setStatus(state, msg) {
  const s = $("#result-status");
  s.className = `status ${state}`;
  s.textContent = msg || "";
}

function showResults(title, tables, state, msg, downloadUrl) {
  const sec = $("#results");
  const firstShow = sec.hidden;
  sec.hidden = false;
  $("#result-title").textContent = title;
  setStatus(state, msg);
  const dl = $("#result-download");
  dl.hidden = !downloadUrl;
  if (downloadUrl) dl.href = downloadUrl;
  if (!tables) {
    $("#result-tabs").innerHTML = "";
    $("#result-body").innerHTML = state === "running" ? `<p class="empty">작업이 끝나면 여기에 결과가 나옵니다.</p>` : "";
    if (firstShow) sec.scrollIntoView({ behavior: "smooth", block: "start" });
    return;
  }
  current = { tables, tab: null };
  const names = Object.keys(tables);
  const hasViz = tables.freq || tables.matrix;
  $("#result-tabs").innerHTML = names.map((k) => `<button class="subtab" data-k="${k}">${TAB_NAMES[k] || k}<span class="count">${tables[k].total.toLocaleString()}</span></button>`).join("")
    + (hasViz ? `<button class="subtab" data-k="__viz">시각화</button>` : "");
  $$(".subtab").forEach((b) => b.onclick = () => renderTab(b.dataset.k));
  renderTab(hasViz ? "__viz" : names[0]);
  sec.scrollIntoView({ behavior: "smooth", block: "start" });
}

function renderTab(k) {
  current.tab = k;
  $$(".subtab").forEach((b) => b.classList.toggle("on", b.dataset.k === k));
  charts.splice(0).forEach((c) => c.dispose());
  if (k === "__viz") return renderViz();
  const t = current.tables[k];
  $("#result-body").innerHTML = `<div class="result-tools"><span>${t.total.toLocaleString()}행${t.total > t.rows.length ? ` 중 상위 ${t.rows.length}행 표시 · 전체는 xlsx로` : ""}</span>
      <input type="search" id="table-filter" placeholder="표에서 찾기" aria-label="결과 표 검색"></div>
    <div class="table-wrap result-table"><table id="result-table"></table></div>`;
  const draw = (q = "") => {
    const rows = q ? t.rows.filter((r) => r.some((v) => String(v).includes(q))) : t.rows;
    $("#result-table").innerHTML = `<thead><tr><th class="num">#</th>${t.columns.map((c) => `<th>${esc(LABELS[c] || c)}</th>`).join("")}</tr></thead>
      <tbody>${rows.map((r, i) => `<tr><td class="num">${i + 1}</td>${r.map(cell).join("")}</tr>`).join("") || `<tr><td class="empty" colspan="${t.columns.length + 1}">없음</td></tr>`}</tbody>`;
  };
  draw();
  $("#table-filter").addEventListener("input", (e) => draw(e.target.value.trim()));
}

function cell(v) {
  if (typeof v === "number" || (typeof v === "string" && v !== "" && !isNaN(v) && v.length < 24)) {
    const n = +v;
    return `<td class="num">${Number.isInteger(n) ? n.toLocaleString() : n.toFixed(3)}</td>`;
  }
  const s = String(v ?? "");
  return `<td title="${esc(s.length > 60 ? s.slice(0, 500) : "")}">${esc(s.length > 60 ? s.slice(0, 60) + "…" : s)}</td>`;
}

function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }

const chartResize = new ResizeObserver((entries) => entries.forEach((e) => echarts.getInstanceByDom(e.target)?.resize()));

function chartAt(el) {
  const c = echarts.init(el, null, { renderer: "canvas" });
  charts.push(c);
  chartResize.observe(el);
  return c;
}

function freqRows() {
  const t = current.tables.freq;
  if (!t) return [];
  const wi = t.columns.indexOf("word"), fi = t.columns.indexOf("freq");
  return t.rows.map((r) => ({ name: String(r[wi]), value: +r[fi] }));
}

function renderViz() {
  const freq = freqRows();
  const m = current.tables.matrix;
  $("#result-body").innerHTML = `<div class="viz-grid">
    ${freq.length ? `<div class="viz"><h4>워드클라우드 <small>상위 100</small></h4><div class="chart" id="viz-cloud"></div></div>
    <div class="viz"><h4>빈도 <small>상위 20</small></h4><div class="chart" id="viz-bar"></div></div>` : ""}
    ${m ? `<div class="viz wide"><h4>동시출현 네트워크 <label>연결 하한 <input type="range" id="edge-min" min="1" max="20" value="1"><span id="edge-min-v">1</span></label></h4><div class="chart tall" id="viz-net"></div></div>`
        : `<div class="viz wide"><h4>동시출현 네트워크</h4><p class="empty">매트릭스 결과가 있을 때 그립니다${current.tables.freq ? " (TEXTOM은 정제리스트의 [매트릭스])" : ""}.</p></div>`}
  </div>`;
  const ink = css("--ink"), ink2 = css("--ink-2"), rule = css("--rule"), seal = css("--seal");
  const font = "IBM Plex Sans KR, sans-serif";
  if (freq.length) {
    const top = freq.slice(0, 100), max = top[0]?.value || 1;
    chartAt($("#viz-cloud")).setOption({
      tooltip: { formatter: (p) => `${esc(p.name)}: ${p.value.toLocaleString()}` },
      series: [{
        type: "wordCloud", shape: "circle", gridSize: 6, sizeRange: [12, 58], rotationRange: [0, 0], width: "100%", height: "100%",
        textStyle: { fontFamily: "Gowun Batang, serif", fontWeight: 700, color: (p) => (p.value > max * 0.5 ? seal : p.dataIndex % 3 ? ink : ink2) },
        emphasis: { textStyle: { color: seal } },
        data: top,
      }],
    });
    const bar = freq.slice(0, 20).reverse();
    chartAt($("#viz-bar")).setOption({
      grid: { left: 8, right: 40, top: 8, bottom: 8, containLabel: true },
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
      xAxis: { type: "value", axisLabel: { color: ink2, fontFamily: font }, splitLine: { lineStyle: { color: rule } } },
      yAxis: { type: "category", data: bar.map((d) => d.name), axisLabel: { color: ink, fontFamily: font, interval: 0, fontSize: 11 }, axisLine: { lineStyle: { color: rule } }, axisTick: { show: false } },
      series: [{ type: "bar", data: bar.map((d) => d.value), itemStyle: { color: ink, borderRadius: [0, 3, 3, 0] }, emphasis: { itemStyle: { color: seal } },
        label: { show: true, position: "right", color: ink2, fontFamily: "IBM Plex Mono, monospace", fontSize: 11 } }],
    });
  }
  if (m) drawNetwork(m, null);
}

function drawNetwork(m, minW) {
  const words = m.rows.map((r) => String(r[0])).slice(0, 30);
  const idx = m.columns.slice(1);
  const all = [];
  m.rows.slice(0, 30).forEach((r, i) => words.forEach((w, j) => {
    const v = j > i ? +r[1 + idx.indexOf(w)] || 0 : 0;
    if (v > 0) all.push({ source: words[i], target: w, value: v });
  }));
  const maxW = Math.max(1, ...all.map((l) => l.value));
  const range = $("#edge-min");
  range.max = maxW;
  if (minW === null) {  // 처음엔 강한 연결 60개 정도만 보이게
    const sorted = all.map((l) => l.value).sort((a, b) => b - a);
    minW = sorted[Math.min(59, sorted.length - 1)] || 1;
    range.value = minW;
    $("#edge-min-v").textContent = minW;
  }
  const links = all.filter((l) => l.value >= minW);
  const degree = Object.fromEntries(words.map((w) => [w, 0]));
  links.forEach((l) => { degree[l.source] += l.value; degree[l.target] += l.value; });
  const maxD = Math.max(1, ...Object.values(degree));
  const ink = css("--ink"), ink3 = css("--ink-3"), card = css("--card"), seal = css("--seal");
  let chart = charts.find((c) => c.getDom().id === "viz-net");
  if (!chart) chart = chartAt($("#viz-net"));
  chart.setOption({
    tooltip: { formatter: (p) => (p.dataType === "edge" ? `${esc(p.data.source)} — ${esc(p.data.target)}: ${p.data.value}` : `${esc(p.name)} (연결 강도 ${degree[p.name]})`) },
    series: [{
      type: "graph", layout: "force", roam: true, draggable: true, top: 40, bottom: 40, left: 60, right: 60,
      force: { repulsion: 320, edgeLength: [70, 200], gravity: 0.12 },
      label: { show: true, position: "right", distance: 4, color: ink, fontFamily: "Gowun Batang, serif", fontWeight: 700, fontSize: 13,
               textBorderColor: card, textBorderWidth: 3 },
      data: words.map((w) => ({ name: w, symbolSize: 8 + 30 * (degree[w] / maxD),
        itemStyle: { color: degree[w] > maxD * 0.5 ? seal : degree[w] ? ink : ink3 } })),
      links: links.map((l) => ({ ...l, lineStyle: { width: 0.6 + 4 * (l.value / maxW), color: ink3, opacity: 0.35 + 0.5 * (l.value / maxW), curveness: 0.08 } })),
      emphasis: { focus: "adjacency", lineStyle: { color: seal, opacity: 1 } },
    }],
  }, true);
  range.oninput = () => { $("#edge-min-v").textContent = range.value; drawNetwork(m, +range.value); };
}


/* ── init ─────────────────────────────────────────────── */
checkSession().then((ok) => { if (ok) { loadCollects(); loadCleans(); } else {
  $("#collect-table").innerHTML = $("#clean-table").innerHTML = `<tbody><tr><td class="empty">Chrome(DevTools 포트)에서 TEXTOM에 로그인한 뒤 새로고침하세요</td></tr></tbody>`;
} });
