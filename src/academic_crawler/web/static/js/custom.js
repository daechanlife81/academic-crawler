// 커스터마이징 (TEXTOM /custom_visual): 가로 탭 10종 · 시각화 결과(다운로드) · 시각화 파일 업로드 · 시각화 설정(키워드 선정 포함)
import { $, $$, api, esc, ui, initChart, disposeCharts } from "./util.js";
import * as C from "./charts.js";

// 시각화 설정은 TEXTOM VSOption 처럼 화면을 새로 불러오기 전까지 탭을 옮겨도 남는다
const S = structuredClone(C.CUSTOM_DEFAULTS);
const sorts = { freq: "desc", word: "asc" };  // TEXTOM: 빈도는 처음 누르면 오름차순, 단어는 내림차순
let type = "wordcloud", file = null, uploaded = null, rows = null, net = null, model = null, base = [], chart = null, pie = null;

const GUIDE = "추출한 단어를 Excel 파일(UTF-8로 인코딩)로 업로드 해보세요.";
const edgeGuide = (name) => `추출한 단어를 엑셀 파일(UTF-8로 인코딩)로 업로드 하시면 최대 50개의 단어를 반영하는 ${name} 시각화가 생성됩니다. 첫번째 행은 열이름(word1, word2, weight)을 포함해야합니다.`;

export function leave() { if (chart) disposeCharts(chart.getDom()); chart = null; pie?.dispose(); pie = null; }

export function render(main) {
  main.innerHTML = `<section class="custom_visual_area">
    <div class="tab_fd cv_tabs">${Object.entries(C.CUSTOM_TYPES).map(([k, n]) => `<a data-t="${k}" class="${k === type ? "on" : ""}">${n}</a>`).join("")}</div>
    <div class="custom_visual_cont">
      <div class="lbox cv_result"><div class="box_top"><h2>시각화 결과</h2><span class="right"><button class="btn s_grey" id="cv_png"><i class="fas fa-file-excel"></i> 다운로드</button></span></div>
        <div class="cv_chart_outer"><div class="chart" id="cv_chart"></div><canvas id="cv_outline" class="cv_outline"></canvas></div></div>
      <div class="cv_side">
        <div class="lbox"><div class="box_top"><h2>시각화 파일 업로드</h2></div>
          <div class="uploadbox">
            <div class="file_input_route inapply"><input type="text" readonly id="cv_path" aria-label="시각화 파일">
              <label title="파일업로드"><i class="fas fa-file-upload"></i><input type="file" id="cv_file"></label>
              <button class="btn violet" id="cv_apply" title="업로드파일적용"><i class="fas fa-check"></i> 적용</button></div>
            <span class="btnarea_sample"><i class="fas fa-file-alt"></i><a id="cv_sample">예시파일 다운로드</a></span>
            <span class="guide" id="cv_guide"></span></div></div>
        <div class="lbox cv_settings"><div class="box_top"><h2>시각화 설정 <button class="visual_reset_btn" id="cv_reset" title="재설정"><i class="fas fa-redo"></i></button></h2></div>
          <div class="visual_scroll" id="cv_opts"></div></div>
      </div></div></section>`;
  $$(".cv_tabs a", main).forEach((a) => (a.onclick = () => {
    type = a.dataset.t;
    $$(".cv_tabs a", main).forEach((x) => x.classList.toggle("on", x === a));
    file = uploaded = null;  // TEXTOM: 탭을 바꾸면 파일을 비우고 예시 데이터로 그린다
    $("#cv_path").value = "";
    $("#cv_file").value = "";
    load();
  }));
  $("#cv_file").onchange = (e) => {
    const f = e.target.files[0];
    if (!f) return;
    if (!/\.(xlsx|xls|csv)$/i.test(f.name)) { e.target.value = ""; return ui.alert("지원하지 않는 파일 포맷입니다."); }
    file = f;
    $("#cv_path").value = f.name;
  };
  $("#cv_apply").onclick = async () => {
    if (file) {
      const fd = new FormData();
      fd.append("file", file);
      try { uploaded = (await api("/api/tablefile", { method: "POST", body: fd })).rows; } catch (err) { return ui.alert(err.message); }
    }
    load();
  };
  $("#cv_sample").onclick = () => { location.href = `/api/custom/example/${type}`; };
  $("#cv_reset").onclick = () => {
    S[type] = { ...structuredClone(C.CUSTOM_DEFAULTS[type]), ...(type === "ego" ? { ego: S.ego.ego } : {}) };
    build();
  };
  $("#cv_png").onclick = download;
  load();
}

// 데이터 (올린 파일 또는 예시) → 모델 → 설정 · 그림
async function load() {
  const name = C.CUSTOM_TYPES[type];
  $("#cv_guide").innerHTML = `<em>${esc(C.CUSTOM_EDGE.includes(type) ? edgeGuide(name) : GUIDE)}</em>`;  // TEXTOM: 회색 em
  rows = uploaded || (await api(`/api/custom/sample/${type}`)).rows;
  net = null;
  if (C.CUSTOM_NET.includes(type)) {
    try { net = await api("/api/custom/network", { json: { rows: rows.slice(1) } }); } catch (err) { ui.alert(err.message); }
  }
  remodel();
}
function remodel() {
  model = C.customModel(type, rows, net, S.ego.ego);
  base = [...model.items];  // 정렬은 늘 처음 순서에서 다시 한다
  build();
}

function build() {
  $("#cv_opts").innerHTML = settingsHtml() + keywordHtml();
  bindSettings();
  bindKeywords();
  draw();
}

async function draw() {
  const box = $("#cv_chart"), st = S[type];
  clearOutline();
  if (type === "pie") {
    chart?.dispose();
    chart = null;
    box.innerHTML = "";
    try { pie = await C.customPie(box, model, st); } catch (err) { ui.alert(err.message); }
    return;
  }
  pie?.dispose();
  pie = null;
  chart ??= initChart(box);
  chart.setOption(C.customOption(type, model, st), true);
  if (type === "wordcloud" && st.mode === "image" && st.maskImage && st.border) drawOutline(st.maskImage, st.colors[0]);
}

function download() {
  const day = new Date().toISOString().slice(0, 10).replaceAll("-", "");
  if (pie) return pie.exporting.export("png");  // amCharts: 파일 이름 customized_날짜
  if (!chart) return;
  Object.assign(document.createElement("a"), { href: chart.getDataURL({ type: "png", pixelRatio: devicePixelRatio || 1 }), download: `customized_${day}.png` }).click();
}

/* ── 시각화 설정 (TEXTOM visual_option.js) ── */
const caret = '<i class="fas fa-caret-right"></i>';
const row = (label, html) => `<div class="cv_row"><h5>${caret}${label}</h5><div class="cv_ctrls">${html}</div></div>`;
const box = (label, html) => `<span class="choicebox">${label ? `<span>${label}</span>` : ""}${html}</span>`;
const color = (k, v, i) => `<input type="color" class="cv_color" data-k="${k}" ${i !== undefined ? `data-i="${i}"` : ""} value="${v}" aria-label="색상">`;
const select = (k, v, items, i) => `<select data-k="${k}" ${i !== undefined ? `data-i="${i}"` : ""}>${items.map(([x, t]) => `<option value="${x}" ${String(x) === String(v) ? "selected" : ""}>${t}</option>`).join("")}</select>`;
const steps = (k, v, n = 3) => `<span class="cv_steps">${Array.from({ length: n }, (_, i) => `<button type="button" data-k="${k}" data-v="${i + 1}" class="${+v === i + 1 ? "on" : ""}">${i + 1}</button>`).join("")}</span>`;
const presets = (sets) => `<span class="presets">${sets.map((set, i) => `<button type="button" data-preset="${i}" title="색 조합 ${i + 1}">${set.map((c) => `<i style="background:${c}"></i>`).join("")}</button>`).join("")}</span>`;
const FS = [[14, 14], [18, 18], [22, 22]], LEGEND = [["top", "상단"], ["bottom", "하단"]], LEGEND_FS = [[12, 12], [14, 14], [16, 16]];
const SHAPES = [["circle", "●"], ["emptyCircle", "○"], ["roundRect", "■"], ["emptyRoundRect", "□"]];
const nodeEdge = (st, edgeHtml) => row("노드 설정", box("색상", color("nodeColor", st.nodeColor)) + box("모양", select("nodeShape", st.nodeShape, SHAPES)) + box("크기", steps("nodeSize", st.nodeSize)))
  + row("엣지 설정", edgeHtml) + row("글자 설정", box("크기", select("fontSize", st.fontSize, FS)));

function settingsHtml() {
  const st = S[type];
  if (type === "wordcloud") return row("모양 선택", `<span class="seg_t"><input type="radio" id="wc_m1" name="wc_mode" value="shape" ${st.mode === "shape" ? "checked" : ""}><label for="wc_m1">모양 선택</label>
        <input type="radio" id="wc_m2" name="wc_mode" value="image" ${st.mode === "image" ? "checked" : ""}><label for="wc_m2">직접 입력</label></span>
        ${st.mode === "shape" ? `<div class="cv_line">${select("shape", st.shape, [["", "기본"], ["triangle", "삼각형"], ["square", "사각형"], ["diamond", "다이아몬드형"], ["pentagon", "오각형"], ["star", "별형"]])}</div>` : ""}`)
    + (st.mode === "image" ? row("클라우드 모양 변경", `<div class="file_input_route inapply"><input type="text" readonly value="${esc(st.imageName || "")}" placeholder="이미지 파일을 업로드해 보세요." aria-label="이미지 파일">
          <label title="이미지 선택"><i class="fas fa-file-image"></i><input type="file" id="wc_img"></label><button class="btn mint" id="wc_img_apply"><i class="fas fa-check"></i> 적용</button></div>`)
      + row("윤곽선 선택", select("border", String(st.border), [["false", "없음"], ["true", "있음"]])) : "")
    + row("크기 선택", `${select("w_pend", st.width, SIZE_OPTS)} ${select("h_pend", st.height, SIZE_OPTS)} <button class="btn mint sm" id="wc_size"><i class="fas fa-check"></i> 적용</button>`)
    + row("글꼴 옵션", `<div class="cv_line">${box('<i class="fas fa-font"></i>글꼴', select("font", st.font, Object.keys(C.WC_FONTS).map((f) => [f, f])))}</div>
        <div class="cv_line">${box('<i class="fas fa-text-height"></i>크기', `<span class="choice_opt">최대</span>${select("max", st.max, [70, 50, 30, 20].map((n) => [n, `${n}px`]))}
          <span class="choice_opt">최소</span>${select("min", st.min, [15, 25, 45, 65].map((n) => [n, `${n}px`]))}`)}</div>
        <div class="cv_line">${box('<i class="fas fa-bold"></i>굵기', steps("weight", st.weight))}</div>`)
    + row("색상 선택", ["상", "중", "하"].map((t, i) => box(t, color("colors", st.colors[i], i))).join("") + presets(C.CUSTOM_PRESETS.wordcloud));
  if (type === "bar") return row("차트 설정", box("방향", select("dir", st.dir, [["vertical", "세로"], ["horizontal", "가로"]])) + box("순서", select("sort", st.sort, [["desc", "내림차순"], ["asc", "오름차순"]])))
    + row("바 설정", box("모양", select("shape", st.shape, [["round", "라운드"], ["square", "스퀘어"]])) + box("굵기", steps("width", st.width)))
    + row("색상 선택", box("바 색상", ["상", "하"].map((t, i) => `<span class="choice_opt">${t}</span>${color("colors", st.colors[i], i)}`).join("")) + presets(C.CUSTOM_PRESETS.bar));
  if (type === "ego") return row("중심 단어 입력", `<input type="text" id="ego_word" value="${esc(st.ego || model.ego || "")}" placeholder="중심단어를 입력해 주세요." aria-label="중심 단어"> <button class="btn mint sm" id="ego_apply"><i class="fas fa-check"></i> 적용</button>`)
    + row("색상 선택", box("에고노드", color("egoColor", st.egoColor)) + box("타자노드", ["상", "중상", "중"].map((t, i) => `<span class="choice_opt">${t}</span>${color("tiers", st.tiers[i], i)}`).join("")) + presets(C.CUSTOM_PRESETS.ego))
    + row("글자 크기", box("에고노드", select("egoFont", st.egoFont, FS)) + box("타자노드", ["상", "중", "하"].map((t, i) => `<span class="choice_opt">${t}</span>${select("tierFonts", st.tierFonts[i], FS, i)}`).join("")));
  if (type === "pie") return row("차트 설정", box("모양", select("shape", st.shape, [["2d", "2D"], ["2d_modify", "2D 변형"], ["3d", "3D"], ["3d_modify", "3D 변형"]])) + box("굵기", steps("width", st.width)) + box("글자 크기", select("fontSize", st.fontSize, FS)))
    + row("색상 선택", box("차트 색상", steps("palette", st.palette)))
    + row("범례 설정", box("위치", select("legend", st.legend, LEGEND)) + box("글자 크기", select("legendSize", st.legendSize, LEGEND_FS)));
  if (type === "line") return row("그래프 설정", box("마커", select("symbol", st.symbol, [["emptyCircle", "○"], ["circle", "●"], ["emptyRect", "□"], ["rect", "■"], ["none", "없음"]])) + box("선", select("smooth", String(st.smooth), [["false", "직선"], ["true", "곡선"]])))
    + row("범례 설정", box("위치", select("legend", st.legend, LEGEND)) + box("글자 크기", select("legendSize", st.legendSize, LEGEND_FS)));
  if (type === "ngramnet") return nodeEdge(st, box("색상", color("edgeColor", st.edgeColor)) + box("화살표", steps("arrow", st.arrow)));
  if (type === "wordtree") return row("노드 설정", box("모양", select("symbol", st.symbol, [["emptyCircle", "○"], ["circle", "●"], ["emptyRect", "□"], ["rect", "■"]])))
    + row("색상 선택", ["ROOT", "EDGE 1", "EDGE 2"].map((t, i) => box(t, color("colors", st.colors[i], i))).join(""))
    + row("글자 설정", box("크기", select("fontSize", st.fontSize, FS)));
  if (type === "treemap") return row("차트 설정", box("모양", steps("radius", st.radius, 2)) + box("차트 색상", steps("palette", st.palette)))
    + row("그룹 색상", model.groups.map((g, k) => box(esc(g), `<input type="color" class="cv_color" data-group="${esc(g)}" value="${C.treemapColor(st, g, k)}" aria-label="${esc(g)} 색상">`)).join(""))
    + row("범례 설정", box("위치", select("legend", st.legend, LEGEND)) + box("글자 크기", select("legendSize", st.legendSize, LEGEND_FS)));
  const edges = box("색상", color("edgeColor", st.edgeColor)) + box("모양", steps("edgeType", st.edgeType)) + box("굵기", steps("edgeWidth", st.edgeWidth));
  if (type === "matrix") return nodeEdge(st, edges);
  return row("노드 설정", box("색상", (model.categories || []).map((k, i) => `<span class="choice_opt">${esc(k)}</span>${color("colors", st.colors[i % 16], i % 16)}`).join(""))
      + box("모양", select("nodeShape", st.nodeShape, SHAPES)) + box("크기", steps("nodeSize", st.nodeSize)))
    + row("엣지 설정", edges) + row("글자 설정", box("크기", select("fontSize", st.fontSize, FS)))
    + row("범례 설정", box("위치", select("legend", st.legend, LEGEND)) + box("글자 크기", select("legendSize", st.legendSize, LEGEND_FS)));
}
const SIZE_OPTS = [["100%", "기본"], ["100px", "100px"], ["200px", "200px"], ["300px", "300px"]];
const NUM = new Set(["fontSize", "legendSize", "egoFont", "max", "min", "tierFonts"]);

function bindSettings() {
  const opts = $("#cv_opts"), st = S[type];
  opts.onchange = async (e) => {
    const t = e.target;
    if (t.closest(".kw_box")) return;  // 키워드 선정 표는 따로
    if (t.name === "wc_mode") { st.mode = t.value; if (t.value === "shape") delete st.maskImage; return build(); }
    if (t.id === "wc_img" || t.id === "ego_word" || t.dataset.k === "w_pend" || t.dataset.k === "h_pend") return;
    if (t.dataset.group !== undefined) { st.groupColors = { ...st.groupColors, [t.dataset.group]: t.value }; return draw(); }
    const k = t.dataset.k;
    if (!k) return;
    let v = NUM.has(k) ? +t.value : t.value;
    if (k === "border" || k === "smooth") v = t.value === "true";
    if (k === "max" && v < st.min) { t.value = st.max; return ui.alert("최소값보다 크게 설정하세요."); }
    if (k === "min" && v > st.max) { t.value = st.min; return ui.alert("최대값보다 작게 설정하세요."); }
    if (t.dataset.i !== undefined) { st[k] = [...st[k]]; st[k][+t.dataset.i] = v; } else st[k] = v;
    if (k === "shape" && type === "wordcloud") { delete st.maskImage; st.border = false; }
    // 색 · 범례는 다시 그리기만, 나머지는 설정 칸까지 다시 그린다 (TEXTOM render / _rerender)
    if (t.type === "color" || k === "legend" || k === "legendSize") draw(); else build();
  };
  opts.onclick = (e) => {
    const b = e.target.closest("button");
    if (!b || b.closest(".kw_box")) return;
    if (b.dataset.preset !== undefined) {
      const set = C.CUSTOM_PRESETS[type][+b.dataset.preset];
      if (type === "ego") st.tiers = [...set]; else st.colors = [...set];
      return build();
    }
    if (b.dataset.v) { st[b.dataset.k] = +b.dataset.v; return build(); }
    if (b.id === "wc_size") { st.width = $("[data-k=w_pend]", opts).value; st.height = $("[data-k=h_pend]", opts).value; return draw(); }
    if (b.id === "wc_img_apply") return applyMask();
    if (b.id === "ego_apply") return applyEgo();
  };
  $("#ego_word", opts)?.addEventListener("keydown", (e) => e.key === "Enter" && applyEgo());
}
function applyEgo() {
  const w = $("#ego_word").value.trim();
  if (!w) return ui.alert("중심단어를 입력해주세요.");
  S.ego.ego = w;
  remodel();
}
function applyMask() {
  const f = $("#wc_img").files[0];
  if (!f || !/\.(jpe?g|png)$/i.test(f.name)) return ui.alert("JPG 또는 PNG 파일을 업로드해주세요.");
  const img = new Image();
  img.onload = () => { S.wordcloud.maskImage = img; S.wordcloud.imageName = f.name; build(); };
  img.src = URL.createObjectURL(f);
}

// 윤곽선: 마스크 이미지의 경계 픽셀을 겹친 캔버스에 그린다 (TEXTOM makeBinaryMask)
function drawOutline(img, colorHex) {
  const cv = $("#cv_outline"), w = cv.clientWidth, h = cv.clientHeight;
  Object.assign(cv, { width: w, height: h });
  const off = Object.assign(document.createElement("canvas"), { width: w, height: h }), oc = off.getContext("2d");
  oc.drawImage(img, 0, 0, w, h);
  const px = oc.getImageData(0, 0, w, h).data;
  let sum = 0, n = 0;
  for (let i = 0; i < px.length; i += 4) if (px[i + 3] > 240) { sum += (px[i] + px[i + 1] + px[i + 2]) / 3; n++; }
  const mean = n ? sum / n : 128, on = (x, y) => { const i = (y * w + x) * 4; return px[i + 3] > 240 && (px[i] + px[i + 1] + px[i + 2]) / 3 <= mean; };
  const ctx = cv.getContext("2d");
  ctx.fillStyle = colorHex;
  for (let y = 1; y < h - 1; y++) for (let x = 1; x < w - 1; x++) if (on(x, y) && (!on(x - 1, y) || !on(x + 1, y) || !on(x, y - 1) || !on(x, y + 1))) ctx.fillRect(x, y, 1, 1);
}
function clearOutline() { const cv = $("#cv_outline"); cv?.getContext("2d").clearRect(0, 0, cv.width, cv.height); }

/* ── 키워드 선정 (TEXTOM 공통 블록): 상위 N 선택 · N개 선택 / 총 N 개 · 정렬 · 행 체크 ── */
const sortBtn = (k) => `<button type="button" class="kw_sort" data-sort="${k}" title="정렬"><i class="fas fa-sort"></i></button>`;
function columns() {
  if (type === "line") return [`단어 ${sortBtn("word")}`, `선 <button type="button" class="kw_sort" id="kw_line_reset" title="모두 실선"><i class="fas fa-redo"></i></button>`, "색상"];
  if (type === "ngramnet") return ["단어1", "단어2", `빈도(건) ${sortBtn("freq")}`];
  if (type === "wordtree" || type === "matrix" || type === "network") return ["단어1", "단어2", "빈도(건)"];
  if (type === "treemap") return ["그룹", "단어", "빈도(건)"];
  return [`단어 ${sortBtn("word")}`, `빈도(건) ${sortBtn("freq")}`];
}
function cells(x) {
  if (type === "line") {
    const st = S.line;
    return [esc(x.name), select("lineType", st.lineTypes[x.name] || "solid", [["solid", "실선"], ["dashed", "파선"], ["dotted", "점선"]]).replace("<select", `<select data-line="${esc(x.name)}"`),
      `<input type="color" class="cv_color" data-linecolor="${esc(x.name)}" value="${st.lineColors[x.name] || C.LINE_COLORS[(x.no - 1) % 45]}" aria-label="선 색상">`];
  }
  if (type === "ngramnet" || type === "wordtree") return type === "ngramnet" ? [esc(x.source), esc(x.target), x.org] : [esc(x.group), esc(x.name), x.value];
  if (type === "matrix" || type === "network") return [esc(x.source), esc(x.target), x.org];
  if (type === "treemap") return [esc(x.group), esc(x.name), x.value];
  if (type === "ego") return [esc(x.name), x.weight];
  return [esc(x.name), x.value];
}
function keywordHtml() {
  const items = model.items, on = items.filter((x) => x.checked).length;
  return row("키워드 선정", `<div class="kw_box"><p class="select_box">상위 ${select("kw_n", 10, [10, 20, 30, 40, 50].map((n) => [n, `${n}개`]))} 단어 <button type="button" class="btn violet sm" id="kw_pick">선택</button></p>
    <div class="kw_count"><b>${on}</b>개 선택 / 총 <b>${items.length}</b> 개</div>
    <div class="kw_scroll"><table class="tbl02 kw_tbl"><thead><tr><th class="ck"><input type="checkbox" id="kw_all" checked aria-label="전체 선택"></th>${columns().map((c) => `<th>${c}</th>`).join("")}</tr></thead>
      <tbody>${items.map((x, i) => `<tr><td class="ck"><input type="checkbox" data-row="${i}" ${x.checked ? "checked" : ""} aria-label="선택"></td>${cells(x).map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")
        || `<tr><td colspan="${columns().length + 1}" class="no_list">데이터가 없습니다.</td></tr>`}</tbody></table></div></div>`);
}
function bindKeywords() {
  const kb = $(".kw_box");
  if (!kb) return;
  kb.addEventListener("change", (e) => {
    const t = e.target;
    if (t.dataset.row !== undefined) { model.items[+t.dataset.row].checked = t.checked; return build(); }
    if (t.id === "kw_all") { model.items.forEach((x) => (x.checked = t.checked)); return t.checked ? build() : refreshCount(); }
    if (t.dataset.line) { S.line.lineTypes = { ...S.line.lineTypes, [t.dataset.line]: t.value }; return draw(); }
    if (t.dataset.linecolor) { S.line.lineColors = { ...S.line.lineColors, [t.dataset.linecolor]: t.value }; return draw(); }
  });
  kb.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.id === "kw_pick") { const n = +$("[data-k=kw_n]", kb).value; model.items.forEach((x, i) => (x.checked = i < n)); return build(); }
    if (b.id === "kw_line_reset") { S.line.lineTypes = {}; return build(); }
    if (b.dataset.sort) {
      const k = b.dataset.sort;
      sorts[k] = sorts[k] === "asc" ? "desc" : "asc";
      const val = (x) => x.org ?? x.weight ?? x.value, dir = sorts[k] === "asc" ? 1 : -1;
      model.items = [...base].sort((a, b2) => dir * (k === "freq" ? val(a) - val(b2) : String(a.name ?? a.source).localeCompare(String(b2.name ?? b2.source))));
      return build();
    }
  });
}
function refreshCount() {  // TEXTOM: 머리 체크박스로 모두 풀면 0 개로 보이고, 그림도 비운다
  $(".kw_count b").textContent = model.items.filter((x) => x.checked).length;
  $$(".kw_tbl tbody input[data-row]").forEach((c) => (c.checked = false));
  draw();
}
