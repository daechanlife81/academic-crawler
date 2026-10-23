// 데이터 분석 콘솔 (TEXTOM /analyze_/{sv_no}/{menu} 와 같은 구성)
// 상단 대분류 탭 → 하위 탭 → 왼쪽(분석 알고리즘·단어표) / 오른쪽(시각화 결과·시각화 설정)
import { $, $$, api, esc, fmt, toast, withBusy, downloadUrl, downloadCsv, openModal, dsName, sourceLabel } from "./util.js";
import { go } from "./app.js";
import { dataPanel, pager } from "./datasets.js";
import * as C from "./charts.js";

const HEAD = { word: "단어", freq: "빈도(건)", percent: "백분율(%)", cum_percent: "누적백분율(%)", tfidf: "TF-IDF", df: "DF", idf: "IDF", ngram: "단어", source: "출발", target: "도착", value: "가중치" };

export const MENUS = {
  word: {
    name: "단어분석",
    subs: {
      freq: { name: "단어 빈도", title: "단어 빈도(Term Frequency)", kind: "freq", value: "freq", viz: ["wordcloud", "bubble", "bar"],
        desc: "전체 문서에서 특정 단어가 언급된 횟수를 계산합니다.<br>단어 언급빈도는 중요도 평가의 기준으로서 중요도 분석을 통해 문서의 주제 또는 태도나 감성을 추론하는 지표로 활용될 수 있습니다." },
      ngram: { name: "N-gram", title: "N-gram", kind: "ngram", value: "freq", viz: ["bar", "ngramnet"],
        desc: "문자열에서 N개의 연속된 요소를 추출하는 통계 기반 언어 분석모델로, 문장 내 연속하여 동시 출현하는 단어와 그 빈도를 계산합니다. 단어 개수에 따라 N-gram의 종류가 결정됩니다." },
      tfidf: { name: "TF-IDF", title: "TF-IDF", kind: "tfidf", value: "tfidf", viz: ["wordcloud", "bubble", "bar"],
        desc: "단어빈도(TF)와 역문서빈도(IDF, Inverse Document Frequency)를 조합하여 문서에서 특정 단어의 상대적인 중요성을 측정합니다.<br>특정 문서에서는 자주 등장하지만 전체 문서에서는 희귀한 단어일수록 높은 TF-IDF 값을 가집니다." },
    },
  },
  matrix: {
    name: "매트릭스",
    subs: {
      mode1: { name: "1-Mode", title: "매트릭스(Matrix Word)",
        desc: "행과 열이 같은 단어로 이루어진 공출현(Co-occurrence) 매트릭스를 생성합니다.<br>1-mode 매트릭스는 주로 단어 간의 관계를 분석하는 경우 활용합니다. 같은 문서에 함께 나온 문서 수를 셉니다." },
    },
  },
};
const VIZ_NAME = { wordcloud: "워드클라우드", bubble: "버블차트", bar: "막대그래프", ngramnet: "N-gram 네트워크", network: "네트워크" };

let ctx = null;
const charts = new Set();
const resize = new ResizeObserver((es) => es.forEach((e) => echarts.getInstanceByDom(e.target)?.resize()));

export function leave() { charts.forEach((c) => c.dispose()); charts.clear(); }

export async function render(main, params) {
  if (!params.ds || !params.v) return renderPicker(main, params);
  const meta = await api(`/api/datasets/${params.ds}`);
  if (!meta.versions.some((x) => x.v === +params.v)) return renderPicker(main, params);
  ctx = { ds: params.ds, v: +params.v, meta, cache: {} };
  const menu = MENUS[params.m] ? params.m : "word";
  const sub = MENUS[menu].subs[params.s] ? params.s : Object.keys(MENUS[menu].subs)[0];
  main.innerHTML = `
    <div class="console-info"><b>데이터 정보</b><span class="ds">${esc(dsName(meta.name))}</span>
      <label>정제 버전 <select id="ver-sel">${meta.versions.map((x) => `<option value="${x.v}" ${x.v === ctx.v ? "selected" : ""}>${x.v} (${x.count.toLocaleString()}건)</option>`).join("")}</select></label>
      <button class="btn sm" data-preview="raw">원문</button><button class="btn sm" data-preview="tok">정제</button>
      <a class="btn sm ghost" href="#/cleans?ds=${ctx.ds}&v=${ctx.v}">정제리스트</a></div>
    <nav class="console-menu">${Object.entries(MENUS).map(([k, m]) => `<a href="#/analyze?ds=${ctx.ds}&v=${ctx.v}&m=${k}" class="${k === menu ? "on" : ""}">${m.name}</a>`).join("")}</nav>
    <nav class="box-tabs console-sub">${Object.entries(MENUS[menu].subs).map(([k, s]) => `<a href="#/analyze?ds=${ctx.ds}&v=${ctx.v}&m=${menu}&s=${k}" class="${k === sub ? "on" : ""}">${s.name}</a>`).join("")}</nav>
    <div class="console-body"><section class="panel left" id="left"></section><section class="panel right" id="right"></section></div>`;
  $("#ver-sel", main).onchange = (e) => go("analyze", { ds: ctx.ds, v: e.target.value, m: menu, s: sub });
  $$("[data-preview]", main).forEach((b) => (b.onclick = () => previewDocs(b.dataset.preview === "tok")));
  const def = MENUS[menu].subs[sub];
  const left = $("#left", main), right = $("#right", main);
  left.innerHTML = panelTitle(def);
  try {
    await (def.render || wordPanel)(def, left, right, sub);
  } catch (e) {
    left.insertAdjacentHTML("beforeend", `<p class="empty">${esc(e.message)}</p>`);
  }
}

function panelTitle(def) {
  return `<div class="panel-title"><h3>${esc(def.title)}</h3><button class="algo" aria-expanded="true">ⓘ 분석 알고리즘</button></div>
    <div class="desc">${def.desc}</div>`;
}
document.addEventListener("click", (e) => {
  const b = e.target.closest(".panel-title .algo");
  if (!b) return;
  const d = b.closest(".panel").querySelector(".desc");
  d.hidden = !d.hidden;
  b.setAttribute("aria-expanded", !d.hidden);
});

async function tables(kind, q = {}) {
  const qs = new URLSearchParams({ kinds: kind, ...q }).toString();
  return (ctx.cache[qs] ??= api(`/api/datasets/${ctx.ds}/versions/${ctx.v}/tables?${qs}`).then((r) => r[kind]));
}

function renderPicker(main, params) {
  main.innerHTML = `<div class="split"><div class="split-main"><div class="card empty-card">
      <h2>분석할 데이터를 선택하세요</h2><p>오른쪽 목록에서 데이터를 고르고 [데이터 분석하기]를 누르면 마지막 정제 버전으로 콘솔이 열립니다.<br>
      정제 버전이 없으면 <a href="#/refine">데이터 전처리</a>를 먼저 하세요.</p></div></div>
    <aside class="split-side card" id="side"></aside></div>`;
  let sel = null;
  dataPanel($("#side", main), { selected: params.ds, onSelect: (m) => (sel = m),
    button: { label: "데이터 분석하기", onClick: () => {
      if (!sel) return toast("데이터를 선택하세요", true);
      if (!sel.versions.length) return toast("정제 버전이 없습니다. 데이터 전처리를 먼저 하세요.", true);
      go("analyze", { ds: sel.id, v: sel.versions.at(-1).v });
    } } });
}

/* ── 원문/정제 미리보기 ── */
function previewDocs(tokens) {
  const { body } = openModal(tokens ? "정제 데이터" : "원문 데이터", `<div class="tools"><input type="search" placeholder="검색" aria-label="검색"></div>
    <div class="table-wrap"><table class="list-table docs-table"></table></div><div class="pager"></div>`);
  let page = 1;
  const load = async () => {
    const q = $("input", body).value.trim();
    const d = await api(`/api/datasets/${ctx.ds}/docs?page=${page}&size=20&q=${encodeURIComponent(q)}${tokens ? `&v=${ctx.v}` : ""}`);
    $("table", body).innerHTML = `<thead><tr><th class="num">번호</th><th>채널</th><th>${tokens ? "정제" : "제목 · 본문"}</th></tr></thead><tbody>
      ${d.rows.map((r) => `<tr><td class="num">${r.no}</td><td>${esc(sourceLabel(r.source))}</td><td class="clip2">${tokens ? esc(r.tokens) : `<b>${esc(r.title)}</b> ${esc(r.content)}`}</td></tr>`).join("") || `<tr><td colspan="3" class="empty">없음</td></tr>`}</tbody>`;
    pager($(".pager", body), page, Math.ceil(d.total / 20), (p) => { page = p; load(); }, d.total);
  };
  $("input", body).addEventListener("keydown", (e) => { if (e.key === "Enter") { page = 1; load(); } });
  load();
}

/* ── 단어표 (빈도·N-gram·TF-IDF 공용) ── */
export function wordTable(el, t, { checkable = true, max = 3000, onChange } = {}) {
  const rows = t.rows.slice(0, max);
  el.innerHTML = `<div class="sel-bar">상위 <select class="top-n"><option>20</option><option>50</option><option>75</option><option>100</option></select> 단어
      <button class="btn sm violet" data-top>선택</button><button class="btn sm" data-clear>해제</button></div>
    <div class="count-bar"><span><b class="n-sel">0</b>개 선택 / 총 <b>${t.total.toLocaleString()}</b> 개</span>
      <span><button class="link" data-dl-sel>▤ 선택 다운로드</button> <button class="link" data-dl-all>▤ 전체 다운로드</button></span></div>
    <div class="word-table-wrap"><table class="word-table"><thead><tr>${checkable ? `<th class="ck"><input type="checkbox" class="ck-all" aria-label="전체 선택"></th>` : ""}
      ${t.columns.map((c) => `<th>${esc(HEAD[c] || c)}</th>`).join("")}</tr></thead>
      <tbody>${rows.map((r, i) => `<tr>${checkable ? `<td class="ck"><input type="checkbox" data-i="${i}" aria-label="${esc(r[0])} 선택"></td>` : ""}
        ${r.map((v, j) => `<td class="${j ? "num" : "w"}">${j ? fmt(v) : esc(v)}</td>`).join("")}</tr>`).join("") || `<tr><td class="empty" colspan="9">데이터가 없습니다</td></tr>`}</tbody></table></div>
    ${t.total > rows.length ? `<p class="note">상위 ${rows.length.toLocaleString()}개만 표시합니다. 전체는 [전체 다운로드]로 받으세요.</p>` : ""}`;
  const boxes = $$("tbody input[type=checkbox]", el);
  const selected = () => boxes.filter((b) => b.checked).map((b) => rows[+b.dataset.i]);
  const changed = () => { $(".n-sel", el).textContent = selected().length; onChange?.(selected()); };
  $("tbody", el).addEventListener("change", changed);
  $(".ck-all", el)?.addEventListener("change", (e) => { boxes.forEach((b) => (b.checked = e.target.checked)); changed(); });
  $("[data-top]", el).onclick = () => { const n = +$(".top-n", el).value; boxes.forEach((b, i) => (b.checked = i < n)); changed(); };
  $("[data-clear]", el).onclick = () => { boxes.forEach((b) => (b.checked = false)); changed(); };
  $("[data-dl-sel]", el).onclick = () => {
    const s = selected();
    if (!s.length) return toast("다운로드할 단어를 선택하세요", true);
    downloadCsv(`${dsName(ctx.meta.name)}_선택단어.csv`, t.columns.map((c) => HEAD[c] || c), s);
  };
  return { selected, selectTop: (n) => { boxes.forEach((b, i) => (b.checked = i < n)); changed(); }, rows };
}

async function wordPanel(def, left, right, sub) {
  let n = 2;
  left.insertAdjacentHTML("beforeend", `${sub === "ngram" ? `<div class="seg" id="ngram-n">${[2, 3, 4].map((k) => `<button data-n="${k}" class="${k === 2 ? "on" : ""}">${["", "", "Bigram", "Trigram", "Tetragram"][k]}(${k})</button>`).join("")}</div>` : ""}
    <div id="wt"><p class="empty">데이터를 불러오고 있습니다.</p></div>
    <button class="btn cyan round block" id="viz-go">선택단어 시각화 »</button>`);
  const viz = vizPanel(right, def.viz);
  let wt;
  const load = async () => {
    const t = await tables(def.kind, sub === "ngram" ? { n } : {});
    wt = wordTable($("#wt", left), t);
    $("[data-dl-all]", left).onclick = () => downloadUrl(`/api/datasets/${ctx.ds}/versions/${ctx.v}/download?kinds=${def.kind}${sub === "ngram" ? `&n=${n}` : ""}`);
    wt.selectTop(sub === "ngram" ? 30 : 50);
    draw();
  };
  const draw = () => {
    const data = wt.selected().map((r) => ({ name: String(r[0]), value: +r[1] }));
    if (!data.length) return viz.empty("왼쪽 리스트에서 시각화 할 단어를 선택해주세요.");
    viz.show(data);
  };
  $("#viz-go", left).onclick = draw;
  $$("#ngram-n button", left).forEach((b) => (b.onclick = () => { n = +b.dataset.n; $$("#ngram-n button", left).forEach((x) => x.classList.toggle("on", x === b)); load(); }));
  await load();
}

/* ── 시각화 결과 패널 ── */
const SETTINGS = {};  // 차트 종류별 시각화 설정 (화면 안에서 유지)
const DEFAULTS = {
  wordcloud: { palette: "기본", shape: "circle", minSize: 12, maxSize: 60, rotate: false },
  bubble: { palette: "기본", minSize: 24, maxSize: 110 },
  bar: { palette: "기본", horizontal: true, labels: true, multi: false, count: 30 },
  ngramnet: { palette: "기본", layout: "force", minEdge: null, maxNode: 40 },  // minEdge null = 강한 연결 80개만
  network: { palette: "기본", layout: "force", minEdge: null, maxNode: 40 },
};

export function vizPanel(right, types, { title = "시각화 결과" } = {}) {
  let type = types[0], data = null, chart = null;
  right.innerHTML = `<div class="viz-head"><h3>${esc(title)}</h3><div class="tools"><button class="btn sm gray" data-big>⌕ 크게보기</button><button class="btn sm gray" data-png>⤓ 다운로드</button></div></div>
    ${types.length > 1 ? `<div class="seg wide viz-types">${types.map((k) => `<button data-t="${k}" class="${k === type ? "on" : ""}">${VIZ_NAME[k]}</button>`).join("")}</div>` : ""}
    <div class="chart-box"><div class="chart"></div><div class="chart-empty"><span class="ico-list">☰</span><p>왼쪽 리스트에서 시각화 할 단어를 선택해주세요.</p></div></div>
    <div class="viz-settings"><h4>시각화 설정 <button class="link" data-reset title="기본값으로">↻</button></h4><div class="settings-body"></div></div>`;
  const box = $(".chart", right), emptyEl = $(".chart-empty", right);
  const option = (s = settings()) => {
    const d = type === "bar" ? data.slice(0, s.count) : data;
    if (type === "wordcloud") return C.wordcloud(d, s);
    if (type === "bubble") return C.bubble(d, s);
    if (type === "bar") return C.bar(d, s);
    if (type === "ngramnet") return C.network(C.ngramGraph(d), s);
    return C.network(d, s);
  };
  const settings = () => (SETTINGS[type] ??= { ...DEFAULTS[type] });
  const drawChart = () => {
    if (!data) return;
    emptyEl.hidden = true;
    if (!chart) { chart = echarts.init(box); charts.add(chart); resize.observe(box); }
    chart.setOption(option(), true);
  };
  const drawSettings = () => {
    const s = settings();
    const ctl = [];
    ctl.push(`<label>색상 <select data-k="palette">${Object.keys(C.PALETTES).map((p) => `<option ${p === s.palette ? "selected" : ""}>${p}</option>`).join("")}</select></label>`);
    if (type === "wordcloud") ctl.push(`<label>모양 <select data-k="shape">${Object.entries(C.SHAPES).map(([k, v]) => `<option value="${k}" ${k === s.shape ? "selected" : ""}>${v}</option>`).join("")}</select></label>`,
      `<label>최소 글자 <input type="range" min="8" max="30" data-k="minSize" value="${s.minSize}"></label>`,
      `<label>최대 글자 <input type="range" min="30" max="120" data-k="maxSize" value="${s.maxSize}"></label>`,
      `<label class="chk"><input type="checkbox" data-k="rotate" ${s.rotate ? "checked" : ""}> 회전</label>`);
    if (type === "bubble") ctl.push(`<label>최소 크기 <input type="range" min="10" max="60" data-k="minSize" value="${s.minSize}"></label>`,
      `<label>최대 크기 <input type="range" min="60" max="200" data-k="maxSize" value="${s.maxSize}"></label>`);
    if (type === "bar") ctl.push(`<label>막대 수 <input type="range" min="5" max="100" data-k="count" value="${s.count}"></label>`,
      `<label class="chk"><input type="checkbox" data-k="horizontal" ${s.horizontal ? "checked" : ""}> 가로 막대</label>`,
      `<label class="chk"><input type="checkbox" data-k="labels" ${s.labels ? "checked" : ""}> 값 표시</label>`,
      `<label class="chk"><input type="checkbox" data-k="multi" ${s.multi ? "checked" : ""}> 여러 색</label>`);
    if (type === "ngramnet" || type === "network") {
      const links = data ? (type === "network" ? data.links : C.ngramGraph(data).links) : [];
      const maxL = Math.max(1, ...links.map((l) => l.value));
      if (s.minEdge == null) s.minEdge = C.edgeThreshold(links);
      ctl.push(`<label>레이아웃 <select data-k="layout"><option value="force" ${s.layout === "force" ? "selected" : ""}>힘 배치</option><option value="circular" ${s.layout === "circular" ? "selected" : ""}>원형</option></select></label>`,
        `<label>연결 하한 <input type="range" min="0" max="${maxL}" data-k="minEdge" value="${Math.min(s.minEdge, maxL)}"> <output>${s.minEdge}</output></label>`,
        `<label>노드 크기 <input type="range" min="15" max="80" data-k="maxNode" value="${s.maxNode}"></label>`);
    }
    $(".settings-body", right).innerHTML = ctl.join("");
  };
  $(".settings-body", right).addEventListener("input", (e) => {
    const k = e.target.dataset.k;
    if (!k) return;
    settings()[k] = e.target.type === "checkbox" ? e.target.checked : e.target.type === "range" ? +e.target.value : e.target.value;
    const out = e.target.parentElement.querySelector("output");
    if (out) out.textContent = e.target.value;
    drawChart();
  });
  $("[data-reset]", right).onclick = () => { SETTINGS[type] = { ...DEFAULTS[type] }; drawSettings(); drawChart(); };
  $$(".viz-types button", right).forEach((b) => (b.onclick = () => {
    type = b.dataset.t;
    $$(".viz-types button", right).forEach((x) => x.classList.toggle("on", x === b));
    drawSettings(); drawChart();
  }));
  $("[data-png]", right).onclick = () => {
    if (!chart) return toast("시각화 결과가 없습니다", true);
    const a = Object.assign(document.createElement("a"), { href: chart.getDataURL({ type: "png", pixelRatio: 2, backgroundColor: "#fff" }), download: `${dsName(ctx?.meta?.name || "chart")}_${VIZ_NAME[type]}.png` });
    a.click();
  };
  $("[data-big]", right).onclick = () => {
    if (!chart) return toast("시각화 결과가 없습니다", true);
    let big;
    const { body } = openModal(`${VIZ_NAME[type]} 크게 보기`, `<div class="chart big"></div><div class="actions"><button class="btn gray" data-big-png>⤓ 다운로드</button></div>`, () => big?.dispose());
    big = echarts.init($(".chart", body));
    big.setOption(option({ ...settings(), maxSize: (settings().maxSize || 60) * 1.4 }), true);
    $("[data-big-png]", body).onclick = () => Object.assign(document.createElement("a"), { href: big.getDataURL({ type: "png", pixelRatio: 2, backgroundColor: "#fff" }), download: `${VIZ_NAME[type]}.png` }).click();
  };
  drawSettings();
  return {
    show(d) { data = d; if (SETTINGS[type] && "minEdge" in DEFAULTS[type]) SETTINGS[type].minEdge = null; drawSettings(); drawChart(); },
    empty(msg) { data = null; chart?.clear(); emptyEl.hidden = false; $("p", emptyEl).textContent = msg; },
  };
}

/* ── 매트릭스 1-mode ── */
MENUS.matrix.subs.mode1.render = async (def, left, right) => {
  left.insertAdjacentHTML("beforeend", `<p class="note strong">※ 2개~200개 사이의 단어를 선택할 수 있습니다.</p>
    <div id="wt"><p class="empty">데이터를 불러오고 있습니다.</p></div>
    <button class="btn violet round block" id="apply">적용</button>`);
  right.innerHTML = `<div class="viz-head"><h3>매트릭스 결과</h3><div class="tools"><button class="btn sm gray" id="m-dl" disabled>⤓ 다운로드</button></div></div>
    <div class="seg wide" id="m-tabs"><button data-t="matrix" class="on">매트릭스</button><button data-t="edge">엣지리스트</button><button data-t="net">네트워크</button></div>
    <div id="m-body"><div class="chart-empty static"><span class="ico-list">☰</span><p>왼쪽 리스트에서 분석할 단어를 선택해주세요.</p></div></div>`;
  const t = await tables("freq");
  const wt = wordTable($("#wt", left), { columns: ["word", "freq", "percent"], rows: t.rows.map((r) => r.slice(0, 3)), total: t.total }, { max: 1000 });
  $("[data-dl-all]", left).onclick = () => downloadUrl(`/api/datasets/${ctx.ds}/versions/${ctx.v}/download?kinds=freq`);
  wt.selectTop(30);
  let m = null, tab = "matrix";
  const draw = () => {
    const body = $("#m-body", right);
    if (!m) return;
    if (tab === "matrix") {
      body.innerHTML = `<div class="table-wrap matrix-wrap"><table class="matrix-table"><thead><tr><th></th>${m.columns.slice(1).map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
        <tbody>${m.rows.map((r) => `<tr><th>${esc(r[0])}</th>${r.slice(1).map((v) => `<td class="${+v ? "" : "zero"}">${v}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
    } else if (tab === "edge") {
      const g = C.matrixGraph(m);
      const rows = g.links.sort((a, b) => b.value - a.value);
      body.innerHTML = `<div class="table-wrap matrix-wrap"><table class="word-table"><thead><tr><th>#</th><th>단어 1</th><th>단어 2</th><th>공출현</th></tr></thead>
        <tbody>${rows.map((l, i) => `<tr><td class="num">${i + 1}</td><td class="w">${esc(l.source)}</td><td class="w">${esc(l.target)}</td><td class="num">${l.value}</td></tr>`).join("")}</tbody></table></div>`;
    } else {
      body.innerHTML = `<div id="net"></div>`;
      vizPanel($("#net", body), ["network"], { title: "네트워크" }).show(C.matrixGraph(m));
    }
  };
  $$("#m-tabs button", right).forEach((b) => (b.onclick = () => { tab = b.dataset.t; $$("#m-tabs button", right).forEach((x) => x.classList.toggle("on", x === b)); draw(); }));
  let words = "";
  $("#apply", left).onclick = () => withBusy($("#apply", left), async () => {
    const sel = wt.selected().map((r) => r[0]);
    if (sel.length < 2 || sel.length > 200) return toast("2개~200개 사이의 단어를 선택하세요", true);
    words = sel.join(",");
    $("#m-body", right).innerHTML = `<p class="empty">분석 중입니다.</p>`;
    m = await tables("matrix", { words });
    $("#m-dl", right).disabled = false;
    draw();
  });
  $("#m-dl", right).onclick = () => downloadUrl(`/api/datasets/${ctx.ds}/versions/${ctx.v}/download?kinds=matrix&words=${encodeURIComponent(words)}`);
};
