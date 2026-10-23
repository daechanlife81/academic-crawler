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
const matrixHtml = (m) => tableView({ columns: ["", ...m.columns.slice(1)], rows: m.rows }, { name: "매트릭스", cls: "matrix_tbl" });

// 2-mode 계수: 행단어 벡터끼리 비교
function rowCoef(m, kind) {
  const names = m.rows.map((r) => String(r[0])), vec = m.rows.map((r) => r.slice(1).map(Number));
  const mean = (a) => a.reduce((s, x) => s + x, 0) / (a.length || 1);
  const f = {
    pearson: (a, b) => { const ma = mean(a), mb = mean(b); let n = 0, da = 0, db = 0; a.forEach((x, i) => { n += (x - ma) * (b[i] - mb); da += (x - ma) ** 2; db += (b[i] - mb) ** 2; }); return da && db ? n / Math.sqrt(da * db) : 0; },
    euclidean: (a, b) => Math.sqrt(a.reduce((s, x, i) => s + (x - b[i]) ** 2, 0)),
    cosine: (a, b) => { const d = a.reduce((s, x, i) => s + x * b[i], 0), na = Math.hypot(...a), nb = Math.hypot(...b); return na && nb ? d / (na * nb) : 0; },
    jaccard: (a, b) => { let i = 0, u = 0; a.forEach((x, k) => { if (x > 0 || b[k] > 0) u++; if (x > 0 && b[k] > 0) i++; }); return u ? i / u : 0; },
  }[kind];
  return { columns: ["", ...names], rows: names.map((n, i) => [n, ...names.map((_, j) => +f(vec[i], vec[j]).toFixed(3))]) };
}

function matrixResult(right, m, words, mode2) {
  const res = resultPanel(right, { title: "매트릭스 결과", tabs: MATRIX_TABS, empty: "왼쪽 리스트에서 분석할 단어를 선택해주세요.",
    headTools: `<button class="btn light_grey sm" id="m_dl"><i class="fas fa-download"></i> 다운로드</button>` });
  if (!m) return res;
  const edges = mode2
    ? m.rows.flatMap((r) => r.slice(1).map((v, j) => [String(r[0]), m.columns[j + 1], +v])).filter((x) => x[2] > 0)
    : C.matrixGraph(m).links.map((l) => [l.source, l.target, l.value]);
  edges.sort((a, b) => b[2] - a[2]);
  res.show(async (tab, body) => {
    let view;
    if (tab === "matrix") view = matrixHtml(m);
    else if (tab === "edge") view = tableView({ columns: ["Word1", "Word2", "Weight(TF)"], rows: edges }, { name: "엣지리스트" });
    else {
      body.innerHTML = loadingHtml("계산 중입니다.");
      const c = mode2 ? rowCoef(m, tab) : await tables("similarity", { words, coef: tab });
      view = tableView({ columns: ["", ...c.columns.slice(1)], rows: c.rows }, { name: COEF.find(([k]) => k === tab)[1], cls: "matrix_tbl" });
    }
    body.innerHTML = view.html;
    view.bind(body);
  });
  $("#m_dl", right).onclick = () => (location.href = mode2 ? downloadAll({ kinds: "matrix2", ...words }) : downloadAll({ kinds: "matrix", words }));
  return res;
}

async function mode1Page(left, right, saved) {
  const p = { src: "pick", words: [], ...(saved.params || {}) };
  left.innerHTML = `${panelTop("매트릭스(Matrix Word)")}${descBox(MATRIX_DESC.mode1)}
    ${optRow("단어선택", seg("m_src", [["pick", '<i class="far fa-window-restore"></i> 단어 선택하기'], ["file", '<i class="far fa-file-alt"></i> 파일 업로드']], p.src))}
    <div id="m_file" ${p.src === "file" ? "" : "hidden"}><span class="file_input_route"><input type="text" readonly placeholder="단어 파일을 업로드 해주세요." aria-label="단어 파일">
      <label title="파일 선택"><i class="fas fa-file-upload"></i><input type="file" accept=".xlsx,.xls,.csv" id="m_fin"></label></span>
      <a class="example_dl" href="/api/wordfile-example"><i class="fas fa-download"></i> 예시파일</a><p class="guide">A열에 분석할 단어를 입력한 엑셀 파일을 올려 주세요.</p></div>
    <div class="wt" id="wt" ${p.src === "file" ? "hidden" : ""}>${loadingHtml()}</div>
    <div class="c_btn"><button class="btn_main" id="apply">${APPLY_BTN}</button></div>`;
  let fileWords = p.src === "file" ? p.words : [];
  matrixResult(right, null);
  const wt = wordTable($("#wt", left), await freqRows(), { name: "단어", dl: downloadAll({ kinds: "freq" }) });
  if (p.src === "pick" && p.words.length) wt.markWords(p.words);
  $$("input[name=m_src]", left).forEach((r) => (r.onchange = () => { p.src = r.value; $("#m_file", left).hidden = p.src !== "file"; $("#wt", left).hidden = p.src === "file"; }));
  $("#m_fin", left).onchange = async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    $("#m_file input[type=text]", left).value = f.name;
    fileWords = await readWordFile(f).catch((err) => (ui.alert(err.message), []));
  };
  const run = async (words) => {
    right.querySelector(".r_body") && (right.querySelector(".r_body").innerHTML = loadingHtml("분석중입니다."));
    const m = await tables("matrix", { words: words.join(",") });
    matrixResult(right, m, words.join(","));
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
    <div id="m_file" ${p.src === "file" ? "" : "hidden"}>
      ${["cols", "rows"].map((k) => `<div class="file_row"><span class="file_lab">${k === "cols" ? "열단어" : "행단어"}</span><span class="file_input_route"><input type="text" readonly placeholder="${k === "cols" ? "열단어" : "행단어"} 파일을 업로드 해주세요.">
        <label><i class="fas fa-file-upload"></i><input type="file" accept=".xlsx,.xls,.csv" data-which="${k}"></label></span></div>`).join("")}
      <a class="example_dl" href="/api/wordfile-example"><i class="fas fa-download"></i> 예시파일</a></div>
    <div id="m_pick" ${p.src === "file" ? "hidden" : ""}><p class="guide m2_guide">※ 열단어, 행단어 모두 선택 완료 후 적용 버튼을 클릭하여 매트릭스 결과를 확인해 주세요.</p>
      <div class="matrix_tab" id="m2_tabs"><button data-w="cols" class="on">열단어</button><button data-w="rows">행단어</button></div>
      <div class="matrix_box"><div class="wt" id="wt_cols">${loadingHtml()}</div><div class="wt" id="wt_rows" hidden></div></div></div>
    <div class="c_btn"><button class="btn_main" id="apply">${APPLY_BTN}</button></div>`;
  const t = await freqRows();
  const fileW = { cols: [], rows: [] };
  // 열단어와 행단어는 서로 겹치지 않게: 한쪽에서 고른 단어는 다른 쪽에서 막는다
  const lock = () => ["cols", "rows"].forEach((k) => {
    const other = new Set(wts[k === "cols" ? "rows" : "cols"].selected().map((r) => String(r[0])));
    $$(`#wt_${k} tbody input[data-i]`, left).forEach((b) => { b.disabled = other.has(String(t.rows[+b.dataset.i][0])); });
  });
  const wts = {};
  wts.cols = wordTable($("#wt_cols", left), t, { name: "열단어", onChange: () => lock() });
  wts.rows = wordTable($("#wt_rows", left), t, { name: "행단어", onChange: () => lock() });
  if (p.src === "pick") { wts.cols.markWords(p.cols); wts.rows.markWords(p.rows); }
  $$("#m2_tabs button", left).forEach((b) => (b.onclick = () => {
    $$("#m2_tabs button", left).forEach((x) => x.classList.toggle("on", x === b));
    $("#wt_cols", left).hidden = b.dataset.w !== "cols"; $("#wt_rows", left).hidden = b.dataset.w !== "rows";
    lock();
  }));
  $$("input[name=m_src]", left).forEach((r) => (r.onchange = () => { p.src = r.value; $("#m_file", left).hidden = p.src !== "file"; $("#m_pick", left).hidden = p.src === "file"; }));
  $$("#m_file input[type=file]", left).forEach((inp) => (inp.onchange = async () => {
    const f = inp.files[0];
    if (!f) return;
    inp.closest(".file_input_route").querySelector("input[type=text]").value = f.name;
    fileW[inp.dataset.which] = await readWordFile(f).catch((err) => (ui.alert(err.message), []));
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
const NET_HEAD = { metric: "Network Measures", value: "Value", word: "단어", degree: "연결 중심성", weighted_degree: "가중 연결 중심성", closeness: "근접 중심성",
  betweenness: "매개 중심성", eigenvector: "아이겐벡터 중심성", pagerank: "페이지 랭크", clustering: "클러스터링 계수", block: "군집", cluster: "군집",
  path_no: "경로", path: "경로", steps: "길이", source: "시작", target: "도착" };
export const CLUSTER_COLORS = ["#a47dd3", "#b7ddf5", "#bfead0", "#e2ea97", "#f9d5d2", "#ffbbe1", "#ffb3a3", "#daccf5", "#eec599", "#ab8d7e", "#95a3aa", "#db6a79", "#f09a5a", "#f3de77", "#73ae96", "#8589e0"];
const goMode1 = () => { location.hash = `#/console?ds=${ctx.ds}&v=${ctx.v}&m=matrix&s=mode1`; };

async function netPage(sub, left, right, saved) {
  const def = NET[sub];
  const mode1 = await api(`${base()}/analysis/matrix_mode1`).catch(() => ({}));
  const words = mode1.words || [];
  const p = { method: "louvain", blocks: 4, ego: words[0] || "", source: words[1] || "", target: words.at(-1) || "", ...(saved.params || {}) };
  const opt = {
    cluster: optRow("분석모델", `<select id="n_method">${METHODS.map(([k, v]) => `<option value="${k}" ${k === p.method ? "selected" : ""}>${v}</option>`).join("")}</select>`),
    concor: optRow("군집 수", `<select id="n_blocks">${[2, 4, 8, 16].map((n) => `<option ${n === +p.blocks ? "selected" : ""}>${n}</option>`).join("")}</select>`),
    ego: optRow("에고(Ego) 노드", `<select id="n_ego">${words.map((w) => `<option ${w === p.ego ? "selected" : ""}>${esc(w)}</option>`).join("")}</select>`),
    shortest: optRow("시작단어", `<select id="n_source">${words.map((w) => `<option ${w === p.source ? "selected" : ""}>${esc(w)}</option>`).join("")}</select>`)
      + optRow("도착단어", `<select id="n_target">${words.map((w) => `<option ${w === p.target ? "selected" : ""}>${esc(w)}</option>`).join("")}</select>`),
  }[sub] || "";
  const t = words.length ? await freqRows() : null;
  const chosen = t ? t.rows.filter((r) => words.includes(String(r[0]))) : [];
  left.innerHTML = `${panelTop(def.title)}${descBox(`${def.desc}<br>${NET_NOTE}`)}${opt}
    ${optRow("분석단어", words.length ? `<span class="faint">${words.length}개 선택</span>` : `<button class="btn grey sm" id="go_mode1"><i class="far fa-window-restore"></i> 바로 선택하기</button>`)}
    ${words.length ? `<div class="tab_tools"><button class="btn light_grey sm" id="n_wdl"><i class="fas fa-file-download"></i> 다운로드</button></div>
      <div class="r_scroll n_words"><table class="tbl01 r_tbl"><thead><tr><th>단어</th><th>빈도(건)</th><th>백분율(%)</th><th>누적백분율(%)</th></tr></thead>
        <tbody>${chosen.map((r) => `<tr><td class="w">${esc(r[0])}</td><td>${r[1]}</td><td>${(+r[2]).toFixed(3)}</td><td>${(+r[3]).toFixed(3)}</td></tr>`).join("")}</tbody></table></div>
      <div class="c_btn two"><button class="btn grey round" id="go_mode1"><i class="fas fa-angle-double-left"></i> 다시 선택하기</button><button class="btn mint round" id="apply">${APPLY_BTN}</button></div>` : ""}`;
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
  const res = resultPanel(right, { title: `${def.title} 분석 결과`, tabs,
    empty: !words.length || sub === "attr" || sub === "centrality" ? "매트릭스 분석 단어를 선택해주세요." : "분석 옵션을 선택해주세요." });
  const run = async () => {
    Object.assign(p, {
      method: $("#n_method", left)?.value ?? p.method, blocks: $("#n_blocks", left)?.value ?? p.blocks,
      ego: $("#n_ego", left)?.value ?? p.ego, source: $("#n_source", left)?.value ?? p.source, target: $("#n_target", left)?.value ?? p.target,
    });
    if (sub === "shortest" && p.source === p.target) return ui.alert("시작단어와 도착단어를 다르게 선택해주세요.");
    saveState({ params: p });
    res.loading("데이터를 불러오고 있습니다.");
    // CONCOR·클러스터링 시각화는 노드 크기를 매개중심성으로도 그리므로 중심성도 함께 받는다
    const kinds = sub === "concor" || sub === "cluster" ? `${sub},centrality` : sub;
    const q = { kinds, words: words.join(","), method: p.method, blocks: p.blocks, ego: p.ego, source: p.source, target: p.target };
    let r;
    try { r = await api(`${base()}/network?${new URLSearchParams(q)}`); } catch (e) { return res.empty(e.message); }
    const freq = Object.fromEntries((t?.rows || []).map((x) => [String(x[0]), +x[1]]));
    res.show((tab, body) => showNet(sub, tab, body, r, p, freq));
  };
  $("#apply", left)?.addEventListener("click", run);
  if (words.length && saved.params) await run();
}

function graphOf(r) { return C.matrixGraph(r.matrix); }
const clusterSet = { colors: [...CLUSTER_COLORS], edgeColor: "#BBBBBB", fontSize: 14, sizeBy: "freq" };
function showNet(sub, tab, body, r, p, freq = {}) {
  const show = (t, name) => { const v = tableView({ columns: t.columns.map((c) => NET_HEAD[c] || c), rows: t.rows }, { name }); body.innerHTML = v.html; v.bind(body); };
  const grpCol = sub === "concor" ? "block" : "cluster";
  if ((sub === "concor" || sub === "cluster") && tab === sub) {
    // TEXTOM: 군집 / 단어 2열, 군집 순
    const t = r[sub], wi = t.columns.indexOf("word"), ci = t.columns.indexOf(grpCol);
    return show({ columns: ["군집", "단어"], rows: t.rows.map((x) => [x[ci], x[wi]]).sort((a, b) => a[0] - b[0]) }, NET[sub].title);
  }
  if (tab !== "viz" && tab !== "sankey") return show(r[tab], tab);
  if (tab === "sankey") return chartView(body, C.sankey(r.sankey.rows.map((x) => ({ source: String(x[0]), target: String(x[1]), value: +x[2] }))), "생키 시각화");
  const g = graphOf(r);
  if (sub === "concor" || sub === "cluster") {
    const t = r[sub], wi = t.columns.indexOf("word"), ci = t.columns.indexOf(grpCol);
    const grp = Object.fromEntries(t.rows.map((x) => [String(x[wi]), x[ci]]));
    const c = r.centrality, bi = c ? c.columns.indexOf("betweenness") : -1;
    const between = c ? Object.fromEntries(c.rows.map((x) => [String(x[0]), +x[bi]])) : {};
    const groups = [...new Set(Object.values(grp))].sort((a, b) => a - b);
    const draw = () => chartView(body, C.clusterNet({ ...g, nodes: g.nodes.map((n) => ({ ...n, value: freq[n.name] ?? n.value, group: grp[n.name], between: between[n.name] })) },
      { ...clusterSet, sizeBy: clusterSet.sizeBy === "between" ? "between" : "value" }), `${NET[sub].title} 시각화`,
      `<div class="viz_set"><h4>시각화 설정 <button class="btn_icon" data-creset title="기본값으로"><i class="fas fa-redo"></i></button></h4>
        ${optRow("노드 설정", `${groups.map((k, i) => `<label class="color_in">군집${k} <input type="color" data-ci="${i}" value="${clusterSet.colors[i]}"></label>`).join("")}
          크기 <select data-k="sizeBy"><option value="freq">빈도 기준</option><option value="between" ${clusterSet.sizeBy === "between" ? "selected" : ""}>매개중심성 기준</option></select>`)}
        ${optRow("엣지 설정", `색상 <input type="color" data-k="edgeColor" value="${clusterSet.edgeColor}">`)}
        ${optRow("글자 설정", `글자 크기 <select data-k="fontSize">${[14, 18, 22].map((n) => `<option ${n === clusterSet.fontSize ? "selected" : ""}>${n}</option>`).join("")}</select>`)}</div>`);
    draw();
    body.onchange = (e) => {
      const t2 = e.target;
      if (t2.dataset.ci !== undefined) clusterSet.colors[+t2.dataset.ci] = t2.value;
      else if (t2.dataset.k) clusterSet[t2.dataset.k] = t2.dataset.k === "fontSize" ? +t2.value : t2.value;
      draw();
    };
    body.onclick = (e) => { if (e.target.closest("[data-creset]")) { Object.assign(clusterSet, { colors: [...CLUSTER_COLORS], edgeColor: "#BBBBBB", fontSize: 14, sizeBy: "freq" }); draw(); } };
    return;
  }
  if (sub === "ego") {
    const eg = C.matrixGraph(r.ego_matrix);
    return chartView(body, C.network({ ...eg, nodes: eg.nodes.map((n) => ({ ...n, group: n.name === p.ego ? "에고" : "알터" })) }, { minEdge: 0 }), "에고네트워크",
      '<p class="guide">※ 연결선 = 공출현 빈도, 연결선이 두꺼울수록 공출현 빈도가 높음을 의미함</p>');
  }
  if (sub === "shortest") {
    const on = new Set(r.sankey.rows.flatMap((x) => [String(x[0]), String(x[1])]));
    return chartView(body, C.network({ ...g, nodes: g.nodes.map((n) => ({ ...n, group: on.has(n.name) ? "경로" : "기타" })) }, { minEdge: 0 }), "최단경로");
  }
  return chartView(body, C.network(g, { minEdge: 0 }), `${NET[sub].title} 시각화`);
}

export const networkPages = Object.fromEntries(Object.keys(NET).map((k) => [k, (l, r, s) => netPage(k, l, r, s)]));
