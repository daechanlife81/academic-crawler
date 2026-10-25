// 콘솔 · 매트릭스(1-Mode · 2-Mode) · 네트워크 분석(6종). 네트워크는 매트릭스 1-Mode 에서 고른 단어로 계산한다.
import { $, $$, api, esc, ui, loadingHtml } from "./util.js";
import * as C from "./charts.js";
import { ctx, tables, downloadAll, saveState, panelTop, descBox, optRow, seg, APPLY_BTN, wordTable, resultPanel, tableView, chartView, xlsx, fileName } from "./console_parts.js";

const base = () => `/api/datasets/${ctx.ds}/versions/${ctx.v}`;
const MATRIX_DESC = {
  mode1: "행과 열이 같은 단어로 이루어진 공출현(Co-occurrence) 매트릭스를 생성합니다.<br>1-mode 매트릭스는 주로 단어 간의 관계를 분석하는 경우 활용합니다.<br><span class=\"guide\">※ 2개~200개 사이의 단어를 선택할 수 있습니다.</span>",
  mode2: "행과 열이 다른 단어로 이루어진 공출현(Co-occurrence) 매트릭스를 생성합니다.<br>2-mode 매트릭스는 주로 단어와 범주 간의 관계를 분석하는 경우 활용합니다.<br><span class=\"guide\">※ 열단어·행단어를 각각 2개~200개 사이로 선택할 수 있습니다.</span>",
};
const COEF = [["pearson", "상관 계수"], ["euclidean", "유클리디언 계수"], ["cosine", "코사인 계수"], ["jaccard", "자카드 계수"]];
const MATRIX_TABS = [["matrix", "매트릭스"], ["edge", "엣지리스트"], ...COEF];
const freqRows = async () => { const t = await tables("freq"); return { ...t, columns: ["word", "freq", "percent", "cum_percent"], rows: t.rows.map((r) => r.slice(0, 4)) }; };

// 단어 파일 (첫 열) → 단어 목록
async function readWordFile(file) {
  const fd = new FormData();
  fd.append("file", file);
  return (await api("/api/wordfile", { method: "POST", body: fd })).words;
}
// 결과 탭 하나를 표로 그린다. 다운로드는 패널 머리의 버튼 하나 (TEXTOM: 선택한 분석 방법의 결과를 xlsx 로)
function matrixResult(right, m, q, mode2) {
  const res = resultPanel(right, { title: "매트릭스 결과", tabs: MATRIX_TABS, empty: "왼쪽 리스트에서 분석할 단어를 선택해주세요.",
    headTools: `<button class="btn light_grey sm" id="m_dl" ${m ? "" : "disabled"}><i class="fas fa-download"></i> 다운로드</button>` });
  if (!m) return res;
  const edges = mode2
    ? m.rows.flatMap((r) => r.slice(1).map((v, j) => [String(r[0]), m.columns[j + 1], +v])).filter((x) => x[2] > 0)
    : C.matrixGraph(m).links.map((l) => [l.source, l.target, l.value]);
  edges.sort((a, b) => b[2] - a[2]);
  let current = null;
  res.show(async (tab, body) => {
    let t;
    if (tab === "matrix") t = { columns: ["", ...m.columns.slice(1)], rows: m.rows };
    else if (tab === "edge") t = { columns: ["Word1", "Word2", "Weight(TF)"], rows: edges };
    else {
      body.innerHTML = loadingHtml("계산 중입니다.");
      const c = await tables(mode2 ? "similarity2" : "similarity", { ...q, coef: tab });
      if (res.tab !== tab) return;  // 기다리는 사이 다른 탭으로 옮겼다: 늦은 응답으로 표·다운로드를 덮지 않는다
      t = { columns: ["", ...c.columns.slice(1)], rows: c.rows };
    }
    const name = MATRIX_TABS.find(([k]) => k === tab)[1];
    current = { name, ...t };
    const view = tableView(t, { name, cls: tab === "edge" ? "" : "matrix_tbl", cell: (v) => esc(v), dl: false });
    body.innerHTML = view.html;
  });
  $("#m_dl", right).onclick = () => current && xlsx(fileName(current.name), [{ name: current.name, columns: current.columns, rows: current.rows }]);
  return res;
}

// 파일로 올린 단어 가운데 데이터에 있는 단어 (TEXTOM: 번호 · 단어 · 빈도(건))
function appliedWords(el, words, t) {
  const freq = new Map(t.rows.map((r) => [String(r[0]), r[1]]));
  const rows = words.filter((w) => freq.has(w)).map((w, i) => [i + 1, w, freq.get(w)]);
  el.innerHTML = rows.length ? `<div class="tab_tools tline"><span class="guide">전체 단어 중, 분석 적용된 단어의 데이터를 확인할 수 있습니다</span>
      <button class="btn light_grey sm" data-adl><i class="fas fa-file-download"></i> 다운로드</button></div>
    <div class="r_scroll n_words"><table class="tbl01 r_tbl"><thead><tr><th>번호</th><th>단어</th><th>빈도(건)</th></tr></thead>
      <tbody>${rows.map((r) => `<tr><td>${r[0]}</td><td>${esc(r[1])}</td><td>${r[2]}</td></tr>`).join("")}</tbody></table></div>` : "";
  $("[data-adl]", el)?.addEventListener("click", () => xlsx(fileName("분석단어"), [{ name: "분석단어", columns: ["번호", "단어", "빈도(건)"], rows }]));
  return rows.map((r) => r[1]);
}
const fileRow = (label, which, ex) => `<div class="file_row">${label ? `<span class="file_lab">${label}</span>` : ""}<span class="file_input_route">
    <input type="text" readonly placeholder="단어 파일을 업로드 해주세요." aria-label="${label || "단어"} 파일">
    <label title="파일 선택"><i class="fas fa-file-upload"></i><input type="file" accept=".xlsx,.xls,.csv" data-which="${which}"></label></span>
  ${ex ? `<a class="btn light_grey sm" href="/api/wordfile-example"><i class="fas fa-download"></i> 예시파일</a>` : ""}</div>`;

async function mode1Page(left, right, saved) {
  const p = { src: "pick", words: [], ...(saved.params || {}) };
  left.innerHTML = `${panelTop("매트릭스(Matrix Word)")}${descBox(MATRIX_DESC.mode1)}
    ${optRow("단어선택", seg("m_src", [["pick", '<i class="far fa-window-restore"></i> 단어 선택하기'], ["file", '<i class="far fa-file-alt"></i> 파일 업로드']], p.src))}
    <div id="m_file" ${p.src === "file" ? "" : "hidden"}>${fileRow("", "words", true)}<div id="m_applied"></div></div>
    <div class="wt" id="wt" ${p.src === "file" ? "hidden" : ""}>${loadingHtml()}</div>
    <div class="c_btn"><button class="btn_main" id="apply">${APPLY_BTN}</button></div>`;
  const t = await freqRows();
  let fileWords = p.src === "file" ? appliedWords($("#m_applied", left), p.words, t) : [];
  matrixResult(right, null);
  const wt = wordTable($("#wt", left), t, { name: "단어", dl: downloadAll({ kinds: "freq" }) });
  if (p.src === "pick" && p.words.length) wt.markWords(p.words);
  $$("input[name=m_src]", left).forEach((r) => (r.onchange = () => { p.src = r.value; $("#m_file", left).hidden = p.src !== "file"; $("#wt", left).hidden = p.src === "file"; }));
  $("#m_file input[type=file]", left).onchange = async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    $("#m_file input[type=text]", left).value = f.name;
    fileWords = appliedWords($("#m_applied", left), await readWordFile(f).catch((err) => (ui.alert(err.message), [])), t);
  };
  const run = async (words) => {
    right.querySelector(".r_body") && (right.querySelector(".r_body").innerHTML = loadingHtml("분석중입니다."));
    const m = await tables("matrix", { words: words.join(",") });
    matrixResult(right, m, { words: words.join(",") });
  };
  $("#apply", left).onclick = async () => {
    const words = p.src === "file" ? fileWords : wt.selected().map((r) => String(r[0]));
    if (words.length < 2 || words.length > 200) return ui.alert("2개~200개 사이의 단어를 선택해주세요.");
    p.words = words;
    saveState({ params: p, words });
    await run(words);
  };
  if (p.words.length) await run(p.words);
}

async function mode2Page(left, right, saved) {
  const p = { src: "pick", cols: [], rows: [], ...(saved.params || {}) };
  left.innerHTML = `${panelTop("매트릭스(Matrix Word)")}${descBox(MATRIX_DESC.mode2)}
    ${optRow("단어선택", seg("m_src", [["pick", '<i class="far fa-window-restore"></i> 단어 선택하기'], ["file", '<i class="far fa-file-alt"></i> 파일 업로드']], p.src))}
    <div id="m_file" ${p.src === "file" ? "" : "hidden"}>${fileRow("열단어", "cols", true)}${fileRow("행단어", "rows", false)}<div id="m_applied"></div></div>
    <div id="m_pick" ${p.src === "file" ? "hidden" : ""}><p class="guide m2_guide">※ 열단어, 행단어 모두 선택 완료 후 적용 버튼을 클릭하여 매트릭스 결과를 확인해 주세요.</p>
      <div class="matrix_tab" id="m2_tabs"><button data-w="cols" class="on">열단어</button><button data-w="rows">행단어</button></div>
      <div class="matrix_box"><div id="box_cols"><div class="wt" id="wt_cols">${loadingHtml()}</div><div class="c_btn small"><button class="btn grey" data-done="cols"><i class="fas fa-check"></i> 열단어 선택 완료</button></div></div>
        <div id="box_rows" hidden><div class="wt" id="wt_rows"></div><div class="c_btn small"><button class="btn grey" data-done="rows"><i class="fas fa-check"></i> 행단어 선택 완료</button></div></div></div></div>
    <div class="c_btn"><button class="btn_main" id="apply">${APPLY_BTN}</button></div>`;
  const t = await freqRows();
  const fileW = { cols: [], rows: [] };
  const applied = () => {  // 파일 단어 표는 열단어 다음 행단어
    const all = appliedWords($("#m_applied", left), [...fileW.cols, ...fileW.rows], t), have = new Set(all);
    fileW.cols = fileW.cols.filter((w) => have.has(w)); fileW.rows = fileW.rows.filter((w) => have.has(w));
  };
  // 열단어와 행단어는 서로 겹치지 않게: 한쪽에서 고른 단어는 다른 쪽에서 막는다
  const lock = () => ["cols", "rows"].forEach((k) => {
    const other = new Set(wts[k === "cols" ? "rows" : "cols"].selected().map((r) => String(r[0])));
    $$(`#wt_${k} tbody input[data-i]`, left).forEach((b) => { b.disabled = other.has(String(t.rows[+b.dataset.i][0])); });
  });
  const wts = {};
  wts.cols = wordTable($("#wt_cols", left), t, { name: "열단어", onChange: () => lock() });
  wts.rows = wordTable($("#wt_rows", left), t, { name: "행단어", onChange: () => lock() });
  if (p.src === "pick") { wts.cols.markWords(p.cols); wts.rows.markWords(p.rows); }
  else { Object.assign(fileW, { cols: [...p.cols], rows: [...p.rows] }); applied(); }  // 파일로 올린 단어도 1-Mode 처럼 다시 연다
  const showSide = (w) => {
    $$("#m2_tabs button", left).forEach((x) => x.classList.toggle("on", x.dataset.w === w));
    $("#box_cols", left).hidden = w !== "cols"; $("#box_rows", left).hidden = w !== "rows";
    lock();
  };
  $$("#m2_tabs button", left).forEach((b) => (b.onclick = () => showSide(b.dataset.w)));
  // [열단어/행단어 선택 완료]: 고른 단어를 저장하고 다른 쪽 탭으로 넘어간다
  $$("[data-done]", left).forEach((b) => (b.onclick = () => {
    const k = b.dataset.done, words = wts[k].selected().map((r) => String(r[0]));
    if (words.length < 2 || words.length > 200) return ui.alert("2개~200개 사이의 단어를 선택해주세요.");
    p[k] = words;
    saveState({ params: p });
    if (k === "cols") showSide("rows");
  }));
  $$("input[name=m_src]", left).forEach((r) => (r.onchange = () => { p.src = r.value; $("#m_file", left).hidden = p.src !== "file"; $("#m_pick", left).hidden = p.src === "file"; }));
  $$("#m_file input[type=file]", left).forEach((inp) => (inp.onchange = async () => {
    const f = inp.files[0];
    if (!f) return;
    inp.closest(".file_input_route").querySelector("input[type=text]").value = f.name;
    fileW[inp.dataset.which] = await readWordFile(f).catch((err) => (ui.alert(err.message), []));
    applied();
  }));
  matrixResult(right, null, null, true);
  const run = async () => {
    const q = { rows: p.rows.join(","), cols: p.cols.join(",") };
    const m = await tables("matrix2", q);
    matrixResult(right, m, q, true);
  };
  $("#apply", left).onclick = async () => {
    const cols = p.src === "file" ? fileW.cols : wts.cols.selected().map((r) => String(r[0]));
    const rows = p.src === "file" ? fileW.rows : wts.rows.selected().map((r) => String(r[0]));
    if (!cols.length || !rows.length) return ui.alert("※ 열단어, 행단어 모두 선택 완료 후 적용 버튼을 클릭하여 매트릭스 결과를 확인해 주세요.");
    if (cols.length > 200 || rows.length > 200) return ui.alert("열단어·행단어는 각각 200개까지 선택할 수 있습니다.");
    Object.assign(p, { cols, rows });
    saveState({ params: p });
    await run();
  };
  if (p.cols.length && p.rows.length) await run();
}

export const matrixPages = { mode1: mode1Page, mode2: mode2Page };

/* ── 네트워크 분석 ── */
const NET_NOTE = '<span class="guide">※ 네트워크 분석은 [매트릭스] 1-Mode 선택 단어를 중심으로 산출됩니다.</span>';
const NET = {
  attr: { title: "전체 네트워크", desc: "네트워크 전체에 대한 구조적 기술 통계량을 분석합니다. 네트워크 노드 간의 상호연결성을 통해 관련 지수를 측정합니다." },
  centrality: { title: "중심성", desc: "네트워크에서 특정 단어(노드)의 상대적 중요성을 수치화한 값입니다. 중심성 분석을 통해 구조적 위치의 관점에서 보다 영향력과 의미 있는 단어를 파악할 수 있습니다." },
  ego: { title: "에고네트워크", desc: "전체에서 에고(중심, Ego)노드를 대상으로 하는 네트워크를 추출하며, 에고노드와 연결된 다른 노드(타자, Alter)와의 연결 관계를 분석합니다." },
  shortest: { title: "최단경로", desc: "네트워크 내에서 시작단어(노드)와 도착단어 사이의 가장 짧은 경로를 분석합니다. 경로(Path)란 한 노드에서 다른 노드에 도착하기 위해 거치는 연결 노드들을 의미합니다." },
  concor: { title: "CONCOR", desc: "동시에 출현하는 단어 사이의 관계를 분석하여 구조적 등위에 위치한 단어들을 군집화 하는 분석 기법입니다." },
  cluster: { title: "클러스터링", desc: "네트워크 내의 소규모 그룹을 파악하기 위한 계층적 군집 분석(Hierarchical clustering)방식 입니다. 각 노드가 다른 노드들과 맺는 관계의 패턴을 계산하여 유사한 관계패턴을 갖는 노드들이 동일한 군집으로 분류됩니다." },
};
const METHODS = [["louvain", "루베인(Louvain)"], ["leiden", "레이든(Leiden)"], ["girvan_newman", "Girvan-Newman"], ["cnm", "Clauset-Newman-Moore"]];
const NET_HEAD = { metric: "Network Measures", value: "Value", word: "단어", degree: "연결 중심성", closeness: "근접 중심성", betweenness: "매개 중심성",
  eigenvector: "아이겐벡터 중심성", pagerank: "페이지 랭크", clustering: "클러스터링 계수" };
const NET_TAB_NAME = { attr: "전체 네트워크", centrality: "중심성", ego_attr: "에고네트워크 속성", ego_centrality: "에고네트워크 중심성" };
export const CLUSTER_COLORS = ["#a47dd3", "#b7ddf5", "#bfead0", "#e2ea97", "#f9d5d2", "#ffbbe1", "#ffb3a3", "#daccf5", "#eec599", "#ab8d7e", "#95a3aa", "#db6a79", "#f09a5a", "#f3de77", "#73ae96", "#8589e0"];
const goMode1 = () => { location.hash = `#/console?ds=${ctx.ds}&v=${ctx.v}&m=matrix&s=mode1`; };

async function netPage(sub, left, right, saved) {
  const def = NET[sub], at = { ...ctx };  // 불러오는 동안 다른 화면으로 옮겨도 바로 계산하는 메뉴의 저장은 이 화면에 남는다
  const mode1 = await api(`${base()}/analysis/matrix_mode1`).catch(() => ({}));
  const words = mode1.words || [];
  const p = { method: "louvain", blocks: 4, ego: "", source: "", target: "", ...(saved.params || {}) };
  const auto = sub === "attr" || sub === "centrality";  // TEXTOM: 옵션이 없는 메뉴는 적용 버튼 없이 바로 계산한다
  const input = (id, v, ph) => `<input type="text" id="${id}" value="${esc(v)}" placeholder="${ph}" aria-label="${ph}">`;
  const opt = {
    cluster: optRow("분석모델", `<select id="n_method">${METHODS.map(([k, v]) => `<option value="${k}" ${k === p.method ? "selected" : ""}>${v}</option>`).join("")}</select>`),
    concor: optRow("군집 수", `<select id="n_blocks">${[2, 4, 8, 16].map((n) => `<option ${n === +p.blocks ? "selected" : ""}>${n}</option>`).join("")}</select>`),
    ego: optRow("에고(Ego) 노드", input("n_ego", p.ego, "에고(Ego) 노드 단어를 입력하세요.")),
    shortest: optRow("시작단어", input("n_source", p.source, "시작단어를 입력하세요.")) + optRow("도착단어", input("n_target", p.target, "도착단어를 입력하세요.")),
  }[sub] || "";
  const t = words.length ? await freqRows() : null;
  const chosen = t ? t.rows.filter((r) => words.includes(String(r[0]))) : [];
  left.innerHTML = `${panelTop(def.title)}${descBox(`${def.desc}<br>${NET_NOTE}`)}${opt}
    ${optRow("분석단어", words.length ? `<span class="faint">${words.length}개 선택</span>` : `<button class="btn grey sm" id="go_mode1"><i class="far fa-window-restore"></i> 바로 선택하기</button>`)}
    ${words.length ? `<div class="tab_tools"><button class="btn light_grey sm" id="n_wdl"><i class="fas fa-file-download"></i> 다운로드</button></div>
      <div class="r_scroll n_words"><table class="tbl01 r_tbl"><thead><tr><th>단어</th><th>빈도(건)</th><th>백분율(%)</th><th>누적백분율(%)</th></tr></thead>
        <tbody>${chosen.map((r) => `<tr><td class="w">${esc(r[0])}</td><td>${r[1]}</td><td>${(+r[2]).toFixed(3)}</td><td>${(+r[3]).toFixed(3)}</td></tr>`).join("")}</tbody></table></div>
      <div class="c_btn two"><button class="btn grey round" id="go_mode1"><i class="fas fa-angle-double-left"></i> 다시 선택하기</button>${auto ? "" : `<button class="btn mint round" id="apply">${APPLY_BTN}</button>`}</div>` : ""}`;
  $$("#go_mode1", left).forEach((b) => (b.onclick = goMode1));
  $("#n_wdl", left)?.addEventListener("click", () => xlsx(fileName("분석단어"), [{ name: "분석단어", columns: ["단어", "빈도(건)", "백분율(%)", "누적백분율(%)"], rows: chosen }]));
  const tabs = {
    attr: [["attr", "전체 네트워크"], ["viz", "시각화 결과"]],
    centrality: [["centrality", "중심성"]],  // TEXTOM: 중심성은 표만
    ego: [["ego_attr", "에고네트워크 속성"], ["ego_centrality", "에고네트워크 중심성"], ["viz", "시각화 결과"]],
    shortest: [["paths", "최단경로"], ["viz", "네트워크 시각화"], ["sankey", "생키 시각화"]],
    concor: [["concor", "CONCOR"], ["viz", "시각화 결과"]],
    cluster: [["cluster", "클러스터링"], ["viz", "시각화 결과"]],
  }[sub];
  const emptyMsg = !words.length || auto ? "매트릭스 분석 단어를 선택해주세요." : "분석 옵션을 선택해주세요.";
  const res = resultPanel(right, { title: `${def.title} 분석 결과`, tabs, empty: emptyMsg });
  const run = async () => {
    Object.assign(p, {
      method: $("#n_method", left)?.value ?? p.method, blocks: $("#n_blocks", left)?.value ?? p.blocks,
      ego: $("#n_ego", left)?.value.trim() ?? p.ego, source: $("#n_source", left)?.value.trim() ?? p.source, target: $("#n_target", left)?.value.trim() ?? p.target,
    });
    if (sub === "ego" && !p.ego) return ui.alert("에고(Ego) 노드 단어를 입력하세요.");
    if (sub === "shortest" && (!p.source || !p.target)) return ui.alert("시작단어와 도착단어를 입력하세요.");
    saveState({ params: p }, at);
    res.loading("데이터를 불러오고 있습니다.");
    // 시각화는 노드 크기를 매개중심성으로도 그리므로 중심성도 함께 받는다
    const kinds = sub === "centrality" ? sub : `${sub},centrality`;
    const q = { kinds, words: words.join(","), method: p.method, blocks: p.blocks, ego: p.ego, source: p.source, target: p.target };
    let r;
    try { r = await api(`${base()}/network?${new URLSearchParams(q)}`); } catch (e) { res.empty(emptyMsg); return ui.alert(e.message); }
    const freq = Object.fromEntries((t?.rows || []).map((x) => [String(x[0]), +x[1]]));
    res.show((tab, body) => showNet(sub, tab, body, r, p, freq, saved));
  };
  $("#apply", left)?.addEventListener("click", run);
  if (words.length && (auto || saved.params)) await run();
}

// 시각화: TEXTOM 그림·설정 (서버 좌표, 노드 크기 = 빈도 또는 매개중심성)
function graphOf(r, freq) {
  const g = C.matrixGraph(r.matrix), c = r.centrality;
  const between = c ? Object.fromEntries(c.rows.map((x) => [String(x[c.columns.indexOf("word")]), +x[c.columns.indexOf("betweenness")]])) : {};
  const xy = Object.fromEntries((r.layout?.rows || []).map((x) => [String(x[0]), [+x[1], +x[2]]]));
  return { links: g.links, nodes: g.nodes.map((n) => ({ name: n.name, value: freq[n.name] ?? n.value, between: between[n.name] ?? 0, x: xy[n.name]?.[0] ?? 0, y: xy[n.name]?.[1] ?? 0 })) };
}
const VIZ_DEF = {
  attr: { nodeColor: "#35a299", sizeBy: "value", edgeColor: "#BBBBBB", fontColor: "#000000", fontSize: 14 },
  shortest: { startColor: "#319f96", endColor: "#5b4a71", alterColor: "#9de8ed", sizeBy: "value", edgeColor: "#BBBBBB", pathColor: "#496976", fontColor: "#000000", fontSize: 14 },
  sankey: { startColor: "#319f96", endColor: "#5b4a71", alterColor: "#9de8ed", edgeColor: "#BBBBBB", fontColor: "#000000", fontSize: 14 },
  group: { groupColors: [...CLUSTER_COLORS], sizeBy: "value", edgeColor: "#BBBBBB", fontColor: "#000000", fontSize: 14 },
  ego: { egoColor: "#000000", tiers: ["#463759", "#3a9890", "#a4eaef"], sizeBy: "value", egoFont: 14, tierFonts: [14, 14, 14] },
};
const EGO_SETS = [["#463759", "#3a9890", "#a4eaef"], ["#dc3eaa", "#77a2e7", "#a4a7ab"], ["#f75d45", "#fab725", "#a4a7ab"], ["#333333", "#808080", "#aeb1b5"]];
const color = (k, v, i = "") => `<input type="color" data-k="${k}" ${i !== "" ? `data-i="${i}"` : ""} value="${v}" aria-label="색상">`;
const sel = (k, v, items, i = "") => `<select data-k="${k}" ${i !== "" ? `data-i="${i}"` : ""}>${items.map(([x, t]) => `<option value="${x}" ${String(x) === String(v) ? "selected" : ""}>${t}</option>`).join("")}</select>`;
const FONT_SIZES = [[14, 14], [18, 18], [22, 22]];
const SIZE_BY = [["value", "빈도 기준"], ["between", "매개중심성 기준"]];
function vizSettings(kind, st, groups = []) {
  const font = (label = "크기") => `<span class="sub_opt">색상 ${color("fontColor", st.fontColor)}</span><span class="sub_opt">${label} ${sel("fontSize", st.fontSize, FONT_SIZES)}</span>`;
  const rows = {
    attr: () => [["노드 설정", `<span class="sub_opt">색상 ${color("nodeColor", st.nodeColor)}</span><span class="sub_opt">크기 ${sel("sizeBy", st.sizeBy, SIZE_BY)}</span>`],
      ["엣지 설정", `<span class="sub_opt">색상 ${color("edgeColor", st.edgeColor)}</span>`], ["글자 설정", font()]],
    shortest: () => [["노드 설정", `<span class="sub_opt">시작 ${color("startColor", st.startColor)}</span><span class="sub_opt">도착 ${color("endColor", st.endColor)}</span>
        <span class="sub_opt">경로 ${color("alterColor", st.alterColor)}</span><span class="sub_opt">크기 ${sel("sizeBy", st.sizeBy, SIZE_BY)}</span>`],
      ["엣지 설정", `<span class="sub_opt">기본 ${color("edgeColor", st.edgeColor)}</span><span class="sub_opt">최단경로 ${color("pathColor", st.pathColor)}</span>`], ["글자 설정", font()]],
    sankey: () => [["노드 설정", `<span class="sub_opt">시작 ${color("startColor", st.startColor)}</span><span class="sub_opt">도착 ${color("endColor", st.endColor)}</span><span class="sub_opt">타자 ${color("alterColor", st.alterColor)}</span>`],
      ["엣지 설정", `<span class="sub_opt">색상 ${color("edgeColor", st.edgeColor)}</span>`], ["글자 설정", font("글자 크기")]],
    group: () => [["노드 설정", `${groups.map((k, i) => `<span class="sub_opt">군집${k} ${color("groupColors", st.groupColors[i], i)}</span>`).join("")}<span class="sub_opt">크기 ${sel("sizeBy", st.sizeBy, SIZE_BY)}</span>`],
      ["엣지 설정", `<span class="sub_opt">색상 ${color("edgeColor", st.edgeColor)}</span>`], ["글자 설정", font("글자 크기")]],
    ego: () => [["노드 설정", `<span class="sub_opt">에고노드 ${color("egoColor", st.egoColor)}</span><span class="sub_opt">타자노드 ${["상", "중", "하"].map((t, i) => `${t} ${color("tiers", st.tiers[i], i)}`).join(" ")}</span>
        <span class="presets">${EGO_SETS.map((set, i) => `<button type="button" data-preset="${i}" title="색 조합 ${i + 1}">${set.map((c) => `<i style="background:${c}"></i>`).join("")}</button>`).join("")}</span>
        <span class="sub_opt">크기 ${sel("sizeBy", st.sizeBy, [...SIZE_BY, ["", "선택안함"]])}</span>`],
      ["글자 설정", `<span class="sub_opt">에고노드 ${sel("egoFont", st.egoFont, FONT_SIZES)}</span><span class="sub_opt">타자노드 ${["상", "중", "하"].map((t, i) => `${t} ${sel("tierFonts", st.tierFonts[i], FONT_SIZES, i)}`).join(" ")}</span>`]],
  }[kind]();
  return `<div class="viz_set"><h4>시각화 설정 <button class="btn_icon" data-vreset title="재설정"><i class="fas fa-redo"></i></button></h4>${rows.map(([l, h]) => optRow(l, h)).join("")}</div>`;
}
// 차트 + 설정을 그리고 설정을 바꾸면 다시 그린다. 설정은 분석 상태 viz[slot] 에 남긴다.
function vizView(body, kind, slot, saved, option, name, groups) {
  const st = structuredClone({ ...VIZ_DEF[kind], ...(saved.viz?.[slot] || {}) });
  const draw = () => {
    chartView(body, option(st), name, vizSettings(kind, st, groups));
  };
  const save = () => saveState({ viz: { ...(saved.viz || {}), [slot]: st } });
  body.onchange = (e) => {
    const k = e.target.dataset.k;
    if (!k) return;
    const v = ["fontSize", "egoFont"].includes(k) ? +e.target.value : e.target.value;
    if (e.target.dataset.i !== undefined) st[k][+e.target.dataset.i] = k === "tierFonts" ? +v : v; else st[k] = v;
    saved.viz = { ...(saved.viz || {}), [slot]: st };
    save(); draw();
  };
  body.onclick = (e) => {
    if (e.target.closest("[data-vreset]")) { Object.assign(st, structuredClone(VIZ_DEF[kind])); save(); draw(); }
    const pre = e.target.closest("[data-preset]");
    if (pre) { st.tiers = [...EGO_SETS[+pre.dataset.preset]]; save(); draw(); }
  };
  draw();
}

function showNet(sub, tab, body, r, p, freq = {}, saved = {}) {
  const show = (t, name, cell) => { const v = tableView({ columns: t.columns.map((c) => NET_HEAD[c] || c), rows: t.rows }, { name, cell }); body.innerHTML = v.html; v.bind(body); };
  const grpCol = sub === "concor" ? "block" : "cluster";
  if ((sub === "concor" || sub === "cluster") && tab === sub) {
    // TEXTOM: 군집 / 단어 2열, 군집 순
    const t = r[sub], wi = t.columns.indexOf("word"), ci = t.columns.indexOf(grpCol);
    return show({ columns: ["군집", "단어"], rows: t.rows.map((x) => [x[ci], x[wi]]).sort((a, b) => a[0] - b[0]) }, NET[sub].title);
  }
  if (tab === "paths") return show(r.paths, "최단경로", (v) => esc(v).replaceAll("\n", "<br>"));
  if (tab === "ego_centrality") return show({ ...r[tab], rows: r[tab].rows.map((x, i) => (i ? ["", ...x.slice(1)] : x)) }, NET_TAB_NAME[tab], (v) => esc(v));
  if (tab !== "viz" && tab !== "sankey") return show(r[tab], NET_TAB_NAME[tab] || tab, (v) => esc(v));
  const g = graphOf(r, freq);
  if (tab === "sankey") {
    const links = r.sankey.rows.map((x) => ({ source: String(x[0]), target: String(x[1]), value: +x[2] }));
    return vizView(body, "sankey", "sankey", saved, (st) => C.textomSankey(links, p.source, p.target, st), "생키 시각화");
  }
  if (sub === "concor" || sub === "cluster") {
    const t = r[sub], wi = t.columns.indexOf("word"), ci = t.columns.indexOf(grpCol);
    const grp = Object.fromEntries(t.rows.map((x) => [String(x[wi]), String(x[ci])]));
    const groups = [...new Set(Object.values(grp))].sort((a, b) => a - b);
    const nodes = g.nodes.map((n) => ({ ...n, group: grp[n.name] }));
    return vizView(body, "group", "network", saved, (st) => C.textomNet({ ...g, nodes }, { ...st, groups, groupColors: Object.fromEntries(groups.map((k, i) => [k, st.groupColors[i]])) }),
      `${NET[sub].title} 시각화`, groups);
  }
  if (sub === "ego") {
    return vizView(body, "ego", "network", saved, (st) => C.textomEgo(graphOf({ ...r, matrix: r.ego_matrix }, freq), p.ego, st), "에고네트워크");
  }
  if (sub === "shortest") {
    const on = new Set(r.sankey.rows.map((x) => `${x[0]}\t${x[1]}`));
    const pathOf = (l) => on.has(`${l.source}\t${l.target}`) || on.has(`${l.target}\t${l.source}`);
    return vizView(body, "shortest", "network", saved, (st) => C.textomNet({
      nodes: g.nodes.map((n) => ({ ...n, color: n.name === p.source ? st.startColor : n.name === p.target ? st.endColor : st.alterColor })),
      links: g.links.map((l) => (pathOf(l) ? { ...l, color: st.pathColor } : l)) }, { ...st, hideOverlap: true }), "최단경로");
  }
  return vizView(body, "attr", "network", saved, (st) => C.textomNet(g, st), `${NET[sub].title} 시각화`);
}

export const networkPages = Object.fromEntries(Object.keys(NET).map((k) => [k, (l, r, s) => netPage(k, l, r, s)]));
