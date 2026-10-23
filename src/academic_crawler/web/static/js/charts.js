// ECharts 옵션 빌더 (DOM 없음). 분석 콘솔과 커스터마이징, CLI viz 가 같이 쓴다.
// data 는 [{name, value}] 또는 {nodes, links}. s 는 시각화 설정.

export const PALETTES = {
  기본: ["#675386", "#52c2d4", "#8f7cda", "#668cde", "#e8a33d", "#d9665b", "#5cae7e", "#332845", "#c77dba", "#3d8fb3"],
  보라: ["#332845", "#4b3a6b", "#675386", "#7f68a6", "#8f7cda", "#a99be2", "#c3b8ec"],
  청록: ["#0f5f6b", "#1c8494", "#2aa4b6", "#52c2d4", "#7fd3e0", "#a8e2eb"],
  따뜻함: ["#8c2f39", "#b23a48", "#e0665b", "#f28f3b", "#f6b85a", "#c8553d"],
  흑백: ["#111111", "#333333", "#555555", "#777777", "#999999"],
};
export const SHAPES = { circle: "원", cardioid: "하트", diamond: "다이아몬드", triangle: "삼각형", pentagon: "오각형", star: "별", square: "사각형" };
const FONT = "Nanum Gothic, Apple SD Gothic Neo, sans-serif";
const pal = (s) => PALETTES[s?.palette] || PALETTES.기본;
const label = (v) => (typeof v === "number" && !Number.isInteger(v) ? v.toFixed(3) : Number(v).toLocaleString());

export function wordcloud(data, s = {}) {
  const colors = pal(s);
  return {
    tooltip: { formatter: (p) => `${p.name}: ${label(p.value)}` },
    series: [{
      type: "wordCloud", shape: s.shape || "circle", gridSize: s.gap ?? 6, sizeRange: [s.minSize ?? 12, s.maxSize ?? 60],
      rotationRange: s.rotate ? [-90, 90] : [0, 0], rotationStep: 45, width: "96%", height: "96%", drawOutOfBound: false,
      textStyle: { fontFamily: FONT, fontWeight: 800, color: (p) => colors[p.dataIndex % colors.length] },
      emphasis: { textStyle: { shadowBlur: 6, shadowColor: "#0003" } },
      data,
    }],
  };
}

export function bubble(data, s = {}) {
  const colors = pal(s), max = Math.max(...data.map((d) => d.value), 1);
  return {
    tooltip: { formatter: (p) => `${p.name}: ${label(p.value)}` },
    series: [{
      type: "graph", layout: "force", roam: true, force: { repulsion: s.repulsion ?? 140, gravity: 0.2, edgeLength: 10 },
      label: { show: true, fontFamily: FONT, fontWeight: 700, color: "#fff", fontSize: s.fontSize ?? 12, overflow: "truncate" },
      data: data.map((d, i) => ({ ...d, symbolSize: (s.minSize ?? 24) + ((s.maxSize ?? 110) - (s.minSize ?? 24)) * Math.sqrt(d.value / max),
        itemStyle: { color: colors[i % colors.length], opacity: 0.92 } })),
    }],
  };
}

export function bar(data, s = {}) {
  const colors = pal(s), horizontal = s.horizontal ?? true, rows = horizontal ? data.slice().reverse() : data;
  const cat = { type: "category", data: rows.map((d) => d.name), axisLabel: { fontFamily: FONT, interval: 0, fontSize: s.fontSize ?? 12, rotate: horizontal ? 0 : 40 }, axisTick: { show: false } };
  const val = { type: "value", splitLine: { lineStyle: { color: "#eee" } }, axisLabel: { fontFamily: FONT } };
  return {
    grid: { left: 10, right: 50, top: 16, bottom: 10, containLabel: true },
    tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
    xAxis: horizontal ? val : cat, yAxis: horizontal ? cat : val,
    series: [{ type: "bar", barMaxWidth: 28, data: rows.map((d, i) => ({ value: d.value, itemStyle: { color: s.multi ? colors[i % colors.length] : colors[0] } })),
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
    tooltip: { formatter: (p) => (p.dataType === "edge" ? `${p.data.source} — ${p.data.target}: ${label(p.data.value)}` : `${p.name}: ${label(p.value)}`) },
    legend: groups.length > 1 ? { data: groups.map(String), top: 4, textStyle: { fontFamily: FONT } } : undefined,
    series: [{
      type: "graph", layout: s.layout || "force", circular: { rotateLabel: true }, roam: true, draggable: true, zoom: s.layout === "circular" ? 1 : 0.8,
      top: 40, bottom: 30, left: 50, right: 50,
      force: { repulsion: s.repulsion ?? 300, edgeLength: [60, 180], gravity: 0.1 },
      categories: groups.map((gname, i) => ({ name: String(gname), itemStyle: { color: colors[i % colors.length] } })),
      label: { show: true, position: "right", fontFamily: FONT, fontWeight: 700, fontSize: s.fontSize ?? 12, textBorderColor: "#fff", textBorderWidth: 3 },
      data: g.nodes.map((n) => ({ name: n.name, value: n.value, category: groups.indexOf(n.group ?? 0),
        symbolSize: (s.minNode ?? 8) + ((s.maxNode ?? 40) - (s.minNode ?? 8)) * Math.sqrt(n.value / maxV) })),
      links: links.map((l) => ({ ...l, lineStyle: { width: 0.5 + (s.edgeWidth ?? 5) * (l.value / maxL), color: "#9a92ad", opacity: 0.3 + 0.5 * (l.value / maxL), curveness: s.layout === "circular" ? 0.25 : 0.05 } })),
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
