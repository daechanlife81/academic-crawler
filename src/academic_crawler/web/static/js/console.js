// 데이터 분석 콘솔 (TEXTOM /analyze_/{sv_no}/{menu} 와 같은 구성)
// 상단 대분류 탭 → 하위 탭 → 왼쪽(분석 알고리즘·단어표) / 오른쪽(시각화 결과·시각화 설정)
import { $, $$, api, esc, fmt, toast, withBusy, waitJob, downloadUrl, downloadCsv, openModal, dsName, sourceLabel } from "./util.js";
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
      series: { name: "시계열", title: "시계열 분석",
        desc: "기간(일·주·월·년)별 데이터 수집량 또는 선택한 단어의 빈도 변화를 봅니다. 날짜가 있는 데이터(포털/채널 수집)에서만 됩니다. 추세선은 최소제곱 선형 회귀입니다." },
    },
  },
  matrix: {
    name: "매트릭스",
    subs: {
      mode1: { name: "1-Mode", title: "매트릭스(Matrix Word)",
        desc: "행과 열이 같은 단어로 이루어진 공출현(Co-occurrence) 매트릭스를 생성합니다.<br>1-mode 매트릭스는 주로 단어 간의 관계를 분석하는 경우 활용합니다. 같은 문서에 함께 나온 문서 수를 셉니다." },
      mode2: { name: "2-Mode", title: "매트릭스(Matrix Word)",
        desc: "행과 열이 서로 다른 단어로 이루어진 공출현(Co-occurrence) 매트릭스를 생성합니다.<br>2-mode 매트릭스는 주로 단어와 범주 간의 관계를 분석하는 경우 활용합니다." },
    },
  },
};
const NET_NOTE = "※ 네트워크 분석은 [매트릭스] 1-Mode 선택 단어를 중심으로 산출됩니다.";
MENUS.network = {
  name: "네트워크 분석",
  subs: {
    attr: { name: "전체 네트워크", title: "전체 네트워크", kinds: "attr",
      desc: "네트워크 전체에 대한 구조적 기술 통계량을 분석합니다. 네트워크 노드 간의 상호연결성을 통해 밀도·연결정도·지름·평균 경로 길이·군집계수 같은 지수를 측정합니다." },
    centrality: { name: "중심성", title: "중심성", kinds: "centrality",
      desc: "네트워크에서 특정 단어(노드)의 상대적 중요성을 수치화한 값입니다. 중심성 분석을 통해 구조적 위치의 관점에서 보다 영향력과 의미 있는 단어를 파악할 수 있습니다.<br>연결정도·근접·매개 중심성은 연결 여부, 가중 연결정도·위세 중심성은 공출현 빈도를 씁니다." },
    ego: { name: "에고네트워크", title: "에고네트워크", kinds: "ego",
      desc: "전체에서 에고(중심, Ego)노드를 대상으로 하는 네트워크를 추출하며, 에고노드와 연결된 다른 노드(타자, Alter)와의 연결 관계를 분석합니다." },
    shortest: { name: "최단경로", title: "최단경로", kinds: "shortest",
      desc: "네트워크 내에서 시작단어(노드)와 도착단어 사이의 가장 짧은 경로를 분석합니다. 경로(Path)란 한 노드에서 다른 노드에 도착하기 위해 거치는 연결 노드들을 의미합니다." },
    concor: { name: "CONCOR", title: "CONCOR", kinds: "concor",
      desc: "동시에 출현하는 단어 사이의 관계를 분석하여 구조적 등위에 위치한 단어들을 군집화 하는 분석 기법입니다. 상관계수 행렬을 반복 계산해 ±1로 수렴시키며 둘씩 나눕니다." },
    cluster: { name: "클러스터링", title: "클러스터링", kinds: "cluster",
      desc: "네트워크 내의 소규모 그룹을 파악하기 위한 군집 분석 방식입니다. 각 노드가 다른 노드들과 맺는 관계의 패턴을 계산하여 유사한 관계패턴을 갖는 노드들이 동일한 군집으로 분류됩니다." },
  },
};
MENUS.topic = {
  name: "토픽 분석",
  subs: {
    perf: { name: "최적 토픽 성능", title: "최적 토픽 성능",
      desc: "최적의 토픽 개수를 판단하기 위한 Perplexity와 Coherence 점수를 계산합니다.<br>※ Perplexity (복잡도) : 모델의 정확도 판단 지표로, 점수가 낮을수록 정확도가 높습니다.<br>※ Coherence (응집도, UMass) : 토픽의 의미론적 일관성 판단 지표로, 점수가 높을수록 일관성이 높습니다." },
    lda: { name: "LDA 토픽모델링", title: "LDA 토픽모델링",
      desc: "토픽 분석으로 유사한 의미를 가진 키워드들을 주제(Topic)로 묶어 전체 데이터의 잠재적인 의미 구조를 파악합니다." },
  },
};
MENUS.qap = {
  name: "QAP 가설검정",
  subs: {
    corr: { name: "상관분석", title: "QAP 상관분석",
      desc: "동일한 단어로 구성된 2개 이상의 매트릭스에 대한 상관계수를 바탕으로 네트워크간의 상관성을 분석합니다.<br>※ 피어슨 상관계수 : 두 변수 간의 선형적인 관계를 나타내는 지표로, -1에서 1 사이의 값을 가집니다.<br>※ 자카드 계수 : 두 집합 간의 공통된 연결의 비율로, 0에서 1 사이의 값을 가집니다.<br>※ 유클리디안 거리 : 두 매트릭스 간의 거리로, 0에 가까울수록 비슷합니다." },
    reg: { name: "회귀분석", title: "QAP 회귀분석",
      desc: "종속 매트릭스를 하나 이상의 독립 매트릭스로 설명하는 회귀분석(MRQAP)입니다. 종속 매트릭스의 행·열을 무작위로 섞은 결과와 비교해 회귀계수의 유의확률(p-value)을 구합니다." },
  },
};
MENUS.senti = {
  name: "감성분석",
  subs: {
    doc: { name: "문서분류", title: "문서분류 감성 분석", desc: "문서마다 긍정·중립·부정을 분류합니다. 분류 모델을 고르세요." },
    word: { name: "감성어휘", title: "감성어휘 분석",
      desc: "빈도 상위 단어마다 감성(호감·흥미·기쁨·거부감·두려움·슬픔·놀람·분노·통증)과 감성강도를 판정하고 출현 빈도를 계산합니다.<br>TEXTOM은 자체 감성 사전을 쓰고, 여기서는 Jev(TypeSafe)로 단어를 판정합니다. 한 번 판정한 단어는 저장해 두고 다시 쓰므로 비용이 다시 들지 않습니다." },
  },
};
const VIZ_NAME = { wordcloud: "워드클라우드", bubble: "버블차트", bar: "막대그래프", ngramnet: "N-gram 네트워크", network: "네트워크" };

const ORDER = ["word", "topic", "matrix", "network", "qap", "senti"];  // TEXTOM 콘솔 메뉴 순서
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
    <nav class="console-menu">${ORDER.filter((k) => MENUS[k]).map((k) => [k, MENUS[k]]).map(([k, m]) => `<a href="#/analyze?ds=${ctx.ds}&v=${ctx.v}&m=${k}" class="${k === menu ? "on" : ""}">${m.name}</a>`).join("")}</nav>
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
  const markWords = (ws) => { const set = new Set(ws); boxes.forEach((b) => (b.checked = set.has(String(rows[+b.dataset.i][0])))); changed(); };
  return { selected, selectTop: (n) => { boxes.forEach((b, i) => (b.checked = i < n)); changed(); }, markWords, rows };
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
  right.innerHTML = `<div class="viz-head"><h3>${esc(title)}</h3><div class="tools"><button class="btn sm gray" data-custom title="이 데이터를 커스터마이징 화면으로 보냅니다">◐ 커스터마이징</button><button class="btn sm gray" data-big>⌕ 크게보기</button><button class="btn sm gray" data-png>⤓ 다운로드</button></div></div>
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
  $("[data-custom]", right).onclick = () => {
    if (!data) return toast("시각화 결과가 없습니다", true);
    const net = type === "network";
    const table = net ? { columns: ["출발", "도착", "가중치"], rows: data.links.map((l) => [l.source, l.target, l.value]) }
      : { columns: [type === "ngramnet" ? "N-gram" : "단어", "값"], rows: data.map((d) => [d.name, d.value]) };
    const to = { wordcloud: "wordcloud", bubble: "bar", bar: "bar", ngramnet: "ngramnet", network: "network" }[type];
    sessionStorage.setItem("acrawl-custom", JSON.stringify({ type: to, table, source: `${dsName(ctx?.meta?.name || "")} 콘솔 결과` }));
    go("custom");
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

/* ── 단어 선택 (직접 선택 / 파일 업로드) ── */
function wordSource(el, onWords) {
  el.insertAdjacentHTML("beforeend", `<div class="pick-src"><span class="label">단어선택</span>
    <label class="chk"><input type="radio" name="src" value="pick" checked> 단어 선택하기</label>
    <label class="chk"><input type="radio" name="src" value="file"> 파일 업로드</label>
    <span class="file-in" hidden><input type="file" accept=".xlsx,.xls,.csv" aria-label="단어 파일"><small>첫 열에 단어</small></span></div>`);
  const box = el.lastElementChild;
  $$("[name=src]", box).forEach((r) => (r.onchange = () => ($(".file-in", box).hidden = r.value !== "file" || !r.checked)));
  $("input[type=file]", box).onchange = (e) => withBusy(null, async () => {
    const fd = new FormData();
    fd.append("file", e.target.files[0]);
    const { words } = await api("/api/wordfile", { method: "POST", body: fd });
    if (!words.length) return toast("파일에서 단어를 찾지 못했습니다", true);
    onWords(words);
    toast(`${words.length}개 단어를 불러왔습니다`);
  });
}

function matrixTable(m) {
  return `<div class="table-wrap matrix-wrap"><table class="matrix-table"><thead><tr><th></th>${m.columns.slice(1).map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
    <tbody>${m.rows.map((r) => `<tr><th>${esc(r[0])}</th>${r.slice(1).map((v) => `<td class="${+v ? "" : "zero"}">${fmt(v)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

function edgeTable(rows, heads = ["단어 1", "단어 2", "공출현"]) {
  return `<div class="table-wrap matrix-wrap"><table class="word-table"><thead><tr><th>#</th>${heads.map((h) => `<th>${h}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((l, i) => `<tr><td class="num">${i + 1}</td><td class="w">${esc(l.source)}</td><td class="w">${esc(l.target)}</td><td class="num">${fmt(l.value)}</td></tr>`).join("")}</tbody></table></div>`;
}

/* ── 매트릭스 1-mode ── */
const COEF = { pearson: "상관 계수", euclidean: "유클리디언 계수", cosine: "코사인 계수", jaccard: "자카드 계수" };
MENUS.matrix.subs.mode1.render = async (def, left, right) => {
  left.insertAdjacentHTML("beforeend", `<p class="note strong">※ 2개~200개 사이의 단어를 선택할 수 있습니다.</p>`);
  let fileWords = null;
  wordSource(left, (w) => { fileWords = w; wt.markWords(w); });
  left.insertAdjacentHTML("beforeend", `<div id="wt"><p class="empty">데이터를 불러오고 있습니다.</p></div>
    <button class="btn violet round block" id="apply">적용</button>`);
  right.innerHTML = `<div class="viz-head"><h3>매트릭스 결과</h3><div class="tools"><button class="btn sm gray" id="m-dl" disabled>⤓ 다운로드</button></div></div>
    <div class="seg wide" id="m-tabs"><button data-t="matrix" class="on">매트릭스</button><button data-t="edge">엣지리스트</button>
      ${Object.entries(COEF).map(([k, v]) => `<button data-t="${k}">${v}</button>`).join("")}<button data-t="net">네트워크</button></div>
    <div id="m-body"><div class="chart-empty static"><span class="ico-list">☰</span><p>왼쪽 리스트에서 분석할 단어를 선택해주세요.</p></div></div>`;
  const t = await tables("freq");
  const wt = wordTable($("#wt", left), { columns: ["word", "freq", "percent"], rows: t.rows.map((r) => r.slice(0, 3)), total: t.total }, { max: 1000 });
  $("[data-dl-all]", left).onclick = () => downloadUrl(`/api/datasets/${ctx.ds}/versions/${ctx.v}/download?kinds=freq`);
  wt.selectTop(30);
  let m = null, tab = "matrix", words = "";
  const draw = async () => {
    const body = $("#m-body", right);
    if (!m) return;
    if (tab === "matrix") body.innerHTML = matrixTable(m);
    else if (tab === "edge") body.innerHTML = edgeTable(C.matrixGraph(m).links.sort((a, b) => b.value - a.value));
    else if (tab === "net") {
      body.innerHTML = `<div id="net"></div>`;
      vizPanel($("#net", body), ["network"], { title: "네트워크" }).show(C.matrixGraph(m));
    } else {
      body.innerHTML = `<p class="empty">계산 중입니다.</p>`;
      const c = await tables("similarity", { words, coef: tab });
      body.innerHTML = `<div id="heat" class="chart heat"></div>${matrixTable(c)}`;
      const chart = echarts.init($("#heat", body));
      charts.add(chart);
      chart.setOption(C.heatmap(c, { reverse: tab === "euclidean" }));
    }
  };
  $$("#m-tabs button", right).forEach((b) => (b.onclick = () => { tab = b.dataset.t; $$("#m-tabs button", right).forEach((x) => x.classList.toggle("on", x === b)); draw(); }));
  $("#apply", left).onclick = () => withBusy($("#apply", left), async () => {
    const fromFile = $("[name=src]:checked", left).value === "file";
    const sel = fromFile ? fileWords || [] : wt.selected().map((r) => r[0]);
    if (sel.length < 2 || sel.length > 200) return toast(fromFile ? "단어 파일을 올려 주세요 (2~200개)" : "2개~200개 사이의 단어를 선택하세요", true);
    words = sel.join(",");
    $("#m-body", right).innerHTML = `<p class="empty">분석 중입니다.</p>`;
    m = await tables("matrix", { words });
    $("#m-dl", right).disabled = false;
    draw();
  });
  $("#m-dl", right).onclick = () => {
    const kinds = tab in COEF ? `similarity&coef=${tab}` : tab === "edge" ? "edgelist" : "matrix";
    downloadUrl(`/api/datasets/${ctx.ds}/versions/${ctx.v}/download?kinds=${kinds}&words=${encodeURIComponent(words)}`);
  };
};

/* ── 매트릭스 2-mode ── */
MENUS.matrix.subs.mode2.render = async (def, left, right) => {
  left.insertAdjacentHTML("beforeend", `<p class="note strong">※ 열단어·행단어를 각각 골라 [열단어]·[행단어]로 넣고 [적용]을 누르세요 (각 200개까지).</p>`);
  const picked = { col: [], row: [] };
  wordSource(left, (w) => { const which = confirm(`불러온 ${w.length}개를 열단어로 넣을까요?\n[취소]를 누르면 행단어로 넣습니다.`) ? "col" : "row"; picked[which] = w; showPicked(); });
  left.insertAdjacentHTML("beforeend", `<div class="mode2-pick"><button class="btn sm violet" data-to="col">열단어 ⇢</button><button class="btn sm cyan" data-to="row">행단어 ⇢</button>
      <div><b>열</b> <span id="p-col" class="note">-</span></div><div><b>행</b> <span id="p-row" class="note">-</span></div></div>
    <div id="wt"><p class="empty">데이터를 불러오고 있습니다.</p></div>
    <button class="btn violet round block" id="apply">적용</button>`);
  const showPicked = () => ["col", "row"].forEach((k) => ($(`#p-${k}`, left).textContent = picked[k].length ? `${picked[k].length}개: ${picked[k].slice(0, 8).join(", ")}${picked[k].length > 8 ? " …" : ""}` : "-"));
  right.innerHTML = `<div class="viz-head"><h3>매트릭스 결과</h3><div class="tools"><button class="btn sm gray" id="m-dl" disabled>⤓ 다운로드</button></div></div>
    <div class="seg wide" id="m-tabs"><button data-t="matrix" class="on">매트릭스</button><button data-t="edge">엣지리스트</button><button data-t="heat">히트맵</button><button data-t="net">네트워크</button></div>
    <div id="m-body"><div class="chart-empty static"><span class="ico-list">☰</span><p>※ 열단어, 행단어 모두 선택 완료 후 적용 버튼을 클릭하여 매트릭스 결과를 확인해 주세요.</p></div></div>`;
  const t = await tables("freq");
  const wt = wordTable($("#wt", left), { columns: ["word", "freq", "percent"], rows: t.rows.map((r) => r.slice(0, 3)), total: t.total }, { max: 1000 });
  $("[data-dl-all]", left).onclick = () => downloadUrl(`/api/datasets/${ctx.ds}/versions/${ctx.v}/download?kinds=freq`);
  $$("[data-to]", left).forEach((b) => (b.onclick = () => {
    const sel = wt.selected().map((r) => r[0]);
    if (!sel.length) return toast("표에서 단어를 체크하세요", true);
    picked[b.dataset.to] = sel;
    showPicked();
    wt.selectTop(0);
  }));
  let m = null, tab = "matrix";
  const links = () => m.rows.flatMap((r) => r.slice(1).map((v, j) => ({ source: String(r[0]), target: m.columns[j + 1], value: +v }))).filter((l) => l.value > 0).sort((a, b) => b.value - a.value);
  const draw = () => {
    const body = $("#m-body", right);
    if (!m) return;
    if (tab === "matrix") body.innerHTML = matrixTable(m);
    else if (tab === "edge") body.innerHTML = edgeTable(links(), ["행단어", "열단어", "공출현"]);
    else if (tab === "heat") {
      body.innerHTML = `<div id="heat" class="chart heat"></div>`;
      const chart = echarts.init($("#heat", body));
      charts.add(chart);
      chart.setOption(C.heatmap(m, { diagonal: true }));
    } else {
      body.innerHTML = `<div id="net"></div>`;
      const ls = links(), w = {};
      ls.forEach((l) => { w[l.source] = (w[l.source] || 0) + l.value; w[l.target] = (w[l.target] || 0) + l.value; });
      const rowSet = new Set(m.rows.map((r) => String(r[0])));
      vizPanel($("#net", body), ["network"], { title: "네트워크 (행·열 단어)" }).show({
        nodes: Object.entries(w).map(([name, value]) => ({ name, value, group: rowSet.has(name) ? "행단어" : "열단어" })), links: ls });
    }
  };
  $$("#m-tabs button", right).forEach((b) => (b.onclick = () => { tab = b.dataset.t; $$("#m-tabs button", right).forEach((x) => x.classList.toggle("on", x === b)); draw(); }));
  const q = () => ({ rows: picked.row.join(","), cols: picked.col.join(",") });
  $("#apply", left).onclick = () => withBusy($("#apply", left), async () => {
    if (!picked.col.length || !picked.row.length) return toast("열단어와 행단어를 모두 선택하세요", true);
    $("#m-body", right).innerHTML = `<p class="empty">분석 중입니다.</p>`;
    m = await tables("matrix2", q());
    $("#m-dl", right).disabled = false;
    draw();
  });
  $("#m-dl", right).onclick = () => downloadUrl(`/api/datasets/${ctx.ds}/versions/${ctx.v}/download?kinds=matrix2&${new URLSearchParams(q())}`);
};

/* ── 시계열 ── */
MENUS.word.subs.series.render = async (def, left, right) => {
  left.insertAdjacentHTML("beforeend", `<nav class="line-tabs" id="s-tabs"><button data-t="count" class="on">수집량</button><button data-t="word">단어빈도</button></nav>
    <div class="form-table compact">
      <div class="row"><div class="th">기간단위 선택</div><div class="td">${Object.entries({ D: "일", W: "주", M: "월", Y: "년" }).map(([k, v]) => `<label class="chk"><input type="radio" name="unit" value="${k}" ${k === "M" ? "checked" : ""}> ${v}</label>`).join("")}</div></div>
      <div class="row"><div class="th">추세선</div><div class="td"><select id="trend"><option value="">없음</option><option value="1">선형</option></select></div></div>
    </div>
    <div id="s-words" hidden><p class="note strong">분석단어 선택: 시계열로 볼 단어를 체크하세요 (10개 이하 권장).</p><div id="wt"></div></div>
    <button class="btn violet round block" id="apply">적용</button>`);
  right.innerHTML = `<div class="viz-head"><h3>시각화 결과</h3><div class="tools"><button class="btn sm gray" id="s-dl" disabled>⤓ 다운로드</button><button class="btn sm gray" id="s-png">⤓ 이미지</button></div></div>
    <div class="chart-box"><div class="chart" id="s-chart"></div><div class="chart-empty"><span class="ico-list">☰</span><p>[적용]을 누르면 시계열이 그려집니다.</p></div></div>
    <div id="s-table"></div>`;
  let mode = "count", wt = null, chart = null, query = null;
  $$("#s-tabs button", left).forEach((b) => (b.onclick = async () => {
    mode = b.dataset.t;
    $$("#s-tabs button", left).forEach((x) => x.classList.toggle("on", x === b));
    $("#s-words", left).hidden = mode !== "word";
    if (mode === "word" && !wt) {
      const t = await tables("freq");
      wt = wordTable($("#wt", left), { columns: ["word", "freq"], rows: t.rows.map((r) => r.slice(0, 2)), total: t.total }, { max: 1000 });
      wt.selectTop(5);
    }
  }));
  $("#apply", left).onclick = () => withBusy($("#apply", left), async () => {
    const words = mode === "word" ? wt.selected().map((r) => r[0]) : [];
    if (mode === "word" && !words.length) return toast("분석단어를 선택하세요", true);
    query = { unit: $("[name=unit]:checked", left).value, trend: $("#trend", left).value === "1", words: words.join(",") };
    const s = await tables("series", query);
    $(".chart-empty", right).hidden = true;
    if (!chart) { chart = echarts.init($("#s-chart", right)); charts.add(chart); resize.observe($("#s-chart", right)); }
    chart.setOption(C.line(s), true);
    $("#s-dl", right).disabled = false;
    $("#s-table", right).innerHTML = `<div class="table-wrap matrix-wrap"><table class="word-table"><thead><tr>${s.columns.map((c) => `<th>${esc(c === "period" ? "기간" : c === "count" ? "수집량" : c)}</th>`).join("")}</tr></thead>
      <tbody>${s.rows.map((r) => `<tr>${r.map((v, j) => `<td class="${j ? "num" : "w"}">${fmt(v)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  });
  $("#s-dl", right).onclick = () => downloadUrl(`/api/datasets/${ctx.ds}/versions/${ctx.v}/download?kinds=series&${new URLSearchParams(query)}`);
  $("#s-png", right).onclick = () => chart ? Object.assign(document.createElement("a"), { href: chart.getDataURL({ type: "png", pixelRatio: 2, backgroundColor: "#fff" }), download: "시계열.png" }).click() : toast("시각화 결과가 없습니다", true);
};

/* ── 네트워크 분석 (6개 하위 메뉴 공용) ── */
const netSel = {};  // 데이터·버전별 분석단어 선택 (하위 메뉴를 옮겨도 유지)
const HEAD_NET = { metric: "항목", value: "값", word: "단어", degree: "연결정도 중심성", weighted_degree: "가중 연결정도", closeness: "근접 중심성",
  betweenness: "매개 중심성", eigenvector: "위세 중심성", block: "군집", cluster: "군집", path_no: "경로", path: "최단경로", steps: "단계 수",
  weight_sum: "공출현 합", source: "출발", target: "도착", weight: "공출현" };
const METHODS = { louvain: "루베인(Louvain)", leiden: "레이든(Leiden)", girvan_newman: "Girvan-Newman", cnm: "Clauset-Newman-Moore" };

function plainTable(t) {
  return `<div class="table-wrap matrix-wrap"><table class="word-table"><thead><tr>${t.columns.map((c) => `<th>${esc(HEAD_NET[c] || c)}</th>`).join("")}</tr></thead>
    <tbody>${t.rows.map((r) => `<tr>${r.map((v, j) => `<td class="${typeof v === "number" ? "num" : j ? "" : "w"}">${fmt(v)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

for (const [key, def] of Object.entries(MENUS.network.subs)) def.render = (d, left, right) => netPanel(d, left, right, key);

async function netPanel(def, left, right, sub) {
  const selKey = `${ctx.ds}:${ctx.v}`;
  const opt = {
    cluster: `<div class="row"><div class="th">분석모델</div><div class="td"><select name="method">${Object.entries(METHODS).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select></div></div>`,
    concor: `<div class="row"><div class="th">군집 수</div><div class="td"><select name="blocks">${[2, 4, 8, 16].map((n) => `<option ${n === 4 ? "selected" : ""}>${n}</option>`).join("")}</select></div></div>`,
    ego: `<div class="row"><div class="th">에고(Ego) 노드</div><div class="td"><input name="ego" list="net-words" placeholder="분석단어 중 하나"></div></div>`,
    shortest: `<div class="row"><div class="th">시작단어</div><div class="td"><input name="source" list="net-words"></div></div>
      <div class="row"><div class="th">도착단어</div><div class="td"><input name="target" list="net-words"></div></div>`,
  }[sub] || "";
  left.insertAdjacentHTML("beforeend", `<p class="note strong">${NET_NOTE}</p>
    <form class="form-table compact" id="net-opt">${opt}<div class="row"><div class="th">분석단어</div><div class="td"><label class="chk"><input type="radio" checked> 바로 선택하기</label>
      <span class="note" id="n-sel"></span></div></div></form><datalist id="net-words"></datalist>
    <div id="wt"><p class="empty">데이터를 불러오고 있습니다.</p></div>
    <button class="btn violet round block" id="apply">적용</button>`);
  right.innerHTML = `<div class="viz-head"><h3>${esc(def.title)} 분석 결과</h3><div class="tools"><button class="btn sm gray" id="n-dl" disabled>⤓ 다운로드</button></div></div>
    <div id="n-body"><div class="chart-empty static"><span class="ico-list">☰</span><p>매트릭스 분석 단어를 선택하고 [적용]을 누르세요.</p></div></div>`;
  const t = await tables("freq");
  const wt = wordTable($("#wt", left), { columns: ["word", "freq", "percent"], rows: t.rows.map((r) => r.slice(0, 3)), total: t.total },
    { max: 1000, onChange: (rows) => { netSel[selKey] = rows.map((r) => String(r[0])); syncWords(); } });
  const syncWords = () => {
    const ws = netSel[selKey] || [];
    $("#n-sel", left).textContent = `${ws.length}개 선택`;
    $("#net-words", left).innerHTML = ws.map((w) => `<option value="${esc(w)}">`).join("");
    const f = $("#net-opt", left);
    if (f.ego && !f.ego.value) f.ego.value = ws[0] || "";
    if (f.source && !f.source.value) { f.source.value = ws[1] || ""; f.target.value = ws.at(-1) || ""; }
  };
  $("[data-dl-all]", left).onclick = () => downloadUrl(`/api/datasets/${ctx.ds}/versions/${ctx.v}/download?kinds=freq`);
  if (netSel[selKey]) wt.markWords(netSel[selKey]); else wt.selectTop(30);
  let query = null;
  $("#apply", left).onclick = () => withBusy($("#apply", left), async () => {
    const words = netSel[selKey] || [];
    if (words.length < 2 || words.length > 200) return toast("분석단어를 2개~200개 사이로 선택하세요", true);
    const f = new FormData($("#net-opt", left));
    query = { kinds: def.kinds, words: words.join(","), ...Object.fromEntries([...f.entries()].filter(([k]) => ["method", "blocks", "ego", "source", "target"].includes(k))) };
    $("#n-body", right).innerHTML = `<p class="empty">분석 중입니다.</p>`;
    const r = await api(`/api/datasets/${ctx.ds}/versions/${ctx.v}/network?${new URLSearchParams(query)}`);
    $("#n-dl", right).disabled = false;
    showNet(sub, r, $("#n-body", right));
  });
  $("#n-dl", right).onclick = () => downloadUrl(`/api/datasets/${ctx.ds}/versions/${ctx.v}/network/download?${new URLSearchParams(query)}`);
}

function showNet(sub, r, body) {
  const g = C.matrixGraph(r.matrix);
  const groupBy = (t, col) => { const i = t.columns.indexOf(col); return Object.fromEntries(t.rows.map((x) => [String(x[0]), `${HEAD_NET[col]} ${x[i]}`])); };
  const withGroups = (grp) => ({ ...g, nodes: g.nodes.map((n) => ({ ...n, group: grp[n.name] })) });
  const tabs = {
    attr: [["전체 네트워크", () => plainTable(r.attr)], ["시각화 결과", (el) => net(el, g)]],
    centrality: [["중심성 분석 결과", () => plainTable(r.centrality)], ["시각화 결과", (el) => centralityNet(el, g, r.centrality)]],
    ego: [["에고네트워크 속성", () => plainTable(r.ego_attr)], ["에고네트워크 중심성", () => plainTable(r.ego_centrality)],
      ["시각화 결과", (el) => { const eg = C.matrixGraph(r.ego_matrix), ego = String(r.ego_matrix.rows[0][0]);
        net(el, { ...eg, nodes: eg.nodes.map((n) => ({ ...n, group: n.name === ego ? "에고" : "알터" })) }, "※ 연결선 = 공출현 빈도, 연결선이 두꺼울수록 공출현 빈도가 높음을 의미함"); }]],
    shortest: [["최단경로", () => plainTable(r.paths)],
      ["네트워크 시각화", (el) => { const on = new Set(r.sankey.rows.flatMap((x) => [String(x[0]), String(x[1])]));
        net(el, { ...g, nodes: g.nodes.map((n) => ({ ...n, group: on.has(n.name) ? "경로" : "기타" })) }); }],
      ["생키 시각화", (el) => { el.innerHTML = `<div class="chart" id="sk"></div>`; const c = echarts.init($("#sk", el)); charts.add(c);
        c.setOption(C.sankey(r.sankey.rows.map((x) => ({ source: String(x[0]), target: String(x[1]), value: +x[2] })))); }]],
    concor: [["CONCOR", () => plainTable(r.concor)], ["시각화 결과", (el) => net(el, withGroups(groupBy(r.concor, "block")))]],
    cluster: [["클러스터링", () => plainTable(r.cluster_info) + plainTable(r.cluster)], ["시각화 결과", (el) => net(el, withGroups(groupBy(r.cluster, "cluster")))]],
  }[sub];
  body.innerHTML = `<div class="seg wide" id="n-tabs">${tabs.map(([n], i) => `<button data-i="${i}" class="${i === tabs.length - 1 ? "on" : ""}">${n}</button>`).join("")}</div><div id="n-view"></div>`;
  const open = (i) => {
    $$("#n-tabs button", body).forEach((b) => b.classList.toggle("on", +b.dataset.i === i));
    const view = $("#n-view", body);
    const html = tabs[i][1](view);
    if (typeof html === "string") view.innerHTML = html;
  };
  $$("#n-tabs button", body).forEach((b) => (b.onclick = () => open(+b.dataset.i)));
  open(tabs.length - 1);
}

function net(el, graph, note) {
  el.innerHTML = `<div class="net-wrap"></div>${note ? `<p class="note">${note}</p>` : ""}`;
  vizPanel($(".net-wrap", el), ["network"], { title: "시각화 결과" }).show(graph);
}

function centralityNet(el, g, t) {
  el.innerHTML = `<label class="inline-sel">노드 크기 기준 <select>${["degree", "weighted_degree", "closeness", "betweenness", "eigenvector"].map((c) => `<option value="${c}" ${c === "betweenness" ? "selected" : ""}>${HEAD_NET[c]}</option>`).join("")}</select></label><div class="net-wrap"></div>`;
  const panel = vizPanel($(".net-wrap", el), ["network"], { title: "시각화 결과" });
  const draw = (col) => { const i = t.columns.indexOf(col), v = Object.fromEntries(t.rows.map((x) => [String(x[0]), +x[i]]));
    panel.show({ ...g, nodes: g.nodes.map((n) => ({ ...n, value: v[n.name] || 0 })) }); };
  $("select", el).onchange = (e) => draw(e.target.value);
  draw("betweenness");
}

/* ── 토픽 분석 ── */
const TOPIC_PARAMS = [["alpha", "Alpha", 0.01, 5, 0.01, 0.5], ["beta", "Beta", 0.001, 1, 0.001, 0.01], ["iterations", "Iterations", 10, 500, 10, 50],
  ["k", "토픽 수", 2, 50, 1, 10], ["n_words", "토픽 단어 수", 5, 50, 1, 30]];

async function runJob(url, body, statusEl, files) {
  const init = files ? { method: "POST", body: files } : { json: body };
  const { job_id } = await api(url, init);
  statusEl.className = "status running";
  try {
    return await waitJob(job_id, (m) => (statusEl.textContent = m));
  } catch (e) {
    statusEl.className = "status err"; statusEl.textContent = e.message; throw e;
  } finally {
    if (statusEl.className !== "status err") { statusEl.className = "status"; statusEl.textContent = ""; }
  }
}

function topicForm(left, perf) {
  left.insertAdjacentHTML("beforeend", `<form class="form-table compact" id="t-form">
    <div class="row"><div class="th">파라미터 선택</div><div class="td"><label class="chk"><input type="radio" name="custom" value="0" checked> 기본값</label><label class="chk"><input type="radio" name="custom" value="1"> 사용자설정</label></div></div>
    ${TOPIC_PARAMS.filter(([k]) => !(perf && (k === "k" || k === "n_words"))).map(([k, label, min, max, step, val]) => `<div class="row"><div class="th">${label}</div><div class="td slider">
      <input type="number" name="${k}" min="${min}" max="${max}" step="${step}" value="${val}" disabled><input type="range" data-for="${k}" min="${min}" max="${max}" step="${step}" value="${val}" disabled aria-label="${label}"></div></div>`).join("")}
    ${perf ? `<div class="row"><div class="th">토픽 수 범위</div><div class="td inline"><input type="number" name="k_min" min="2" max="50" value="2"> ~ <input type="number" name="k_max" min="2" max="50" value="10"></div></div>` : ""}
    <div class="row"><div class="th">랜덤 값</div><div class="td"><label class="chk"><input type="radio" name="random" value="1"> 사용</label><label class="chk"><input type="radio" name="random" value="0" checked> 사용안함</label>
      <p class="note">사용안함이면 같은 데이터·파라미터에서 늘 같은 결과가 나옵니다.</p></div></div>
  </form><div class="actions"><span class="status" id="t-status"></span></div><button class="btn violet round block" id="apply">적용</button>`);
  const f = $("#t-form", left);
  f.addEventListener("input", (e) => {
    if (e.target.dataset.for) f[e.target.dataset.for].value = e.target.value;
    else if ($(`[data-for="${e.target.name}"]`, f)) $(`[data-for="${e.target.name}"]`, f).value = e.target.value;
  });
  f.addEventListener("change", (e) => {
    if (e.target.name !== "custom") return;
    const on = e.target.value === "1";
    TOPIC_PARAMS.forEach(([k, , , , , val]) => { if (!f[k]) return; f[k].disabled = $(`[data-for="${k}"]`, f).disabled = !on; if (!on) { f[k].value = val; $(`[data-for="${k}"]`, f).value = val; } });
  });
  return () => {
    const d = new FormData(f), o = { random: d.get("random") === "1" };
    TOPIC_PARAMS.forEach(([k]) => f[k] && (o[k] = +f[k].value));
    if (perf) { o.k_min = +d.get("k_min"); o.k_max = +d.get("k_max"); }
    return o;
  };
}

MENUS.topic.subs.perf.render = async (def, left, right) => {
  const read = topicForm(left, true);
  right.innerHTML = `<div class="viz-head"><h3>최적 토픽 결과</h3><div class="tools"><button class="btn sm gray" id="t-dl" disabled>⤓ 다운로드</button></div></div>
    <div class="seg wide" id="t-tabs"><button data-t="table">성능 계산 결과</button><button data-t="chart" class="on">시각화 결과</button></div>
    <div id="t-body"><div class="chart-empty static"><span class="ico-list">☰</span><p>토픽 성능 분석 기준을 선택하고 [적용]을 누르세요.</p></div></div>`;
  let job = null, tab = "chart";
  const draw = () => {
    if (!job) return;
    const t = job.result.topic_perf, rows = t.rows.map((r) => ({ topics: r[0], perplexity: r[1], coherence: r[2] }));
    const body = $("#t-body", right);
    if (tab === "table") return (body.innerHTML = plainTable({ ...t, columns: ["토픽 수", "Perplexity", "Coherence (UMass)"] }));
    body.innerHTML = `<div class="chart" id="t-chart"></div><p class="note">Perplexity가 낮아지다 완만해지는 지점과 Coherence가 높은 토픽 수를 함께 보고 고릅니다.</p>`;
    const c = echarts.init($("#t-chart", body)); charts.add(c); c.setOption(C.topicPerf(rows));
  };
  $$("#t-tabs button", right).forEach((b) => (b.onclick = () => { tab = b.dataset.t; $$("#t-tabs button", right).forEach((x) => x.classList.toggle("on", x === b)); draw(); }));
  $("#apply", left).onclick = () => withBusy($("#apply", left), async () => {
    const o = read();
    if (o.k_min > o.k_max) return toast("토픽 수 범위를 확인하세요", true);
    job = await runJob(`/api/datasets/${ctx.ds}/versions/${ctx.v}/topic`, { mode: "perf", ...o }, $("#t-status", left));
    $("#t-dl", right).disabled = false;
    draw();
  });
  $("#t-dl", right).onclick = () => job && downloadUrl(`/api/jobs/${job.id}/download`);
};

MENUS.topic.subs.lda.render = async (def, left, right) => {
  const read = topicForm(left, false);
  right.innerHTML = `<div class="viz-head"><h3>LDA 토픽모델링 결과</h3><div class="tools"><button class="btn sm gray" id="t-dl" disabled>⤓ 다운로드</button></div></div>
    <div class="seg wide" id="t-tabs"><button data-t="words" class="on">토픽 단어</button><button data-t="docs">토픽 문서</button><button data-t="map">LDAVis (토픽 지도)</button></div>
    <div id="t-body"><div class="chart-empty static"><span class="ico-list">☰</span><p>파라미터를 확인하고 [적용]을 누르세요.</p></div></div>`;
  let job = null, tab = "words";
  const draw = () => {
    if (!job) return;
    const r = job.result, body = $("#t-body", right);
    const tw = r.topic_words.rows, k = Math.max(...tw.map((x) => x[0]));
    if (tab === "words") {
      const n = Math.max(...tw.map((x) => x[1]));
      const cell = (t, rank) => tw.find((x) => x[0] === t && x[1] === rank);
      body.innerHTML = plainTable(r.topic_info) + `<div class="table-wrap matrix-wrap"><table class="word-table topic-table"><thead><tr><th>순위</th>${Array.from({ length: k }, (_, t) => `<th>토픽 ${t + 1}</th>`).join("")}</tr></thead>
        <tbody>${Array.from({ length: n }, (_, i) => `<tr><td class="num">${i + 1}</td>${Array.from({ length: k }, (_, t) => { const c = cell(t + 1, i + 1); return `<td>${c ? `<span class="w">${esc(c[2])}</span> <small>${c[3].toFixed(3)}</small>` : ""}</td>`; }).join("")}</tr>`).join("")}</tbody></table></div>`;
    } else if (tab === "docs") {
      const t = r.topic_docs;
      body.innerHTML = `<p class="note">문서마다 비중이 가장 큰 토픽입니다. ${t.total > t.rows.length ? `앞 ${t.rows.length}건만 표시 · 전체는 다운로드` : ""}</p>` +
        plainTable({ columns: ["번호", "토픽", "비중", "제목", "정제"], rows: t.rows });
    } else {
      const rows = r.topic_map.rows.map((x) => ({ topic: x[0], x: x[1], y: x[2], share: x[3], docs: x[4], top_words: x[5] }));
      body.innerHTML = `<div class="ldavis"><div class="chart" id="t-map"></div><div><h4 id="t-sel">토픽을 누르면 단어가 보입니다</h4><div class="chart" id="t-bar"></div></div></div>
        <p class="note">원의 크기 = 토픽 비중, 거리 = 토픽-단어 분포의 차이(Jensen-Shannon, MDS). 가까운 토픽일수록 비슷한 주제입니다.</p>`;
      const map = echarts.init($("#t-map", body)), bar = echarts.init($("#t-bar", body));
      charts.add(map); charts.add(bar);
      map.setOption(C.topicMap(rows));
      const show = (t) => {
        $("#t-sel", body).textContent = `토픽 ${t} 상위 단어`;
        bar.setOption(C.bar(tw.filter((x) => x[0] === t).slice(0, 20).map((x) => ({ name: x[2], value: x[3] })), { labels: false, valueAxis: false }), true);
      };
      map.on("click", (p) => show(p.data.topic));
      show(1);
    }
  };
  $$("#t-tabs button", right).forEach((b) => (b.onclick = () => { tab = b.dataset.t; $$("#t-tabs button", right).forEach((x) => x.classList.toggle("on", x === b)); draw(); }));
  $("#apply", left).onclick = () => withBusy($("#apply", left), async () => {
    job = await runJob(`/api/datasets/${ctx.ds}/versions/${ctx.v}/topic`, { mode: "lda", ...read() }, $("#t-status", left));
    $("#t-dl", right).disabled = false;
    draw();
  });
  $("#t-dl", right).onclick = () => job && downloadUrl(`/api/jobs/${job.id}/download`);
};

/* ── QAP 가설검정 ── */
function qapPanel(mode) {
  return async (def, left, right) => {
    const reg = mode === "reg";
    left.insertAdjacentHTML("beforeend", `<form class="form-table compact" id="q-form">
      ${[1, 2, 3].map((i) => `<div class="row"><div class="th">${reg ? (i === 1 ? "종속 매트릭스" : `독립 매트릭스 ${i - 1}`) : `매트릭스 ${i}`}${i > 2 ? " <small>선택</small>" : ""}</div>
        <div class="td"><input type="file" name="m${i}" accept=".xlsx,.xls,.csv" aria-label="매트릭스 ${i}"></div></div>`).join("")}
      ${reg ? "" : `<div class="row"><div class="th">파라미터 선택</div><div class="td">
        <label class="chk"><input type="radio" name="kind" value="pearson" checked> 피어슨 상관계수</label><label class="chk"><input type="radio" name="kind" value="jaccard"> 자카드 계수</label>
        <label class="chk"><input type="radio" name="kind" value="euclidean"> 유클리디안 거리</label><p class="note">상관성을 측정하기 위한 유사성(상이성) 지표를 선택하세요.</p></div></div>`}
      <div class="row"><div class="th">Permutation</div><div class="td inline"><input type="number" name="permutations" value="3000" min="100" max="20000" step="100"></div></div>
    </form>
    <p class="note">${reg ? "종속·독립" : "상관관계를 검증할"} 1-Mode 매트릭스 파일을 2개 이상 올려 주세요. ※ 모든 매트릭스는 동일한 단어로 구성되어야 합니다.<br>
      [매트릭스] 1-Mode 결과의 [다운로드] xlsx를 그대로 쓸 수 있습니다 (예: 기간별·채널별 데이터로 각각 만든 매트릭스).</p>
    <div class="actions"><span class="status" id="q-status"></span></div><button class="btn violet round block" id="apply">적용</button>`);
    const tabs = reg ? [["qap_params", "QAP Parameters"], ["qap_coef", "QAP Regression Coefficients"]] : [["qap_corr", "QAP Correlations"], ["qap_pvalue", "QAP P-Values"]];
    right.innerHTML = `<div class="viz-head"><h3>${esc(def.title)} 결과</h3><div class="tools"><button class="btn sm gray" id="q-dl" disabled>⤓ 다운로드</button></div></div>
      <div class="seg wide" id="q-tabs">${tabs.map(([k, n], i) => `<button data-t="${k}" class="${i ? "" : "on"}">${n}</button>`).join("")}</div>
      <div id="q-body"><div class="chart-empty static"><span class="ico-list">☰</span><p>매트릭스 파일을 올리고 [적용]을 누르세요.</p></div></div>`;
    let job = null, tab = tabs[0][0];
    const draw = () => {
      if (!job) return;
      const t = job.result[tab];
      const head = { matrix: "매트릭스", variable: "변수", coef: "회귀계수", std_coef: "표준화 계수", p_value: "유의확률(p)" };
      $("#q-body", right).innerHTML = plainTable({ ...t, columns: t.columns.map((c) => head[c] || c) }) +
        (tab === "qap_pvalue" || tab === "qap_coef" ? `<p class="note">p < 0.05 이면 우연히 나올 확률이 5% 미만이라는 뜻입니다 (Permutation 분포 기준).</p>` : "");
    };
    $$("#q-tabs button", right).forEach((b) => (b.onclick = () => { tab = b.dataset.t; $$("#q-tabs button", right).forEach((x) => x.classList.toggle("on", x === b)); draw(); }));
    $("#apply", left).onclick = () => withBusy($("#apply", left), async () => {
      const f = $("#q-form", left), fd = new FormData();
      const files = [f.m1, f.m2, f.m3].map((i) => i.files[0]).filter(Boolean);
      if (files.length < 2) return toast("매트릭스 파일을 2개 이상 올려 주세요", true);
      files.forEach((x) => fd.append("files", x));
      fd.append("permutations", f.permutations.value);
      if (!reg) fd.append("kind", new FormData(f).get("kind"));
      job = await runJob(`/api/qap/${mode}`, null, $("#q-status", left), fd);
      $("#q-dl", right).disabled = false;
      draw();
    });
    $("#q-dl", right).onclick = () => job && downloadUrl(`/api/jobs/${job.id}/download`);
  };
}
MENUS.qap.subs.corr.render = qapPanel("corr");
MENUS.qap.subs.reg.render = qapPanel("reg");

/* ── 감성분석 ── */
const SENTI_COLOR = { 긍정: "#52c2d4", 중립: "#b8b3c7", 부정: "#d9665b" };
const EMO = ["호감", "흥미", "기쁨", "거부감", "두려움", "슬픔", "놀람", "분노", "통증"];
const EMO_COLOR = { 호감: "#ff8fab", 흥미: "#f6b85a", 기쁨: "#52c2d4", 거부감: "#8c6d9e", 두려움: "#5f6caf", 슬픔: "#668cde", 놀람: "#5cae7e", 분노: "#d9665b", 통증: "#a0522d" };
const MODELS = {
  electra: { name: "KoELECTRA", textom: "Lmkor-ELECTRA 자리", range: "20건에서 최대 1,000건",
    desc: "ELECTRA 모델은 경량화된 사전 학습과 fine-tuning 기법을 통해 텍스트의 감성을 분석하는 모델입니다. 라벨을 단 데이터로 KoELECTRA(small)를 이 컴퓨터에서 미세조정합니다 (Apple GPU가 있으면 사용).",
    note: "업로드한 데이터를 학습데이터로 활용합니다. 30건 이상이면 20%를 떼어 성능을 잽니다. 처음 실행할 때 모델(약 55MB)을 내려받습니다." },
  jev: { name: "Jev", textom: "GPT-4o-mini (Beta) 자리",
    desc: "Jev(TypeSafe System One)가 문서의 문맥을 보고 긍정/중립/부정 중 하나를 고릅니다. 라벨링이 필요 없습니다." },
  bayes: { name: "Bayesian Classifier", textom: "", range: "100건에서 최대 1,000건",
    desc: "베이지안 분류기(Bayesian Classifier) 기계학습을 통해 텍스트 문서의 감성을 분류하는 방식으로 감성 분석을 진행합니다.",
    note: "업로드한 데이터를 자동으로 분할하여 80%를 학습데이터로, 20%를 테스트데이터로 활용합니다 (분류에는 전체 라벨로 다시 학습한 모델을 씁니다)." },
};

MENUS.senti.subs.doc.render = async (def, left, right) => {
  const status = await api("/api/senti/status");
  let method = "jev";
  left.insertAdjacentHTML("beforeend", `<div class="seg wide" id="sm-tabs">${Object.entries(MODELS).map(([k, m]) => `<button data-m="${k}" class="${k === method ? "on" : ""}">${m.name}</button>`).join("")}</div>
    <div id="sm-body"></div><div class="actions"><span class="status" id="s-status"></span></div><button class="btn violet round block" id="apply">적용</button>`);
  const pane = () => {
    const m = MODELS[method], body = $("#sm-body", left);
    const ready = method === "jev" ? status.jev : method === "electra" ? status.electra : true;
    body.innerHTML = `<h4 class="sub-title">문서분류 감성 분석 <small>${esc(m.textom)}</small></h4><div class="desc">${m.desc}</div>
      ${method === "jev" ? `<p class="note strong" id="est">예상 비용 계산 중…</p>` : `
      <p class="note">예시파일을 참고하여 최소 ${m.range}의 데이터를 긍정/중립/부정으로 라벨링 합니다. (감성별 학습 데이터의 비율을 비슷하게 올릴수록 정확도가 높아집니다.)</p>
      <div class="tools"><button class="btn sm" data-dl="template">⤓ 원문파일</button><button class="btn sm" data-dl="example">⤓ 예시파일</button></div>
      <div class="form-table compact"><div class="row"><div class="th">학습데이터</div><div class="td"><input type="file" id="s-file" accept=".xlsx,.xls,.csv" aria-label="학습데이터"></div></div></div>
      <p class="note">${m.note}</p>`}
      ${ready ? "" : `<p class="note err-note">${method === "jev" ? "Jev 키가 없습니다 (~/.config/jev/typesafe.env)." : "ELECTRA 를 쓰려면 터미널에서 <code>uv sync --extra electra</code> 를 실행하고 서버를 다시 켜세요 (torch 설치, 약 2GB)."}</p>`}`;
    $("#apply", left).disabled = !ready;
    $$("[data-dl]", body).forEach((b) => (b.onclick = () => downloadUrl(b.dataset.dl === "template" ? `/api/datasets/${ctx.ds}/versions/${ctx.v}/senti/template` : "/api/senti/example")));
    if (method === "jev") api(`/api/datasets/${ctx.ds}/versions/${ctx.v}/senti/estimate?kind=doc`).then((e) => {
      $("#est", body).textContent = `문서 ${e.requests.toLocaleString()}건(문서마다 앞 2,000자)이 TypeSafe API로 전송됩니다 · 입력 약 ${e.tokens.toLocaleString()} 토큰 · 예상 비용 약 $${e.usd}`;
      $("#est", body).dataset.usd = e.usd;
    });
  };
  $$("#sm-tabs button", left).forEach((b) => (b.onclick = () => { method = b.dataset.m; $$("#sm-tabs button", left).forEach((x) => x.classList.toggle("on", x === b)); pane(); }));
  pane();
  right.innerHTML = `<div class="viz-head"><h3>문서분류 감성 분석 결과</h3><div class="tools"><button class="btn sm gray" id="s-dl" disabled>⤓ 다운로드</button></div></div>
    <div class="seg wide" id="s-tabs"><button data-t="metrics">분류 성능</button><button data-t="summary">문서 감성 종합</button><button data-t="viz" class="on">시각화 결과</button><button data-t="docs">문서</button></div>
    <div id="s-body"><div class="chart-empty static"><span class="ico-list">☰</span><p>문서분류 데이터를 업로드하거나 Jev로 [적용]을 누르세요.</p></div></div>`;
  let job = null, tab = "viz";
  const draw = () => {
    if (!job) return;
    const r = job.result, body = $("#s-body", right);
    if (tab === "metrics") body.innerHTML = plainTable(r.senti_metrics);
    else if (tab === "summary") body.innerHTML = plainTable({ ...r.senti_summary, columns: ["감성", "문서 수", "비율(%)"] });
    else if (tab === "viz") {
      body.innerHTML = `<div class="chart" id="s-pie"></div>`;
      const c = echarts.init($("#s-pie", body)); charts.add(c);
      c.setOption(C.pie(r.senti_summary.rows.map((x) => ({ name: x[0], value: x[1], color: SENTI_COLOR[x[0]] }))));
    } else {
      const t = r.senti_docs, si = t.columns.indexOf("sentiment");
      body.innerHTML = `<div class="seg" id="s-filter">${["전체", "긍정", "중립", "부정"].map((k, i) => `<button data-f="${k}" class="${i ? "" : "on"}">${k}</button>`).join("")}</div><div id="s-docs"></div>
        ${t.total > t.rows.length ? `<p class="note">앞 ${t.rows.length}건만 표시합니다. 전체는 [다운로드].</p>` : ""}`;
      const ci = (c) => t.columns.indexOf(c);
      const show = (f) => ($("#s-docs", body).innerHTML = `<div class="table-wrap matrix-wrap"><table class="word-table senti-docs"><thead><tr><th>번호</th><th>감성분류</th><th>확률</th><th>원문</th></tr></thead>
        <tbody>${t.rows.filter((x) => f === "전체" || x[si] === f).map((x) => `<tr><td class="num">${x[ci("no")]}</td>
          <td><span class="senti-tag" style="background:${SENTI_COLOR[x[si]]}">${esc(x[si])}</span></td><td class="num" title="긍정 ${x[ci("p_긍정")]} · 중립 ${x[ci("p_중립")]} · 부정 ${x[ci("p_부정")]}">${fmt(x[ci("probability")])}</td>
          <td class="doc-cell"><b>${esc(x[ci("title")])}</b> ${esc(x[ci("text")])}</td></tr>`).join("")}</tbody></table></div>`);
      $$("#s-filter button", body).forEach((b) => (b.onclick = () => { $$("#s-filter button", body).forEach((x) => x.classList.toggle("on", x === b)); show(b.dataset.f); }));
      show("전체");
    }
  };
  $$("#s-tabs button", right).forEach((b) => (b.onclick = () => { tab = b.dataset.t; $$("#s-tabs button", right).forEach((x) => x.classList.toggle("on", x === b)); draw(); }));
  $("#apply", left).onclick = () => withBusy($("#apply", left), async () => {
    const fd = new FormData();
    fd.append("method", method);
    if (method === "jev") {
      const usd = $("#est", left)?.dataset.usd;
      if (!confirm(`정제 버전 ${ctx.v}의 문서를 TypeSafe(Jev) API로 보내 감성을 분류합니다.\n예상 비용 약 $${usd ?? "?"} (선불 크레딧 차감)\n\n진행할까요?`)) return;
    } else {
      const file = $("#s-file", left).files[0];
      if (!file) return toast("학습데이터 파일을 올려 주세요", true);
      fd.append("file", file);
    }
    job = await runJob(`/api/datasets/${ctx.ds}/versions/${ctx.v}/senti/doc`, null, $("#s-status", left), fd);
    $("#s-dl", right).disabled = false;
    draw();
  });
  $("#s-dl", right).onclick = () => job && downloadUrl(`/api/jobs/${job.id}/download`);
};

MENUS.senti.subs.word.render = async (def, left, right) => {
  const status = await api("/api/senti/status");
  left.insertAdjacentHTML("beforeend", `<div class="form-table compact"><div class="row"><div class="th">판정할 단어</div><div class="td inline">빈도 상위 <input type="number" id="w-top" value="300" min="10" max="2000" step="10"> 개</div></div></div>
    <p class="note strong" id="est">예상 비용 계산 중…</p>
    <p class="note">명사만 정제한 데이터는 감성어휘가 적게 잡힙니다. 데이터 전처리에서 형용사·동사를 함께 고르면 더 많이 잡힙니다.</p>
    ${status.jev ? "" : `<p class="note err-note">Jev 키가 없습니다 (~/.config/jev/typesafe.env).</p>`}
    <div class="actions"><span class="status" id="s-status"></span></div><button class="btn violet round block" id="apply" ${status.jev ? "" : "disabled"}>적용</button>`);
  const est = () => api(`/api/datasets/${ctx.ds}/versions/${ctx.v}/senti/estimate?kind=word&top=${$("#w-top", left).value}`).then((e) => {
    $("#est", left).textContent = e.requests ? `새로 판정할 단어 ${e.requests.toLocaleString()}개가 TypeSafe API로 전송됩니다 · 예상 비용 약 $${e.usd}` : "모두 판정해 둔 단어입니다 (비용 없음)";
    $("#est", left).dataset.usd = e.usd; $("#est", left).dataset.n = e.requests;
  });
  $("#w-top", left).addEventListener("change", est);
  est();
  right.innerHTML = `<div class="viz-head"><h3>감성어휘 분석 결과</h3><div class="tools"><button class="btn sm gray" id="s-dl" disabled>⤓ 다운로드</button></div></div>
    <div class="seg wide" id="s-tabs"><button data-t="summary" class="on">감성어휘 종합</button><button data-t="cloud">시각화 결과</button><button data-t="detail">세부감성 구분</button></div>
    <div id="s-body"><div class="chart-empty static"><span class="ico-list">☰</span><p>[적용]을 누르면 감성어휘를 판정합니다.</p></div></div>`;
  let job = null, tab = "summary";
  const draw = () => {
    if (!job) return;
    const r = job.result, body = $("#s-body", right), w = r.senti_words;
    if (tab === "summary") {
      body.innerHTML = plainTable(r.senti_word_info) + `<div class="chart" id="s-pie"></div>` +
        plainTable({ ...r.senti_word_summary, columns: ["감성", "긍정/부정", "단어 수", "빈도(건)", "비율(%)"] });
      const c = echarts.init($("#s-pie", body)); charts.add(c);
      c.setOption(C.pie(r.senti_word_summary.rows.filter((x) => x[3] > 0).map((x) => ({ name: x[0], value: x[3], color: EMO_COLOR[x[0]] }))));
    } else if (tab === "cloud") {
      body.innerHTML = w.rows.length ? `<div class="chart" id="s-cloud"></div><p class="note">글자 색 = 감성, 크기 = 빈도</p>` : `<p class="empty">감성어휘가 없습니다.</p>`;
      if (!w.rows.length) return;
      const ei = w.columns.indexOf("emotion"), c = echarts.init($("#s-cloud", body)); charts.add(c);
      const o = C.wordcloud(w.rows.map((x) => ({ name: x[0], value: x[1], emotion: x[ei] })), { maxSize: 70 });
      o.series[0].textStyle.color = (p) => EMO_COLOR[p.data.emotion] || "#675386";
      c.setOption(o);
    } else {
      const ei = w.columns.indexOf("emotion");
      body.innerHTML = `<div class="seg" id="e-tabs">${["전체", ...EMO].map((k, i) => `<button data-e="${k}" class="${i ? "" : "on"}">${k}</button>`).join("")}</div><div id="e-view"></div>`;
      const show = (e) => ($("#e-view", body).innerHTML = plainTable({ columns: ["감성어휘", "빈도(건)", "감성", "긍정/부정", "감성강도(0~3)", "판정 확신도", "비율(%)"],
        rows: w.rows.filter((x) => e === "전체" || x[ei] === e) }));
      $$("#e-tabs button", body).forEach((b) => (b.onclick = () => { $$("#e-tabs button", body).forEach((x) => x.classList.toggle("on", x === b)); show(b.dataset.e); }));
      show("전체");
    }
  };
  $$("#s-tabs button", right).forEach((b) => (b.onclick = () => { tab = b.dataset.t; $$("#s-tabs button", right).forEach((x) => x.classList.toggle("on", x === b)); draw(); }));
  $("#apply", left).onclick = () => withBusy($("#apply", left), async () => {
    const n = +($("#est", left).dataset.n || 0);
    if (n && !confirm(`단어 ${n.toLocaleString()}개를 TypeSafe(Jev) API로 보내 감성을 판정합니다.\n예상 비용 약 $${$("#est", left).dataset.usd} (선불 크레딧 차감)\n\n진행할까요?`)) return;
    job = await runJob(`/api/datasets/${ctx.ds}/versions/${ctx.v}/senti/word`, { top: +$("#w-top", left).value }, $("#s-status", left));
    $("#s-dl", right).disabled = false;
    est();
    draw();
  });
  $("#s-dl", right).onclick = () => job && downloadUrl(`/api/jobs/${job.id}/download`);
};
