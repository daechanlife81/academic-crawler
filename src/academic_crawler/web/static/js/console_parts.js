// 분석 콘솔 공용 부품: 단어표 · 시각화 결과(설정 포함) · 결과 탭 · 분석 상태 저장 · 분석 알고리즘 팝업
import { $, $$, api, esc, ui, layer, initChart, disposeCharts, emptyHtml, waitJob, openWin } from "./util.js";
import * as C from "./charts.js";

export const ctx = { ds: null, v: null, meta: null, ver: null, sub: null, cache: {} };
const base = (c = ctx) => `/api/datasets/${c.ds}/versions/${c.v}`;

export async function tables(kind, q = {}) {
  const qs = new URLSearchParams({ kinds: kind, ...q }).toString();
  return (ctx.cache[qs] ??= api(`${base()}/tables?${qs}`).then((r) => r[kind]));
}
export const downloadAll = (q) => `${base()}/download?${new URLSearchParams(q)}`;

/* ── 분석 상태 (정제 버전·메뉴별 마지막 선택·파라미터·결과) ── */
export const loadState = () => api(`${base()}/analysis/${ctx.sub}`).catch(() => ({}));
// to: 저장할 화면 {ds, v, sub}. await 뒤에 저장하는 곳은 기다리기 전의 ctx 복사본을 넘긴다 (기다리는 사이 다른 화면으로 옮겨도 제 화면에 남는다).
// 버퍼는 화면(URL)마다 따로 둔다: 400ms 안에 두 화면이 저장해도 서로의 패치가 섞이지 않는다
const saves = new Map();
export function saveState(patch, to = ctx) {
  const url = `${base(to)}/analysis/${to.sub}`;
  const s = saves.get(url) ?? { body: {} };
  saves.set(url, s);
  s.body = { ...s.body, ...patch };
  clearTimeout(s.timer);
  s.timer = setTimeout(() => { saves.delete(url); api(url, { method: "PUT", json: s.body }).catch(() => {}); }, 400);
}

/* ── 작업(job) 실행 ── */
export async function runJob(url, init, onMsg = () => {}) {
  const { job_id } = await api(url, init);
  return waitJob(job_id, onMsg);
}

/* ── 엑셀 내려받기 (화면의 표 그대로) ── */
export async function xlsx(name, sheets) {
  const res = await fetch("/api/xlsx", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, sheets }) });
  if (!res.ok) return ui.alert("다운로드할 수 없습니다.");
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(await res.blob()), download: `${name}.xlsx` });
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
export const fileName = (what) => `${(ctx.meta?.name || "acrawl").replace(/^"|"$/g, "")}_${what}`;

/* ── 패널 머리 · 설명 · ▸ 라벨 행 · 세그먼트 ── */
export const panelTop = (title, algo = true) => `<div class="c_top"><h3>${esc(title)}</h3>${algo ? `<a class="algo_link" data-algo><i class="fas fa-exclamation-circle"></i> 분석 알고리즘</a>` : ""}</div>`;
export const descBox = (html) => `<div class="desc_box">${html}</div>`;
export const optRow = (label, html, cls = "") => `<div class="opt_row ${cls}"><span class="opt_label"><i class="fas fa-caret-right"></i>${label}</span><div class="opt_body">${html}</div></div>`;
export const seg = (name, items, value) => `<span class="seg_t">${items.map(([v, t]) =>
  `<input type="radio" id="${name}_${v}" name="${name}" value="${v}" ${String(v) === String(value) ? "checked" : ""}><label for="${name}_${v}">${t}</label>`).join("")}</span>`;
export const emptyBox = (msg) => `<div class="c_empty">${emptyHtml(msg)}</div>`;
export const mainBtn = (label, id = "apply") => `<div class="c_btn"><button class="btn_main" id="${id}">${label}</button></div>`;
export const VIZ_BTN = `선택단어 시각화 <i class="fas fa-angle-double-right"></i>`;
export const APPLY_BTN = `<i class="fas fa-check"></i> 적용`;

/* ── 분석 알고리즘 (TEXTOM 은 설명 팝업을 띄운다) ── */
const ALGO = {
  word_freq: "단어 빈도(TF)는 정제된 전체 문서에서 단어가 나온 횟수입니다.<br>백분율(%) = 단어 빈도 ÷ 전체 단어 빈도 × 100, 누적백분율은 빈도 순으로 더한 값입니다.",
  word_ngram: "N-gram 은 정제된 문서 안에서 연속해서 나온 단어 N개의 묶음과 그 빈도입니다. Bigram(2) · Trigram(3) · Tetragram(4).",
  word_tfidf: "TF-IDF = TF × IDF<br>· TF: 전체 문서에서 단어가 나온 횟수<br>· DF: 단어가 나온 문서 수<br>· IDF = ln(N ÷ DF), N = 분석 대상 문서 수<br>모든 문서에 나오는 단어는 IDF 가 0 이 되어 TF-IDF 도 0 입니다.",
  word_series: "기간(일·주·월·년)마다 수집량 또는 단어 빈도를 셉니다.<br>선형 추세선은 최소제곱법으로 구한 y = ax + b 이고, R-제곱(R²)은 추세선이 값의 변화를 설명하는 정도(0~1)입니다.",
  matrix_mode1: "1-Mode 매트릭스는 고른 단어끼리 같은 문서에 함께 나온 문서 수(공출현 빈도)입니다.<br>상관·유클리디언·코사인·자카드 계수는 단어의 공출현 벡터끼리 비교한 값입니다.",
  matrix_mode2: "2-Mode 매트릭스는 행단어와 열단어가 같은 문서에 함께 나온 문서 수입니다. 계수는 행단어의 벡터끼리 비교합니다.",
  network_attr: "전체 네트워크 지표는 [매트릭스] 1-Mode 공출현 매트릭스로 만든 무방향 가중 네트워크에서 계산합니다 (python-igraph).",
  network_centrality: "연결정도·근접·매개·아이겐벡터·페이지 랭크 중심성과 클러스터링 계수를 계산합니다. 연결 여부는 공출현 빈도가 0 보다 큰지로 봅니다.",
  network_ego: "에고 노드와 직접 연결된 알터 노드만 남긴 네트워크입니다. Size·Ties·Pairs·Density·Broker·Ego Betweenness 는 Burt 의 에고 지표입니다.",
  network_shortest: "시작 단어에서 도착 단어까지 거치는 연결이 가장 적은 경로를 모두 찾습니다.",
  network_concor: "CONCOR 는 단어의 공출현 패턴 사이의 상관계수를 반복 계산해 ±1 로 수렴시키며 둘씩 나누는 방법입니다 (2·4·8·16 군집).",
  network_cluster: "① 루베인 : 노드를 이웃 클러스터로 옮기며 모듈성을 최대화합니다.<br>② 레이든 : 루베인을 개선해 작은 클러스터를 나눈 뒤 다시 합칩니다.<br>" +
    "③ Girvan Newman : 매개중심성이 높은 엣지부터 지우며 군집을 찾습니다.<br>④ Clauset-Newman-Moore : 모듈성을 가장 크게 하는 쪽으로 클러스터를 합칩니다.<br>*모듈성 : 클러스터 안은 촘촘하고 클러스터 사이는 연결이 적은 정도",
  topic_perf: "토픽 수를 2개부터 정한 토픽 수까지 바꿔 가며 LDA 를 학습해 Perplexity(로그 척도, 높을수록 좋음)와 Coherence(UMass, 높을수록 좋음)를 계산합니다.",
  topic_lda: "LDA(잠재 디리클레 할당)는 문서를 토픽의 혼합, 토픽을 단어의 분포로 보고 학습합니다. Alpha 는 문서의 토픽 분포, Beta 는 토픽의 단어 분포를 조정합니다.",
  qap_corr: "QAP 상관분석은 두 매트릭스의 대응 칸끼리 유사성(피어슨·자카드·유클리디안)을 구하고, 한 매트릭스의 행·열을 무작위로 섞기를 Permutation 횟수만큼 반복해 우연히 그만큼 나올 확률(P-Value)을 구합니다.",
  qap_reg: "QAP 회귀분석은 종속 매트릭스를 독립 매트릭스들로 설명하는 다중회귀입니다. 종속 매트릭스의 행·열을 섞어 회귀계수와 R² 의 유의확률을 구합니다.",
  senti_doc: "· KoELECTRA : 라벨을 단 문장으로 사전학습 모델을 미세조정해 분류합니다.<br>· Jev : 문맥을 보고 긍정/중립/부정 중 하나를 고르는 판단 모델입니다 (라벨 불필요, 외부 API).<br>· Bayesian Classifier : 단어 빈도로 각 감성에 속할 확률을 계산합니다.",
  senti_word: "정제 단어 가운데 감성어휘를 9개 세부감성(호감·흥미·기쁨·거부감·두려움·슬픔·놀람·분노·통증)으로 판정하고 출현 빈도를 셉니다. 판정은 Jev 로 하고 결과를 저장해 다시 씁니다.",
};
document.addEventListener("click", (e) => {
  if (!e.target.closest("[data-algo]")) return;
  layer({ title: "분석 알고리즘", white: true, html: `<div class="algo_text">${ALGO[ctx.sub] || "-"}</div>`, buttons: [{ label: "닫기", cls: "grey" }] });
});

/* ── 단어표: 상위 N 선택 · N개 선택 / 총 N 개 · 선택/전체 다운로드 · 100행씩 스크롤 ── */
const HEAD = { word: "단어", freq: "빈도(건)", percent: "백분율(%)", cum_percent: "누적백분율(%)", tfidf: "TF-IDF", df: "DF", idf: "IDF" };
const num = (v) => (typeof v === "number" ? (Number.isInteger(v) ? String(v) : v.toFixed(3)) : esc(v));

export function wordTable(el, t, { onChange, ngram = false, dl, name = "단어", evidence = false } = {}) {
  const cols = ngram ? [...t.rows[0]?.[0]?.split(" ").map((_, i) => `단어${i + 1}`) ?? ["단어"], "빈도(건)"] : t.columns.map((c) => HEAD[c] || c);
  const cells = (r) => (ngram ? [...String(r[0]).split(" "), r[1]] : r);
  const evidenceAt = { ds: ctx.ds, v: ctx.v };
  const picked = new Set();
  let shown = 0;
  el.innerHTML = `<div class="wt_top">상위 <select class="top_n" aria-label="상위 단어 수">${[20, 50, 75, 100].map((n) => `<option value="${n}">${n}개</option>`).join("")}</select> 단어
      <button class="btn violet sm" data-top>선택</button></div>
    <div class="wt_count"><span><b class="n_sel">0</b>개${ngram ? "" : " 선택"} / 총 <b>${t.total}</b> 개${ngram ? ' <em class="guide inline">※전체 다운로드는 최대 20만 건까지 가능합니다.</em>' : ""}</span>
      <span class="wt_dl"><button data-dl-sel><i class="fas fa-file-excel"></i> 선택 다운로드</button><button data-dl-all><i class="fas fa-file-excel"></i> 전체 다운로드</button></span></div>
    <div class="wt_scroll"><table class="word_tbl ${ngram ? "ngram" : ""}"><thead><tr><th class="ck"><input type="checkbox" class="ck_all" aria-label="상위 100개 선택"></th>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}${evidence ? "<th>근거</th>" : ""}</tr></thead>
      <tbody></tbody></table><div class="wt_more"></div></div>`;
  const body = $("tbody", el);
  const more = () => {
    const next = t.rows.slice(shown, shown + 100);
    body.insertAdjacentHTML("beforeend", next.map((r, k) => { const i = shown + k; return `<tr><td class="ck"><input type="checkbox" data-i="${i}" ${picked.has(i) ? "checked" : ""} aria-label="${esc(r[0])} 선택"></td>
      ${cells(r).map((v, j) => `<td class="${!ngram && j === 0 ? "w" : ""}">${num(v)}</td>`).join("")}${evidence ? `<td><button class="btn light_grey sm" data-word-evidence="${i}">원문</button></td>` : ""}</tr>`; }).join(""));
    shown += next.length;
  };
  if (!t.rows.length) body.innerHTML = `<tr><td colspan="${cols.length + 1 + Number(evidence)}" class="no_list">데이터가 없습니다.</td></tr>`;
  else more();
  new IntersectionObserver((es) => es[0].isIntersecting && shown < t.rows.length && more(), { root: $(".wt_scroll", el) }).observe($(".wt_more", el));
  const changed = () => {
    $(".n_sel", el).textContent = picked.size;
    $$("tbody input[data-i]", el).forEach((b) => (b.checked = picked.has(+b.dataset.i)));
    onChange?.(api_.selected());
  };
  body.addEventListener("click", (e) => { const b = e.target.closest("[data-word-evidence]"); if (b) openWin("research", { ...evidenceAt, word: String(t.rows[+b.dataset.wordEvidence][0]) }, "research"); });
  body.addEventListener("change", (e) => { const i = +e.target.dataset.i; if (e.target.checked) picked.add(i); else picked.delete(i); changed(); });
  $(".ck_all", el).onchange = (e) => { picked.clear(); if (e.target.checked) for (let i = 0; i < Math.min(100, t.rows.length); i++) picked.add(i); changed(); };
  $("[data-top]", el).onclick = () => { picked.clear(); for (let i = 0; i < Math.min(+$(".top_n", el).value, t.rows.length); i++) picked.add(i); changed(); };
  $("[data-dl-sel]", el).onclick = () => {
    const rows = api_.selected();
    if (!rows.length) return ui.alert("다운로드할 단어를 선택해주세요.");
    xlsx(fileName(`${name}_선택`), [{ name, columns: cols, rows: rows.map(cells) }]);
  };
  $("[data-dl-all]", el).onclick = () => (dl ? (location.href = dl) : xlsx(fileName(name), [{ name, columns: cols, rows: t.rows.map(cells) }]));
  const api_ = {
    rows: t.rows,
    selected: () => [...picked].sort((a, b) => a - b).map((i) => t.rows[i]),
    selectTop(n) { picked.clear(); for (let i = 0; i < Math.min(n, t.rows.length); i++) picked.add(i); changed(); },
    markWords(words) { const set = new Set(words.map(String)); picked.clear(); t.rows.forEach((r, i) => set.has(String(r[0])) && picked.add(i)); changed(); },
    clear() { picked.clear(); changed(); },
  };
  return api_;
}

/* ── 시각화 결과 + 시각화 설정 (TEXTOM 선택지) ── */
export const VIZ_NAME = { wordcloud: "워드클라우드", bubble: "버블차트", bar: "막대그래프", ngramnet: "N-gram 네트워크", network: "네트워크" };
const DEFAULTS = {
  wordcloud: { mode: "shape", shape: "circle", width: "", height: "", font: "기본", maxSize: 70, minSize: 15, weight: 2, colors: [...C.WC_PRESETS[0]] },
  bubble: { shape: "fill", color: "#675386", fontSize: 14 },
  bar: { horizontal: false, order: "desc", radius: "round", thickness: 2, gradient: ["#8f7cda", "#52c2d4"], legend: "bottom" },
  ngramnet: { nodeColor: "#ff8fab", nodeShape: "circle", nodeSize: 2, edgeColor: "#999999", arrow: 2, fontSize: 14 },
  network: { nodeColor: "#8f7cda", nodeShape: "circle", nodeSize: 2, edgeColor: "#999999", fontSize: 14 },
};
const opts = (pairs, v) => pairs.map(([k, t]) => `<option value="${k}" ${String(k) === String(v) ? "selected" : ""}>${t}</option>`).join("");
const steps = (k, v) => `<span class="steps">${[1, 2, 3].map((n) => `<button type="button" data-k="${k}" data-v="${n}" class="${+v === n ? "on" : ""}">${n}</button>`).join("")}</span>`;

function settingsHtml(type, s) {
  if (type === "wordcloud") return [
    optRow("모양 선택", `${seg("wc_mode", [["shape", "모양 선택"], ["image", "직접 입력"]], s.mode)}
      <select data-k="shape" ${s.mode === "image" ? "hidden" : ""}>${opts(Object.entries(C.WC_SHAPES), s.shape)}</select>`),
    s.mode === "image" ? optRow("클라우드 모양 변경", `<span class="guide">틀이 되는 이미지를 업로드하여 특정 모양으로 시각화를 생성할 수 있습니다.<br>
      샘플이미지를 참고하여 원하는 모양의 이미지(jpg, png)를 업로드해 보세요.</span>
      <span class="file_input_route"><input type="text" readonly value="${esc(s.imageName || "")}" placeholder="이미지 파일을 업로드해 보세요." aria-label="이미지 파일">
        <label title="이미지 선택"><i class="fas fa-file-image"></i><input type="file" accept=".jpg,.jpeg,.png" data-mask></label></span>`) : "",
    s.mode === "image" ? optRow("윤곽선 선택", `<select data-k="outline">${opts([["", "없음"], ["1", "있음"]], s.outline || "")}</select>`) : "",
    optRow("크기 선택", `<select data-k="width" aria-label="가로">${opts([["", "기본"], ["100px", "100px"], ["200px", "200px"], ["300px", "300px"]], s.width)}</select>
      <select data-k="height" aria-label="세로">${opts([["", "기본"], ["100px", "100px"], ["200px", "200px"], ["300px", "300px"]], s.height)}</select>`),
    optRow("글꼴 옵션", `<span class="sub_opt">A 글꼴 <select data-k="font">${opts(Object.keys(C.WC_FONTS).map((f) => [f, f]), s.font)}</select></span>
      <span class="sub_opt">크기 최대 <select data-k="maxSize">${opts([70, 50, 30, 20].map((n) => [n, `${n}px`]), s.maxSize)}</select>
        최소 <select data-k="minSize">${opts([15, 25, 45, 65].map((n) => [n, `${n}px`]), s.minSize)}</select></span>
      <span class="sub_opt">굵기 ${steps("weight", s.weight)}</span>`),
    optRow("색상선택", `${["상", "중", "하"].map((t, i) => `<label class="color_in">${t} <input type="color" data-color="${i}" value="${s.colors[i]}"></label>`).join("")}
      <span class="presets">${C.WC_PRESETS.map((p, i) => `<button type="button" data-preset="${i}" title="색 조합 ${i + 1}">${p.map((c) => `<i style="background:${c}"></i>`).join("")}</button>`).join("")}</span>`),
  ].join("");
  if (type === "bubble") return [
    optRow("모양", `<select data-k="shape">${opts([["fill", "●"], ["empty", "○"], ["3d", "3D"]], s.shape)}</select>`),
    optRow("색상", `<input type="color" data-k="color" value="${s.color}">`),
    optRow("글자", `<select data-k="fontSize">${opts([14, 18, 22].map((n) => [n, n]), s.fontSize)}</select>`),
  ].join("");
  if (type === "bar") return [
    optRow("방향 선택", seg("bar_dir", [["v", "세로"], ["h", "가로"]], s.horizontal ? "h" : "v")),
    optRow("정렬 순서", `<select data-k="order">${opts([["desc", "내림차순"], ["asc", "오름차순"]], s.order)}</select>`),
    optRow("바 형태", `<select data-k="radius">${opts([["round", "라운드"], ["square", "스퀘어"]], s.radius)}</select> 굵기 ${steps("thickness", s.thickness)}`),
    optRow("바 색상", `<input type="color" data-grad="0" value="${s.gradient[0]}"> <input type="color" data-grad="1" value="${s.gradient[1]}">`),
    optRow("범례 위치", `<select data-k="legend">${opts([["bottom", "아래쪽"], ["top", "위쪽"]], s.legend)}</select>`),
  ].join("");
  return [
    optRow("노드 설정", `색상 <input type="color" data-k="nodeColor" value="${s.nodeColor}">
      모양 <select data-k="nodeShape">${opts([["circle", "●"], ["emptyCircle", "○"], ["rect", "■"], ["emptyRect", "□"]], s.nodeShape)}</select>
      크기 ${steps("nodeSize", s.nodeSize)}`),
    optRow("엣지 설정", `색상 <input type="color" data-k="edgeColor" value="${s.edgeColor}">${type === "ngramnet" ? ` 화살표 ${steps("arrow", s.arrow)}` : ""}`),
    optRow("글자 설정", `크기 <select data-k="fontSize">${opts([14, 18, 22].map((n) => [n, n]), s.fontSize)}</select>`),
  ].join("");
}

export function vizPanel(right, types, { title = "시각화 결과", empty = "왼쪽 리스트에서 시각화 할 단어를 선택해주세요.", saved = {}, onSave } = {}) {
  let type = types.includes(saved.type) ? saved.type : types[0], data = null, chart = null;
  const S = Object.fromEntries(types.map((k) => [k, { ...DEFAULTS[k], ...(saved.type === k ? saved.settings : {}) }]));
  right.innerHTML = `${panelTop(title, false).replace("</div>", `<span class="right"><button class="btn light_grey sm" data-big disabled><i class="fas fa-search-plus"></i> 크게보기</button>
      <button class="btn light_grey sm" data-png disabled><i class="fas fa-download"></i> 다운로드</button></span></div>`)}
    <div class="c_rbody">${types.length > 1 ? `<div class="r_tabs">${types.map((k) => `<button data-t="${k}" class="${k === type ? "on" : ""}">${VIZ_NAME[k]}</button>`).join("")}</div>` : ""}
    <div class="chart_box"><div class="chart"></div>${emptyBox(empty).replace("c_empty", "c_empty chart_empty")}</div>
    <div class="viz_set"><h4>시각화 설정 <button class="btn_icon" data-reset title="기본값으로"><i class="fas fa-redo"></i></button></h4><div class="set_body"></div></div></div>`;
  const box = $(".chart", right), emptyEl = $(".chart_empty", right);
  const option = (s = S[type], big = false) => {
    const d = data;
    const ss = { ...s, ...(big ? { maxSize: s.maxSize * 1.4 } : {}) };
    if (type === "wordcloud") return C.wordcloud(d, { ...ss, width: s.width || "96%", height: s.height || "96%" });
    if (type === "bubble") return C.bubble(d, ss);
    if (type === "bar") return C.bar(d.slice(0, 50), ss);
    if (type === "ngramnet") return C.network(C.ngramGraph(d), { ...ss, minEdge: 0 });
    return C.network(d, { ...ss, minEdge: d.links ? C.edgeThreshold(d.links, 1e9) : 0 });
  };
  const draw = () => {
    if (!data) return;
    emptyEl.hidden = true;
    chart ??= initChart(box);
    chart.setOption(option(), true);
    $$("[data-big], [data-png]", right).forEach((b) => (b.disabled = false));
  };
  const save = () => onSave?.({ type, settings: Object.fromEntries(Object.entries(S[type]).filter(([k]) => k !== "maskImage")) });
  const drawSettings = () => ($(".set_body", right).innerHTML = settingsHtml(type, S[type]));
  const set = (k, v) => { S[type][k] = v; draw(); save(); };
  const sb = $(".set_body", right);
  sb.addEventListener("change", (e) => {
    const t = e.target, s = S[type];
    if (t.name === "wc_mode") { s.mode = t.value; drawSettings(); if (t.value === "shape") { delete s.maskImage; draw(); } return save(); }
    if (t.name === "bar_dir") return set("horizontal", t.value === "h");
    if (t.dataset.color !== undefined) { s.colors[+t.dataset.color] = t.value; return set("colors", [...s.colors]); }
    if (t.dataset.grad !== undefined) { s.gradient[+t.dataset.grad] = t.value; return set("gradient", [...s.gradient]); }
    if (t.dataset.mask !== undefined) {
      const f = t.files[0];
      if (!f || !/\.(jpe?g|png)$/i.test(f.name)) return ui.alert("JPG 또는 PNG 파일을 업로드해주세요.");
      const img = new Image();
      img.onload = () => { s.maskImage = img; s.imageName = f.name; drawSettings(); draw(); };
      img.src = URL.createObjectURL(f);
      return;
    }
    if (t.dataset.k) {
      const k = t.dataset.k, v = ["maxSize", "minSize", "fontSize"].includes(k) ? +t.value : t.value;
      if (k === "maxSize" && v <= s.minSize) { t.value = s.maxSize; return ui.alert("최소값보다 크게 설정하세요."); }
      if (k === "minSize" && v >= s.maxSize) { t.value = s.minSize; return ui.alert("최대값보다 작게 설정하세요."); }
      set(k, v);
    }
  });
  sb.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.preset !== undefined) { S[type].colors = [...C.WC_PRESETS[+b.dataset.preset]]; drawSettings(); draw(); return save(); }
    if (b.dataset.k) { S[type][b.dataset.k] = +b.dataset.v; drawSettings(); draw(); save(); }
  });
  $("[data-reset]", right).onclick = () => { S[type] = { ...DEFAULTS[type] }; drawSettings(); draw(); save(); };
  $$(".r_tabs button", right).forEach((b) => (b.onclick = () => {
    type = b.dataset.t;
    $$(".r_tabs button", right).forEach((x) => x.classList.toggle("on", x === b));
    drawSettings(); draw(); save();
  }));
  $("[data-png]", right).onclick = () => chart && Object.assign(document.createElement("a"), { href: chart.getDataURL({ type: "png", pixelRatio: 2, backgroundColor: "#fff" }), download: `${fileName(VIZ_NAME[type])}.png` }).click();
  $("[data-big]", right).onclick = () => {
    if (!chart) return;
    const l = layer({ title: VIZ_NAME[type], wide: true, white: true, html: `<div class="big_tools"><button class="btn light_grey sm" data-big-png><i class="fas fa-download"></i> 다운로드</button></div><div class="chart big"></div>`,
      onClose: () => disposeCharts(l.body) });
    const big = initChart($(".chart", l.body));
    big.setOption(option(S[type], true), true);
    $("[data-big-png]", l.body).onclick = () => Object.assign(document.createElement("a"), { href: big.getDataURL({ type: "png", pixelRatio: 2, backgroundColor: "#fff" }), download: `${fileName(VIZ_NAME[type])}.png` }).click();
  };
  drawSettings();
  return {
    show(d) { data = d; draw(); },
    empty(msg) { data = null; chart?.clear(); emptyEl.hidden = false; $("p", emptyEl).textContent = msg; $$("[data-big], [data-png]", right).forEach((b) => (b.disabled = true)); },
    get type() { return type; },
  };
}

/* ── 결과 탭 (표·차트 결과): 탭은 처음부터 보이고 첫 탭이 활성, 다운로드는 탭 안 ── */
export function resultPanel(right, { title, tabs, empty, headTools = "" }) {
  right.innerHTML = `${panelTop(title, false).replace("</div>", `${headTools ? `<span class="right">${headTools}</span>` : ""}</div>`)}
    <div class="c_rbody"><div class="r_tabs" ${tabs.length > 1 ? "" : "hidden"}>${tabs.map(([k, n], i) => `<button data-t="${k}" class="${i ? "" : "on"}">${n}</button>`).join("")}</div>
    <div class="r_body">${emptyBox(empty)}</div></div>`;
  let tab = tabs[0][0], render = null;
  const body = () => { const b = $(".r_body", right); disposeCharts(b); return b; };  // 결과 영역을 다시 그리기 전에 들어 있던 차트를 버린다
  const open = () => { if (render) render(tab, body()); };
  $$(".r_tabs button", right).forEach((b) => (b.onclick = () => { tab = b.dataset.t; $$(".r_tabs button", right).forEach((x) => x.classList.toggle("on", x === b)); open(); }));
  return {
    show(fn) { render = fn; open(); },
    empty(msg) { render = null; body().innerHTML = emptyBox(msg); },
    loading(msg = "분석중입니다.") { body().innerHTML = `<div class="c_empty"><div class="loading_area"><span class="spin"></span><p>${esc(msg)}</p></div></div>`; },
    select(k) { $(`.r_tabs button[data-t="${k}"]`, right)?.click(); },
    hideTab(k, hidden) { const b = $(`.r_tabs button[data-t="${k}"]`, right); if (b) b.hidden = hidden; },
    get tab() { return tab; },
  };
}

// 결과 탭 안의 표 + 다운로드 버튼. cell(v, j) 로 칸 표시를 바꾼다 (기본: 소수 3자리)
export function tableView(t, { name, head = {}, cls = "", cell = num, dl = true } = {}) {
  const cols = t.columns.map((c) => head[c] ?? c);
  const html = `${dl ? `<div class="tab_tools"><button class="btn light_grey sm" data-tdl><i class="fas fa-download"></i> 다운로드</button></div>` : ""}
    <div class="r_scroll"><table class="tbl01 r_tbl ${cls}"><thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
      <tbody>${t.rows.map((r) => `<tr>${r.map((v, j) => `<td>${cell(v, j)}</td>`).join("")}</tr>`).join("") || `<tr><td colspan="${cols.length}" class="no_list">결과가 없습니다.</td></tr>`}</tbody></table></div>`;
  return { html, bind: (el) => { const b = $("[data-tdl]", el); if (b) b.onclick = () => xlsx(fileName(name), [{ name, columns: cols, rows: t.rows }]); } };
}

// 결과 탭 안의 차트 (크게보기 · 다운로드 포함)
export function chartView(el, option, name, settings = "") {
  disposeCharts(el);  // 설정을 바꿀 때마다 같은 자리에 다시 그린다
  el.innerHTML = `<div class="tab_tools"><button class="btn light_grey sm" data-cbig><i class="fas fa-search-plus"></i> 크게보기</button>
      <button class="btn light_grey sm" data-cpng><i class="fas fa-download"></i> 다운로드</button></div><div class="chart"></div>${settings}`;
  const c = initChart($(".chart", el));
  c.setOption(option, true);
  $("[data-cpng]", el).onclick = () => Object.assign(document.createElement("a"), { href: c.getDataURL({ type: "png", pixelRatio: 2, backgroundColor: "#fff" }), download: `${fileName(name)}.png` }).click();
  $("[data-cbig]", el).onclick = () => {
    const l = layer({ title: name, wide: true, white: true, html: `<div class="chart big"></div>`, onClose: () => disposeCharts(l.body) });
    initChart($(".chart", l.body)).setOption(option, true);
  };
  return c;
}
