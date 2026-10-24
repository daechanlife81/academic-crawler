// ECharts 옵션 빌더 (DOM 없음). 분석 콘솔과 커스터마이징, CLI viz 가 같이 쓴다.
// data 는 [{name, value}] 또는 {nodes, links}. s 는 시각화 설정.

export const PALETTES = {
  기본: ["#675386", "#52c2d4", "#8f7cda", "#668cde", "#e8a33d", "#d9665b", "#5cae7e", "#332845", "#c77dba", "#3d8fb3"],
  보라: ["#332845", "#4b3a6b", "#675386", "#7f68a6", "#8f7cda", "#a99be2", "#c3b8ec"],
  청록: ["#0f5f6b", "#1c8494", "#2aa4b6", "#52c2d4", "#7fd3e0", "#a8e2eb"],
  따뜻함: ["#8c2f39", "#b23a48", "#e0665b", "#f28f3b", "#f6b85a", "#c8553d"],
  흑백: ["#111111", "#333333", "#555555", "#777777", "#999999"],
};
const FONT = "Nanum Gothic, Apple SD Gothic Neo, sans-serif";
const pal = (s) => PALETTES[s?.palette] || PALETTES.기본;
const label = (v) => (typeof v === "number" && !Number.isInteger(v) ? v.toFixed(3) : Number(v).toLocaleString());
// 함수 formatter 의 툴팁은 ECharts 가 innerHTML 로 넣으므로 단어·노드 이름을 이스케이프한다 ("{b}" 문자열 템플릿은 ECharts 가 알아서 한다).
// util.js 의 esc 와 같다. cli.py 가 이 파일을 HTML 에 그대로 끼워 넣으므로 import 하지 않는다
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

// TEXTOM 워드클라우드 기본값·선택지
export const WC_SHAPES = { circle: "기본", triangle: "삼각형", square: "사각형", diamond: "다이아몬드형", pentagon: "오각형", star: "별형" };
export const WC_FONTS = { 기본: FONT, 나눔스퀘어라운드: "NanumSquareRound", 나눔고딕: "Nanum Gothic", 에이투지체: "A2Z, sans-serif",
  "Cafe24 PRO SLIM": "Cafe24ProSlim, sans-serif", 김정철명조: "KimjungchulMyungjo, serif" };
export const WC_PRESETS = [["#411676", "#17c8d5", "#a1a1a1"], ["#dc3eaa", "#77a2e7", "#a4a7ab"], ["#f75d45", "#fab725", "#a4a7ab"], ["#333333", "#808080", "#aeb1b5"]];

export function wordcloud(data, s = {}) {
  const colors = pal(s), tiers = s.colors;  // tiers = [상, 중, 하] (빈도 순위 3등분)
  const n = data.length, rank = new Map([...data].sort((a, b) => b.value - a.value).map((d, i) => [d.name, i]));
  const tierColor = (name) => tiers[Math.min(2, Math.floor((rank.get(name) ?? 0) / Math.max(1, Math.ceil(n / 3))))];
  const series = {
    type: "wordCloud", shape: s.shape || "circle", gridSize: s.gap ?? 6, sizeRange: [s.minSize ?? 12, s.maxSize ?? 60],
    rotationRange: s.rotate ? [-90, 90] : [0, 0], rotationStep: 45, left: "center", top: "center",
    width: s.width ? `${s.width}` : "96%", height: s.height ? `${s.height}` : "96%", drawOutOfBound: false,
    textStyle: { fontFamily: WC_FONTS[s.font] || FONT, fontWeight: { 1: 400, 2: 700, 3: 900 }[s.weight] || 800,
      color: (p) => (tiers ? tierColor(p.name) : colors[p.dataIndex % colors.length]) },
    emphasis: { textStyle: { shadowBlur: 6, shadowColor: "#0003" } },
    data,
  };
  if (s.maskImage) { series.maskImage = s.maskImage; series.keepAspect = true; }
  const o = { tooltip: { formatter: (p) => `${esc(p.name)}: ${label(p.value)}` }, series: [series] };
  if (s.maskImage && s.outline) o.graphic = [{ type: "image", left: "center", top: "center", z: -1, style: { image: s.maskImage, opacity: 0.15, width: 300 } }];
  return o;
}

export function bubble(data, s = {}) {
  const colors = pal(s), max = Math.max(...data.map((d) => d.value), 1);
  const style = (c, i) => s.shape === "empty" ? { color: "#fff", borderColor: c, borderWidth: 2 }
    : s.shape === "3d" ? { color: { type: "radial", x: 0.35, y: 0.35, r: 0.8, colorStops: [{ offset: 0, color: "#fff" }, { offset: 1, color: c }] } }
    : { color: c, opacity: 0.92 };
  return {
    tooltip: { formatter: (p) => `${esc(p.name)}: ${label(p.value)}` },
    series: [{
      type: "graph", layout: "force", roam: true, force: { repulsion: s.repulsion ?? 140, gravity: 0.2, edgeLength: 10 },
      label: { show: true, fontFamily: FONT, fontWeight: 700, color: s.shape === "empty" ? (s.color || colors[0]) : s.shape === "3d" ? "#333" : "#fff", fontSize: s.fontSize ?? 12, overflow: "truncate" },
      data: data.map((d, i) => ({ ...d, symbolSize: (s.minSize ?? 24) + ((s.maxSize ?? 110) - (s.minSize ?? 24)) * Math.sqrt(d.value / max),
        itemStyle: style(s.color || colors[i % colors.length], i) })),
    }],
  };
}

export function bar(data, s = {}) {
  const colors = pal(s), horizontal = s.horizontal ?? true;
  const sorted = s.order === "asc" ? data.slice().sort((a, b) => a.value - b.value) : s.order === "desc" ? data.slice().sort((a, b) => b.value - a.value) : data;
  const rows = horizontal ? sorted.slice().reverse() : sorted;
  const cat = { type: "category", data: rows.map((d) => d.name), axisLabel: { fontFamily: FONT, interval: 0, fontSize: s.fontSize ?? 12, rotate: horizontal ? 0 : 40 }, axisTick: { show: false } };
  const val = { type: "value", splitLine: { lineStyle: { color: "#eee" } }, axisLabel: { fontFamily: FONT, show: s.valueAxis !== false } };
  const grad = s.gradient && { type: "linear", x: 0, y: horizontal ? 0 : 1, x2: horizontal ? 1 : 0, y2: 0, colorStops: [{ offset: 0, color: s.gradient[0] }, { offset: 1, color: s.gradient[1] }] };
  const radius = s.radius === "square" ? 0 : s.radius === "round" ? (horizontal ? [0, 20, 20, 0] : [20, 20, 0, 0]) : 0;
  return {
    grid: { left: 10, right: 50, top: s.legend === "top" ? 36 : 16, bottom: s.legend === "bottom" ? 36 : 10, containLabel: true },
    tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
    legend: s.legend ? { [s.legend]: 4, data: [s.seriesName || "빈도"], textStyle: { fontFamily: FONT } } : undefined,
    xAxis: horizontal ? val : cat, yAxis: horizontal ? cat : val,
    series: [{ name: s.seriesName || "빈도", type: "bar", barMaxWidth: { 1: 14, 2: 24, 3: 40 }[s.thickness] || 28,
      data: rows.map((d, i) => ({ value: d.value, itemStyle: { borderRadius: radius, color: grad || (s.multi ? colors[i % colors.length] : colors[0]) } })),
      label: { show: s.labels ?? true, position: horizontal ? "right" : "top", fontSize: 11, formatter: (p) => label(p.value) } }],
  };
}

// nodes [{name, value, group?}], links [{source, target, value}]
// 처음엔 강한 연결 n개 정도만 보이는 하한
export function edgeThreshold(links, n = 80) {
  const v = links.map((l) => l.value).sort((a, b) => b - a);
  return v.length > n ? v[n - 1] : 0;
}

export function network(g, s = {}) {
  const colors = pal(s), minEdge = s.minEdge ?? edgeThreshold(g.links);
  const links = g.links.filter((l) => l.value >= minEdge);
  const maxV = Math.max(...g.nodes.map((n) => n.value), 1), maxL = Math.max(...links.map((l) => l.value), 1);
  const groups = [...new Set(g.nodes.map((n) => n.group ?? 0))];
  return {
    tooltip: { formatter: (p) => (p.dataType === "edge" ? `${esc(p.data.source)} — ${esc(p.data.target)}: ${label(p.data.value)}` : `${esc(p.name)}: ${label(p.value)}`) },
    legend: groups.length > 1 ? { data: groups.map(String), top: 4, textStyle: { fontFamily: FONT } } : undefined,
    series: [{
      type: "graph", layout: s.layout || "force", circular: { rotateLabel: true }, roam: true, draggable: true, zoom: s.layout === "circular" ? 1 : 0.8,
      top: 40, bottom: 30, left: 50, right: 50,
      force: { repulsion: s.repulsion ?? (g.nodes.length < 15 ? 900 : 300), edgeLength: g.nodes.length < 15 ? [120, 260] : [60, 180], gravity: 0.1 },
      categories: groups.map((gname, i) => ({ name: String(gname), itemStyle: { color: colors[i % colors.length] } })),
      label: { show: true, position: "right", fontFamily: FONT, fontWeight: 700, fontSize: s.fontSize ?? 12, textBorderColor: "#fff", textBorderWidth: 3 },
      symbol: s.nodeShape || "circle", edgeSymbol: s.arrow ? ["none", "arrow"] : ["none", "none"], edgeSymbolSize: [0, { 1: 6, 2: 10, 3: 14 }[s.arrow] || 8],
      data: g.nodes.map((n) => ({ name: n.name, value: n.value, category: groups.indexOf(n.group ?? 0),
        ...(s.nodeColor && groups.length < 2 ? { itemStyle: { color: s.nodeShape?.startsWith("empty") ? "#fff" : s.nodeColor, borderColor: s.nodeColor, borderWidth: 2 } } : {}),
        symbolSize: ({ 1: 0.6, 2: 1, 3: 1.4 }[s.nodeSize] || 1) * ((s.minNode ?? 8) + ((s.maxNode ?? 40) - (s.minNode ?? 8)) * Math.sqrt(n.value / maxV)) })),
      links: links.map((l) => ({ ...l, lineStyle: { width: 0.5 + (s.edgeWidth ?? 5) * (l.value / maxL), color: s.edgeColor || "#9a92ad", opacity: 0.3 + 0.5 * (l.value / maxL), curveness: s.layout === "circular" ? 0.25 : 0.05 } })),
      emphasis: { focus: "adjacency", lineStyle: { color: colors[0], opacity: 1 } },
    }],
  };
}

// 매트릭스 표 {columns:["word", w1..], rows:[[w, n..]]} → 그래프
export function matrixGraph(t) {
  const words = t.rows.map((r) => String(r[0]));
  const links = [];
  t.rows.forEach((r, i) => r.slice(1).forEach((v, j) => { if (j > i && +v > 0) links.push({ source: words[i], target: words[j], value: +v }); }));
  const strength = Object.fromEntries(words.map((w) => [w, 0]));
  links.forEach((l) => { strength[l.source] += l.value; strength[l.target] += l.value; });
  return { nodes: words.map((w) => ({ name: w, value: strength[w] })), links };
}

// "a b" n-gram 표 → 연결망 (앞 단어 → 뒤 단어)
export function ngramGraph(data) {
  const links = {}, w = {};
  data.forEach((d) => {
    const parts = d.name.split(" ");
    for (let i = 0; i < parts.length - 1; i++) {
      if (parts[i] === parts[i + 1]) continue;
      const k = `${parts[i]}\t${parts[i + 1]}`;
      links[k] = (links[k] || 0) + d.value;
    }
    parts.forEach((p) => (w[p] = (w[p] || 0) + d.value));
  });
  return { nodes: Object.entries(w).map(([name, value]) => ({ name, value })),
    links: Object.entries(links).map(([k, value]) => { const [source, target] = k.split("\t"); return { source, target, value }; }) };
}

/* ── 커스터마이징 10종 (TEXTOM custom_visual 의 visual_graph.js · visual_option.js · visual_base.js 를 옮김) ──
   웹 커스터마이징 화면과 CLI viz 가 같이 쓴다. 입력은 시각화 파일의 행 (머리글 구분 없음) */
export const CUSTOM_TYPES = { wordcloud: "워드클라우드", bar: "바차트", ego: "에고네트워크", pie: "파이차트", line: "라인차트",
  ngramnet: "N-gram 네트워크", wordtree: "1-way 워드트리", treemap: "트리맵", matrix: "매트릭스", network: "네트워크" };
export const CUSTOM_EDGE = ["ego", "ngramnet", "wordtree", "matrix", "network"];  // 첫 행(word1, word2, weight)을 건너뛰는 엣지리스트 형식
export const CUSTOM_NET = ["ego", "matrix", "network"];  // 서버가 노드 좌표·군집을 계산하는 형식
export const PIE_PALETTES = {
  1: ["#d0c5e2", "#b8add7", "#7e78b8", "#4d91ce", "#6aade4", "#7ebde8", "#88c9ef", "#b5d2f0", "#baccda", "#c3d7de", "#d4e4ef", "#b1d6df", "#a3bcda", "#8ba9db", "#5a77bb",
    "#5b56bf", "#6e5dd9", "#6771dc", "#6794dc", "#67b7dc", "#b1baeb", "#afa3e5", "#9c8ed7", "#d78ec7", "#cb61b4", "#c174cb", "#d289dc", "#db9de3", "#c39ce3", "#c5adeb"],
  2: ["#26a0a7", "#06b3b0", "#5cc6c4", "#a3ddde", "#9fd6b9", "#7fc6a1", "#79d6a0", "#c4e57b", "#f9ec85", "#fcb827", "#f6a93e", "#ec8f5e", "#fc9d63", "#ffb26f", "#ffcf9d",
    "#f1e088", "#f1eb90", "#c9d578", "#9fbb73", "#658c58", "#7bb667", "#92d67b", "#d8eb81", "#f0f5a6", "#f2eaa6", "#f3dc9e", "#f2c78e", "#f0ac82", "#74b7bb", "#5dced5"],
  3: ["#ffa9a2", "#ff8d84", "#f6695e", "#e85854", "#ff6946", "#ff7d1d", "#ffad33", "#fccb38", "#fae269", "#d0db64", "#a2cf6e", "#70bf73", "#47b78c", "#71d6bd", "#43c9db",
    "#47b9ed", "#42a1eb", "#727fc8", "#7c5ed6", "#9862db", "#a578e8", "#c485e6", "#e28aea", "#fd82c7", "#ff6e9f", "#ee5086", "#de3973", "#916f5d", "#8097a2", "#999999"],
};
export const LINE_COLORS = ["#5470C6", "#91CC75", "#EE6666", "#EEC85A", "#64B5CD", "#BDDA33", "#FAA43A", "#F17CB0", "#DAA038", "#5D7092", "#ee5086", "#727fc8", "#e28aea",
  "#f6695e", "#e85854", "#9E0142", "#D53E4F", "#F46D43", "#FDAE61", "#FEE08B", "#FFFFBF", "#E6F598", "#ABDDA4", "#66C2A5", "#3288BD", "#1A9850", "#91CF60", "#D9EF8B",
  "#FFC07E", "#F6BCD0", "#C49C94", "#8C6D8C", "#7A7A7A", "#CED9E0", "#ABC4FF", "#569ED3", "#C6E0B4", "#D3D3D3", "#FFD92F", "#5A5A5A", "#5BFF33", "#4A9999", "#4E5C86",
  "#799F0C", "#B7D4F4"];
export const NETWORK_COLORS = ["#a47dd3", "#b7ddf5", "#bfead0", "#e2ea97", "#f9d5d2", "#ffbbe1", "#ffb3a3", "#daccf5", "#eec599", "#ab8d7e", "#95a3aa", "#db6a79",
  "#f09a5a", "#f3de77", "#73ae96", "#8589e0"];
export const CUSTOM_PRESETS = {
  wordcloud: WC_PRESETS,
  bar: [["#573e75", "#42bcc5"], ["#e5699f", "#59a2cb"], ["#f16d59", "#fcc03c"], ["#454545", "#aeb1b5"]],
  ego: [["#463759", "#3a9890", "#a4eaef"], ["#dc3eaa", "#77a2e7", "#a4a7ab"], ["#f75d45", "#fab725", "#a4a7ab"], ["#333333", "#808080", "#aeb1b5"]],
};
// TEXTOM VSOption 기본값 (↻ 재설정 값)
export const CUSTOM_DEFAULTS = {
  wordcloud: { mode: "shape", shape: "", border: false, width: "100%", height: "100%", font: "기본", max: 70, min: 15, weight: 1, colors: ["#411676", "#17C8D5", "#A1A1A1"] },
  bar: { dir: "vertical", sort: "desc", shape: "round", width: 1, colors: ["#573e75", "#42bcc5"] },
  ego: { ego: "", egoColor: "#000000", tiers: ["#463759", "#3a9890", "#a4eaef"], egoFont: 14, tierFonts: [14, 14, 14] },
  pie: { shape: "2d", width: 1, fontSize: 14, palette: 1, legend: "top", legendSize: 12 },
  line: { symbol: "emptyCircle", smooth: false, legend: "top", legendSize: 12, lineTypes: {}, lineColors: {} },
  ngramnet: { nodeColor: "#ff6e9f", nodeShape: "circle", nodeSize: 1, edgeColor: "#999999", arrow: 1, fontSize: 14 },
  wordtree: { symbol: "emptyCircle", colors: ["#f6695e", "#f6695e", "#f6695e"], fontSize: 14 },
  treemap: { radius: 1, palette: 1, groupColors: {}, legend: "top", legendSize: 12 },
  matrix: { nodeColor: "#f6695e", nodeShape: "circle", nodeSize: 1, edgeColor: "#ff8d84", edgeType: 1, edgeWidth: 1, fontSize: 14 },
  network: { colors: NETWORK_COLORS, nodeShape: "circle", nodeSize: 1, edgeColor: "#BBBBBB", edgeType: 1, edgeWidth: 1, fontSize: 14, legend: "top", legendSize: 12 },
};

// 행 → 선택 목록 모델. items 의 checked 가 '키워드 선정' 표의 체크다 (TEXTOM limitCount: 50 · 30, 라인·N-gram·매트릭스·네트워크는 전부)
// net = 서버가 계산한 {data_list:[{name,x,y,category}], edge_list:[{source,target,value}]} (에고·매트릭스·네트워크)
export function customModel(type, rows, net, egoWord) {
  rows = (rows || []).filter((r) => r && r.length > 1 && r[0] !== null && r[0] !== "");
  if (CUSTOM_EDGE.includes(type)) rows = rows.slice(1);
  if (type === "wordcloud" || type === "bar" || type === "pie") return { items: rows.map((r, i) => ({ no: i + 1, name: String(r[0]), value: ~~r[1], checked: i < 50 })) };
  if (type === "line") {
    const axis = [], names = [], cell = {};
    rows.forEach((r) => {
      const n = String(r[0]), x = String(r[1]);
      if (!axis.includes(x)) axis.push(x);
      if (!names.includes(n)) names.push(n);
      cell[`${n}\t${x}`] = r[2];
    });
    return { axis, items: names.map((name, i) => ({ no: i + 1, name, data: axis.map((x) => cell[`${name}\t${x}`] ?? 0), checked: true })) };
  }
  if (type === "ngramnet") {
    const e = rows.map((r) => ({ source: String(r[0]), target: String(r[1]), org: ~~r[2] }));
    const [lo, hi] = range(e.map((x) => x.org));
    return { items: e.slice(0, 50).map((x, i) => ({ ...x, no: i + 1, value: hi > lo ? ((x.org - lo) / (hi - lo)) * 100 + 10 : 10, checked: true })) };
  }
  if (type === "wordtree" || type === "treemap") {  // 1-way: A 부모 · B 자식 · C 가중치, 트리맵: A 단어 · B 빈도 · C 그룹
    const groups = [], items = [];
    rows.forEach((r) => {
      const tree = type === "wordtree", group = String(tree ? r[0] : r[2]);
      if (!groups.includes(group)) groups.push(group);
      items.push({ group, name: String(tree ? r[1] : r[0]), value: tree ? ~~r[2] : Number(r[1]) || 0 });
    });
    items.sort((a, b) => groups.indexOf(a.group) - groups.indexOf(b.group));  // 그룹 순서대로 번호를 매긴다
    return { groups, items: items.map((x, i) => ({ ...x, no: i + 1, checked: i < 30 })) };
  }
  if (!net?.data_list?.length) return { items: [], nodes: [] };
  if (type === "ego") {  // 에고 = 입력한 단어 또는 첫 단어, 알터 = 에고에서 나가는 연결 (가중치 큰 순)
    const ego = egoWord || net.data_list[0].name, seen = new Set([ego]), alters = [];
    net.edge_list.forEach((e) => { if (e.source === ego && !seen.has(e.target)) { seen.add(e.target); alters.push({ name: e.target, weight: e.value }); } });
    const kept = alters.slice(0, 49).map((a, i) => ({ ...a, no: i + 1, checked: i < 30 })).sort((a, b) => b.weight - a.weight);
    return { ego, items: kept };
  }
  const e = net.edge_list.map((x) => ({ source: String(x.source), target: String(x.target), org: +x.value || 0 }));
  const [lo, hi] = range(e.map((x) => x.org));
  const categories = [...new Set(net.data_list.map((n) => String(n.category)))].sort((a, b) => a - b);
  return { nodes: net.data_list, categories, items: e.map((x, i) => ({ ...x, no: i + 1, value: hi > lo ? ((x.org - lo) / (hi - lo)) * 100 + 10 : 10, checked: true })) };
}

let measureCtx;
const textW = (text, size) => {  // TEXTOM: canvas measureText(`${size}px sans-serif`)
  measureCtx ??= document.createElement("canvas").getContext("2d");
  measureCtx.font = `${size}px sans-serif`;
  return measureCtx.measureText(text).width;
};
const rgb = (hex) => { const h = hex.replace("#", ""), f = h.length === 3 ? h.split("").map((c) => c + c).join("") : h; return [0, 2, 4].map((k) => parseInt(f.slice(k, k + 2), 16)); };
const brightness = (hex) => { const [r, g, b] = rgb(hex); return (0.299 * r + 0.587 * g + 0.114 * b) / 255; };
const tint = (hex) => `rgb(${rgb(hex).map((c) => Math.round(c + (255 - c) * 0.8)).join(",")})`;
const isWhite = (hex) => /^#?(fff|ffffff)$/i.test(hex);
const EDGE_TYPES = { 1: "solid", 2: "dashed", 3: "dotted" };
const SIZES = { 1: 10, 2: 15, 3: 20 };
// TEXTOM 노드 모양 ●○■□: 빈 모양은 80% 옅은 채움 + 테두리, ■ 는 둥근 사각형 안에 글자 (밝은 색이면 검은 글자)
function shapedNodes(nodes, shape, colorOf, size, fs, rect) {
  return nodes.map((n) => {
    const c = colorOf(n), white = isWhite(c);
    if (shape === "circle") return { ...n, symbol: "circle", symbolSize: size, itemStyle: { color: c, ...(white ? { borderColor: "#dddddd", borderWidth: 1 } : {}) } };
    if (shape === "emptyCircle") return { ...n, symbol: "circle", symbolSize: size, itemStyle: { color: tint(c), borderColor: c, borderWidth: 1 } };
    const box = rect(textW(n.name, fs), size);
    if (shape === "roundRect") {
      const dark = brightness(c) <= 0.8;
      return { ...n, symbol: PILL, symbolSize: box, itemStyle: { color: c, ...(white ? { borderColor: "#dddddd", borderWidth: 1 } : {}) },
        label: { position: "inside", color: dark ? "#fff" : "#000", textBorderColor: "#fff", textBorderWidth: dark ? 0 : 1 } };
    }
    return { ...n, symbol: PILL, symbolSize: box, itemStyle: { color: tint(c), borderColor: c, borderWidth: 1 }, label: { position: "inside", color: "#000", textBorderColor: "#fff", textBorderWidth: 1 } };
  });
}
const netLabel = (fs) => ({ show: true, position: "right", formatter: "{b}", fontSize: +fs, color: "#000", textBorderColor: "#fff", textBorderWidth: 1, fontFamily: FONT });
const EGO_PATH = "path://M120 0 Q200 0 280 0 C360 0 400 30 400 60 C400 90 360 120 280 120 Q200 120 120 120 C40 120 0 90 0 60 C0 30 40 0 120 0 Z";

// 모델 + 설정 → ECharts 옵션 (파이차트는 customPie)
export function customOption(type, model, st) {
  const sel = model.items.filter((x) => x.checked);
  if (type === "wordcloud") {
    const obj = {};
    sel.forEach((x) => (obj[x.name] = x.value));  // 같은 단어는 마지막 값
    const data = Object.entries(obj).map(([name, value]) => ({ name, value })).sort((a, b) => b.value - a.value);
    const n = data.length, t1 = Math.floor(n / 3), t2 = Math.floor(n / 1.5);
    const series = { type: "wordCloud", shape: st.shape || "circle", keepAspect: false, width: st.width, height: st.height, sizeRange: [+st.min, +st.max],
      rotationRange: [0, 0], gridSize: 25, drawOutOfBound: false, shrinkToFit: true, left: "center", top: "center",
      textStyle: { fontFamily: WC_FONTS[st.font] || FONT, fontWeight: { 1: 700, 2: 400, 3: 300 }[st.weight], color: (p) => st.colors[p.dataIndex < t1 ? 0 : p.dataIndex < t2 ? 1 : 2] },
      data };
    if (st.maskImage) series.maskImage = st.maskImage;
    return { tooltip: { show: true, formatter: (p) => `<b>${esc(p.name)}</b> (${p.value})` }, series: [series] };
  }
  if (type === "bar") {
    const h = st.dir === "horizontal", vals = sel.map((x) => x.value);
    const cat = { type: "category", axisLabel: { interval: "auto", fontSize: 13, rotate: 30 }, axisTick: { alignWithLabel: true } };
    return { tooltip: {},
      dataset: [{ dimensions: ["name", "value"], source: sel.map((x) => [x.name, x.value]) }, { transform: { type: "sort", config: { dimension: "value", order: st.sort } } }],
      xAxis: h ? { type: "value" } : cat, yAxis: h ? cat : [{ type: "value", alignTicks: true }],
      series: [{ type: "bar", datasetIndex: 1, barWidth: { 1: "50%", 2: "70%", 3: "90%" }[st.width], encode: h ? { y: "name", x: "value" } : { x: "name", y: "value" },
        itemStyle: { borderRadius: st.shape === "round" ? (h ? [0, 50, 50, 0] : [50, 50, 0, 0]) : 0 } }],
      visualMap: { show: false, type: "continuous", seriesIndex: 0, dimension: 1, min: Math.min(...vals), max: Math.max(...vals), inRange: { color: [st.colors[1], st.colors[0]] } } };
  }
  if (type === "line") {
    return { title: { left: "center" }, tooltip: { trigger: "axis" },
      legend: { top: st.legend, textStyle: { fontSize: +st.legendSize, fontFamily: FONT }, ...(st.symbol === "none" ? { icon: "path://M96 300H475V340H96Z" } : {}) },
      xAxis: { type: "category", splitLine: { show: false }, data: model.axis }, grid: { left: "3%", right: "3%", containLabel: true }, yAxis: { minorSplitLine: { show: true } },
      series: sel.map((x) => ({ name: x.name, type: "line", symbolSize: 7, data: x.data, symbol: st.symbol, smooth: !!st.smooth,
        itemStyle: { color: st.lineColors[x.name] || LINE_COLORS[(x.no - 1) % 45] }, lineStyle: { type: st.lineTypes[x.name] || "solid" } })) };
  }
  if (type === "ngramnet") {
    const [lo, hi] = range(sel.map((x) => x.value));
    const links = sel.map((x) => { const w = hi > lo ? ((x.value - lo) / (hi - lo)) * 10 + 1 : 1; return { source: x.source, target: x.target, org: x.org, lineStyle: { width: w, cap: "round" }, symbolSize: w + 10 }; });
    const nodes = [...new Set(sel.flatMap((x) => [x.source, x.target]))].map((name) => ({ name, category: 0 }));
    return { tooltip: { formatter: (p) => (p.dataType === "edge" ? `${esc(p.data.source)} > ${esc(p.data.target)} (<strong>${p.data.org}</strong>)` : esc(p.name)) },
      series: [{ name: "ngram graph", type: "graph", layout: "force", force: { repulsion: 100, gravity: 1, friction: 0.1 }, categories: [{ name: "A" }, { name: "B" }],
        roam: true, draggable: true, zoom: 100 / (links.length + 10), label: netLabel(st.fontSize), lineStyle: { color: st.edgeColor },
        emphasis: { focus: "adjacency", lineStyle: { width: 10 } }, edgeSymbol: ["none", { 1: "arrow", 2: "triangle", 3: "diamond" }[st.arrow]],
        data: shapedNodes(nodes, st.nodeShape, () => st.nodeColor, SIZES[st.nodeSize], st.fontSize, (w, s) => [Math.max(w / 2, 15), s]), links }] };
  }
  if (type === "wordtree") {
    const [c1, c2, c3] = st.colors;
    const children = model.groups.map((g) => {
      const cs = sel.filter((x) => x.group === g);
      return cs.length ? { name: g, value: cs.reduce((a, x) => a + x.value, 0), lineStyle: { color: c2 }, itemStyle: { color: c2 },
        children: cs.map((x) => ({ name: x.name, value: x.value, lineStyle: { color: c3 }, itemStyle: { color: c3 } })) } : null;
    }).filter(Boolean);
    return { tooltip: { trigger: "item", triggerOn: "mousemove" },
      series: [{ type: "tree", data: [{ name: "ROOT", itemStyle: { color: c1 }, children }], top: "1%", left: "10%", bottom: "1%", right: "20%", roam: true,
        symbol: st.symbol, symbolSize: 7, label: { position: "left", verticalAlign: "middle", align: "right", fontSize: +st.fontSize, fontFamily: FONT },
        leaves: { label: { position: "right", verticalAlign: "middle", align: "left" } }, emphasis: { focus: "descendant" }, expandAndCollapse: true,
        animationDuration: 550, animationDurationUpdate: 750 }] };
  }
  if (type === "treemap") {
    const data = model.groups.map((g, k) => {
      const cs = sel.filter((x) => x.group === g);
      if (!cs.length) return null;
      const color = treemapColor(st, g, k), sum = cs.reduce((a, x) => a + x.value, 0), txt = brightness(color) > 0.8 ? "#000000" : "#ffffff";
      return { name: `${g}\n(${sum})`, value: sum, itemStyle: { color }, children: cs.map((x) => ({ name: `${x.name}\n(${x.value})`, value: x.value, label: { color: txt } })) };
    }).filter(Boolean);
    return { tooltip: { formatter: "{b}" },
      series: [{ type: "treemap", data, label: { show: true, fontSize: 12, fontFamily: FONT }, itemStyle: { borderRadius: st.radius === 2 ? 10 : 0, gapWidth: 1 },
        breadcrumb: { top: st.legend, height: 34, itemStyle: { color: "#E6E6E6", textStyle: { color: "#777777", fontSize: +st.legendSize } },
          emphasis: { itemStyle: { textStyle: { color: "#fff", fontSize: +st.legendSize } } } } }] };
  }
  if (type === "ego") {
    if (!sel.length) return { series: [] };
    const fonts = st.tierFonts.map(Number), seg = Math.floor((sel.length + 1) / 3), [lo, hi] = range(sel.map((x) => x.weight));
    const ec = st.egoColor, ef = +st.egoFont, [r, g, b] = rgb(ec), white = isWhite(ec);
    const data = [{ id: model.ego, name: model.ego, symbol: EGO_PATH, symbolSize: [Math.max(textW(model.ego, ef) / 3, 15), 10],
      itemStyle: { color: ec, borderColor: white ? "rgba(153,153,153,0.3)" : `rgba(${r}, ${g}, ${b}, 0.3)`, borderWidth: white ? 7 : 15 },
      label: { textBorderColor: ec, textBorderWidth: 2, fontWeight: 900, fontSize: ef } }];
    const links = [];
    sel.forEach((x, k) => {  // 에고를 포함한 순번으로 3등분: 상 · 중상 · 중
      const i = k + 1, t = i < seg ? 0 : i < 2 * seg ? 1 : 2, c = st.tiers[t], f = fonts[t], w = isWhite(c);
      data.push({ id: x.name, name: x.name, value: x.weight, symbolSize: [Math.max(textW(x.name, f) / 3, 15), 10],
        itemStyle: { color: c, ...(w ? { borderColor: "#ddd", borderWidth: 1 } : {}) }, label: { textBorderColor: c, textBorderWidth: 2, fontSize: f } });
      links.push({ source: model.ego, target: x.name, value: x.weight, lineStyle: { color: w ? "#ddd" : c, width: hi > lo ? 1 + ((x.weight - lo) * 9) / (hi - lo) : 1 } });
    });
    return { tooltip: {},
      series: [{ type: "graph", layout: "force", force: { initLayout: "circular", repulsion: 75, gravity: 0.75, friction: 0.1 }, zoom: 5, roam: true, draggable: true,
        symbol: PILL, label: { show: true, position: "inside", fontFamily: "Nanum Gothic" }, emphasis: { focus: "adjacency", lineStyle: { width: 10 } }, data, links }] };
  }
  const size = SIZES[st.nodeSize];
  if (type === "matrix") {
    const links = sel.filter((x) => x.value > 0).map((x) => ({ source: x.source, target: x.target, org: x.org }));
    return { tooltip: { formatter: (p) => (p.dataType === "edge" ? `${esc(p.data.source)} > ${esc(p.data.target)} <strong>(${p.data.org})</strong>` : "") },
      series: [{ type: "graph", layout: "none", zoom: 1, roam: true, draggable: true, label: netLabel(st.fontSize),
        lineStyle: { color: st.edgeColor, curveness: 0.3, width: { 1: 3, 2: 6, 3: 9 }[st.edgeWidth], type: EDGE_TYPES[st.edgeType] }, emphasis: { focus: "adjacency", lineStyle: { width: 10 } },
        data: shapedNodes(model.nodes.map((n) => ({ name: n.name, x: n.x, y: n.y })), st.nodeShape, () => st.nodeColor, size, st.fontSize, (w, s) => [Math.max(w + 5, 35), s * 2]), links }] };
  }
  // network: 서버 군집 색 · 엣지 굵기 [2,4] · [4,8] · [6,12]
  const cats = model.categories, [w0, w1] = { 1: [2, 4], 2: [4, 8], 3: [6, 12] }[st.edgeWidth], [lo, hi] = range(sel.map((x) => x.org));
  const nodes = model.nodes.map((n) => ({ name: n.name, x: n.x * 100, y: n.y * 100, category: cats.indexOf(String(n.category)) }));
  return { legend: [{ top: st.legend, data: cats, textStyle: { fontSize: +st.legendSize, fontFamily: FONT } }],
    series: [{ type: "graph", layout: "none", roam: true, draggable: true, lineStyle: { color: st.edgeColor, type: EDGE_TYPES[st.edgeType] }, labelLayout: { hideOverlap: false },
      label: netLabel(st.fontSize), categories: cats.map((k, i) => ({ name: k, itemStyle: { color: st.colors[i % 16] } })),
      data: shapedNodes(nodes, st.nodeShape, (n) => st.colors[n.category % 16], size, st.fontSize, (w, s) => [Math.max(w + 15, 35), s + 10]),
      links: sel.map((x) => ({ source: x.source, target: x.target, lineStyle: { width: hi > lo ? w0 + ((x.org - lo) * (w1 - w0)) / (hi - lo) : w0 } })) }] };
}
// 트리맵 그룹 색: 고른 색 또는 팔레트[(k % 29) + 1] (TEXTOM 은 0번 색을 쓰지 않는다)
export const treemapColor = (st, g, k) => st.groupColors?.[g] || PIE_PALETTES[st.palette][(k % 29) + 1];

// 파이차트는 TEXTOM 처럼 amCharts 4 로 그린다 (무료 라이선스: amCharts 로고 표시)
// 브라우저용 빌드는 amCharts 공식 CDN 의 버전 고정 경로에만 있다 (npm 패키지는 ES 모듈)
const AM = ["core.js", "charts.js", "themes/animated.js"].map((f) => `https://cdn.amcharts.com/lib/version/4.10.40/${f}`);
let amLoading;
export function loadAmcharts() {
  amLoading ??= AM.reduce((p, src) => p.then(() => new Promise((ok, fail) => {
    const sc = Object.assign(document.createElement("script"), { src, onload: ok, onerror: () => fail(new Error("파이차트 라이브러리(amCharts)를 불러오지 못했습니다.")) });
    document.head.append(sc);
  })), Promise.resolve()).catch((e) => { amLoading = null; throw e; });
  return amLoading;
}
export async function customPie(el, model, st) {
  await loadAmcharts();
  const { am4core, am4charts, am4themes_animated: animated } = window;
  am4core.disposeAllCharts();
  am4core.useTheme(animated);
  const three = st.shape.startsWith("3d");
  const chart = am4core.create(el, three ? am4charts.PieChart3D : am4charts.PieChart);
  chart.data = model.items.filter((x) => x.checked).map((x) => ({ name: x.name, value: x.value }));
  chart.innerRadius = am4core.percent({ 1: 50, 2: 25, 3: 0 }[st.width]);
  if (st.shape === "3d_modify") chart.depth = 120;
  chart.hiddenState.properties.opacity = 0;
  const series = chart.series.push(three ? new am4charts.PieSeries3D() : new am4charts.PieSeries());
  series.dataFields.value = "value";
  series.dataFields.category = "name";
  if (st.shape === "2d_modify") series.dataFields.radiusValue = "value";
  if (st.shape === "3d_modify") series.dataFields.depthValue = "value";
  series.colors.list = PIE_PALETTES[st.palette].map((c) => am4core.color(c));
  series.colors.reuse = true;
  series.labels.template.text = "{category}";
  series.labels.template.fontSize = +st.fontSize;
  Object.assign(series.hiddenState.properties, { opacity: 0, startAngle: -90, endAngle: -90 });
  const legend = (chart.legend = new am4charts.Legend());
  Object.assign(legend, { position: st.legend, maxHeight: 100, scrollable: true, align: "center", contentAlign: "center" });
  legend.labels.template.text = "{name}";
  legend.valueLabels.template.disabled = true;
  legend.markers.template.width = legend.markers.template.height = +st.legendSize;
  legend.labels.template.fontSize = +st.legendSize;
  series.appear(1000, 100);
  return chart;
}

// TEXTOM 시계열: {columns:["날짜", 계열…], rows, trend?: {계열: {equation, r2, values}}} → 선 그래프
// s: marker(circle|emptyCircle|rect|emptyRect|none), smooth, legend(bottom|top), legendSize, lines {계열: {type, color}}, showEq, showR2
export const SERIES_COLORS = ["#4f81bd", "#9bbb59", "#c0504d", "#f2c314", "#4bacc6", "#8ec63f", "#8064a2", "#f79646"];
export function seriesLine(t, s = {}) {
  const names = t.columns.slice(1);
  const color = (n, i) => s.lines?.[n]?.color || SERIES_COLORS[i % SERIES_COLORS.length];
  const series = names.map((n, i) => ({
    name: n, type: "line", smooth: !!s.smooth, symbol: s.marker === "none" ? "none" : s.marker || "emptyCircle", symbolSize: 6,
    data: t.rows.map((r) => r[i + 1]), itemStyle: { color: color(n, i) }, lineStyle: { width: 2, type: s.lines?.[n]?.type || "solid" },
  }));
  Object.entries(t.trend || {}).forEach(([n, tr]) => {
    const i = names.indexOf(n);
    series.push({ name: `${n} 추세선`, type: "line", symbol: "none", data: tr.values, itemStyle: { color: color(n, i) }, lineStyle: { width: 1.5, type: "dashed" },
      endLabel: s.showEq || s.showR2 ? { show: true, fontSize: 11, formatter: () => [s.showEq ? tr.equation : "", s.showR2 ? `R² = ${tr.r2}` : ""].filter(Boolean).join("  ") } : undefined });
  });
  const pos = s.legend === "top" ? { top: 4 } : { bottom: 4 };
  return {
    tooltip: { trigger: "axis" },
    legend: { ...pos, type: "scroll", textStyle: { fontFamily: FONT, fontSize: s.legendSize ?? 12 }, data: names },
    grid: { left: 10, right: s.showEq || s.showR2 ? 150 : 30, top: s.legend === "top" ? 40 : 20, bottom: s.legend === "top" ? 40 : 50, containLabel: true },
    dataZoom: t.rows.length > 60 ? [{ type: "slider", bottom: s.legend === "top" ? 6 : 30, height: 14 }] : undefined,
    xAxis: { type: "category", data: t.rows.map((r) => r[0]), axisLabel: { fontFamily: FONT } },
    yAxis: { type: "value", splitLine: { lineStyle: { color: "#eee" } } },
    series,
  };
}

// TEXTOM 토픽 성능: 이중 축 (Perplexity #a2cf62 · Coherence #727fc8), s: marker, smooth, legend, legendSize, lines
export function topicPerf2(rows, s = {}) {
  const line = (name, key, color, axis) => ({ name, type: "line", yAxisIndex: axis, smooth: !!s.smooth, symbol: s.marker === "none" ? "none" : s.marker || "emptyCircle",
    data: rows.map((r) => r[key]), itemStyle: { color: s.lines?.[name]?.color || color }, lineStyle: { width: 2, type: s.lines?.[name]?.type || "solid" } });
  return {
    tooltip: { trigger: "axis" },
    legend: { [s.legend === "top" ? "top" : "bottom"]: 4, data: ["Perplexity", "Coherence"], textStyle: { fontFamily: FONT, fontSize: s.legendSize ?? 12 } },
    grid: { left: 10, right: 10, top: s.legend === "top" ? 40 : 30, bottom: s.legend === "top" ? 20 : 40, containLabel: true },
    xAxis: { type: "category", data: rows.map((r) => r.topics) },
    yAxis: [{ type: "value", name: "Perplexity", scale: true }, { type: "value", name: "Coherence", scale: true, splitLine: { show: false } }],
    series: [line("Perplexity", "perplexity", "#a2cf62", 0), line("Coherence", "coherence", "#727fc8", 1)],
  };
}

// TEXTOM 문서분류 파이: 25–70% 도넛, 라벨 '이름(값, 비율%)', s.colors {긍정, 중립, 부정}, s.legend bottom|top
export const SENTI_DEFAULT = { 긍정: "#b2cef3", 중립: "#BDBDBD", 부정: "#ffb2d0" };
export function sentiPie(data, s = {}) {
  const colors = { ...SENTI_DEFAULT, ...(s.colors || {}) };
  return {
    tooltip: { trigger: "item", formatter: "{b}: {c} ({d}%)" },
    legend: { [s.legend === "top" ? "top" : "bottom"]: 0, textStyle: { fontFamily: FONT } },
    series: [{ type: "pie", radius: ["25%", "70%"], center: ["50%", "45%"], itemStyle: { borderColor: "#fff", borderWidth: 2 },
      label: { formatter: "{b}({c}, {d}%)", fontFamily: FONT }, data: data.map((d) => ({ ...d, itemStyle: { color: colors[d.name] } })) }],
  };
}

// TEXTOM 감성어휘 이중 파이: 안쪽 긍정/부정, 바깥 세부감성 (소속 극성 색)
export function emotionPie(rows, s = {}) {
  const colors = { 긍정: s.colors?.긍정 || SENTI_DEFAULT.긍정, 부정: s.colors?.부정 || SENTI_DEFAULT.부정 };
  const pol = {};
  rows.forEach((r) => (pol[r.polarity] = (pol[r.polarity] || 0) + r.value));
  return {
    tooltip: { trigger: "item", formatter: "{b}: {c} ({d}%)" },
    series: [
      { type: "pie", radius: [0, "49%"], label: { position: "inner", fontSize: 14, fontFamily: FONT }, itemStyle: { borderColor: "#fff", borderWidth: 2, borderRadius: 5 },
        data: Object.entries(pol).map(([name, value]) => ({ name, value, itemStyle: { color: colors[name] || "#ddd" } })) },
      { type: "pie", radius: ["50%", "80%"], labelLine: { length: 30 }, label: { formatter: "{b}", fontFamily: FONT }, itemStyle: { borderColor: "#fff", borderWidth: 2, borderRadius: 5 },
        data: rows.filter((r) => r.value > 0).map((r) => ({ name: r.name, value: r.value, itemStyle: { color: colors[r.polarity] || "#ddd" } })) },
    ],
  };
}

// TEXTOM 네트워크 그림 (console_network_*.html 의 get_analyze_graph 를 옮김)
const lin = (v, lo, hi, a, b) => (hi > lo ? a + ((v - lo) * (b - a)) / (hi - lo) : a);
const range = (xs) => [Math.min(...xs), Math.max(...xs)];

// 전체 네트워크 · 최단경로 · CONCOR · 클러스터링: 서버 좌표(x×300, y×100)로 그린다 (layout 'none').
// nodes [{name, value, between, x, y, color?, group?}], links [{source, target, value, color?}]
// s: sizeBy value|between, nodeColor, edgeColor, fontColor, fontSize, groups ["1",…] + groupColors {군집: 색}, hideOverlap
export function textomNet(g, s = {}) {
  const key = s.sizeBy === "between" ? "between" : "value";
  const [lo, hi] = range(g.nodes.map((n) => +n[key] || 0)), [elo, ehi] = range(g.links.map((l) => +l.value));
  const groups = s.groups;
  return {
    tooltip: { formatter: "{b}" },
    legend: groups ? [{ top: "bottom", data: groups, textStyle: { fontFamily: FONT } }] : undefined,
    series: [{
      type: "graph", layout: "none", roam: true, draggable: true, top: 30, bottom: groups ? 50 : 30, left: 40, right: 90,
      lineStyle: { color: s.edgeColor || "#BBBBBB", curveness: 0.3 },
      categories: groups?.map((k) => ({ name: k, itemStyle: { color: s.groupColors?.[k] } })),
      label: { show: true, position: "right", fontFamily: FONT, fontSize: +(s.fontSize || 14), color: s.fontColor || "#000000", textBorderColor: "#fff", textBorderWidth: 2 },
      labelLayout: groups ? { hideOverlap: false, moveOverlap: "shiftXY" } : { hideOverlap: !!s.hideOverlap },
      data: g.nodes.map((n) => ({ name: n.name, x: n.x * 300, y: n.y * 100, symbolSize: lin(+n[key] || 0, lo, hi, 10, 30),
        ...(groups ? { category: groups.indexOf(String(n.group)) } : { itemStyle: { color: n.color || s.nodeColor || "#35a299" } }) })),
      links: g.links.map((l) => ({ source: l.source, target: l.target, value: l.value,
        lineStyle: { width: lin(l.value, elo, ehi, 1, 10), opacity: l.color ? 1 : ehi > elo ? lin(l.value, elo, ehi, 0.1, 1) : 0.5, ...(l.color ? { color: l.color } : {}) } })),
    }],
  };
}

// 에고네트워크: 알약 모양 노드 안에 글자, 노드를 크기 순으로 3등분해 상·중·하 색·글자 크기, 에고-알터 선은 알터 색, 굵기 1–10, force 배치.
// s: sizeBy value|between|"" (""면 크기 고정), egoColor, tiers [상, 중, 하], egoFont, tierFonts [상, 중, 하]
const PILL = "path://M184 243.454C184 232.157 193.157 223 204.454 223L1074.55 223C1085.84 223 1095 232.157 1095 243.454L1095 476.546C1095 487.843 1085.84 497 1074.55 497L204.454 497C193.157 497 184 487.843 184 476.546Z";
let measure;
const textWidth = (text, size) => {  // TEXTOM getTextWidth: 글자 폭(최소 20) + 10
  measure ??= document.createElement("canvas").getContext("2d");
  measure.font = `${size}px sans-serif`;
  return Math.max(measure.measureText(text).width, 20) + 10;
};
export function textomEgo(g, ego, s = {}) {
  const key = s.sizeBy || "value", tiers = s.tiers || ["#463759", "#3a9890", "#a4eaef"], fonts = s.tierFonts || [14, 14, 14];
  const nodes = [...g.nodes].sort((a, b) => (+b[key] || 0) - (+a[key] || 0));
  const [lo, hi] = range(nodes.map((n) => +n[key] || 0)), seg = Math.floor(nodes.length / 3);
  const links = g.links.filter((l) => l.source === ego || l.target === ego).map((l) => ({ ...l, lineStyle: {} }));
  const [elo, ehi] = range(links.map((l) => +l.value));
  const egoColor = s.egoColor || "#000000", rgb = [1, 3, 5].map((i) => parseInt(egoColor.slice(i, i + 2), 16));
  const data = nodes.map((n, i) => {
    if (n.name === ego) {
      const f = +(s.egoFont || 14);
      return { name: n.name, symbol: "path://M120 0 Q200 0 280 0 C360 0 400 30 400 60 C400 90 360 120 280 120 Q200 120 120 120 C40 120 0 90 0 60 C0 30 40 0 120 0 Z",
        itemStyle: { color: egoColor, borderColor: `rgba(${rgb.join(", ")}, 0.3)`, borderWidth: 15 }, label: { fontWeight: 900, fontSize: f }, symbolSize: [textWidth(n.name, f), 35] };
    }
    const t = i < seg ? 0 : i < seg * 2 ? 1 : 2, f = +fonts[t];
    const edge = links.find((l) => l.source === n.name || l.target === n.name);
    if (edge) edge.lineStyle.color = tiers[t];
    return { name: n.name, itemStyle: { color: tiers[t] }, label: { fontSize: f },
      symbolSize: [textWidth(n.name, f), s.sizeBy === "" || hi === lo ? 25 : 25 + ((+n[key] || 0) - lo) * (50 - 25) / (hi - lo)] };
  });
  links.forEach((l) => (l.lineStyle.width = lin(l.value, elo, ehi, 1, 10)));
  return {
    tooltip: {},
    series: [{ type: "graph", data, links, layout: "force", label: { show: true, position: "inside", fontFamily: FONT }, roam: true, draggable: true,
      // TEXTOM 코드 값(repulsion 75 · gravity 1)은 ECharts 5 에서 알터가 한쪽에 뭉친다. 매뉴얼 그림(에고 둘레로 별 모양)에 맞춰 넓힌다
      force: { initLayout: "circular", repulsion: 260, gravity: 0.1, friction: 0.1, edgeLength: [80, 150] }, emphasis: { focus: "adjacency", lineStyle: { width: 10 } }, symbol: PILL }],
  };
}

// 최단경로 생키: 시작·도착·타자 색, 선 색, 글자 색·크기
export function textomSankey(links, source, target, s = {}) {
  const names = [...new Set(links.flatMap((l) => [l.source, l.target]))];
  const color = (n) => (n === source ? s.startColor || "#319f96" : n === target ? s.endColor || "#5b4a71" : s.alterColor || "#9de8ed");
  return {
    tooltip: { formatter: "{b}" },
    series: [{ type: "sankey", right: "5%", data: names.map((n) => ({ name: n, itemStyle: { color: color(n) } })), links,
      lineStyle: { color: s.edgeColor || "#BBBBBB" },
      label: { fontFamily: FONT, fontSize: +(s.fontSize || 14), color: s.fontColor || "#000000", textBorderColor: "#fff", textBorderWidth: 2 } }],
  };
}
