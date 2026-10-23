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
  const val = { type: "value", splitLine: { lineStyle: { color: "#eee" } }, axisLabel: { fontFamily: FONT, show: s.valueAxis !== false } };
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

// 시계열 표 {columns:["period", a, b, a_추세…], rows} → 선 그래프 (추세선은 점선)
export function line(t, s = {}) {
  const colors = pal(s), cols = t.columns.slice(1);
  const base = cols.filter((c) => !c.endsWith("_추세"));
  return {
    tooltip: { trigger: "axis" },
    legend: { top: 4, textStyle: { fontFamily: FONT }, data: cols.map((c) => (c === "count" ? "수집량" : c)) },
    grid: { left: 10, right: 30, top: 44, bottom: 50, containLabel: true },
    dataZoom: t.rows.length > 40 ? [{ type: "slider", bottom: 8, height: 18 }] : undefined,
    xAxis: { type: "category", data: t.rows.map((r) => r[0]), axisLabel: { fontFamily: FONT } },
    yAxis: { type: "value", splitLine: { lineStyle: { color: "#eee" } } },
    series: cols.map((c) => {
      const i = t.columns.indexOf(c), trend = c.endsWith("_추세"), k = base.indexOf(trend ? c.slice(0, -3) : c);
      return { name: c === "count" ? "수집량" : c, type: "line", smooth: !trend, showSymbol: !trend && t.rows.length < 60, data: t.rows.map((r) => r[i]),
        lineStyle: { width: trend ? 1.5 : 2.5, type: trend ? "dashed" : "solid" }, itemStyle: { color: colors[k % colors.length] },
        areaStyle: !trend && base.length === 1 && s.area !== false ? { opacity: 0.12 } : undefined };
    }),
  };
}

// 매트릭스 표 → 히트맵 (계수·매트릭스 보기)
export function heatmap(t, s = {}) {
  const rows = t.rows.map((r) => String(r[0])), cols = t.columns.slice(1);
  const data = [];
  t.rows.forEach((r, i) => r.slice(1).forEach((v, j) => data.push([j, i, +v])));
  const vals = data.filter((d) => s.diagonal || rows[d[1]] !== cols[d[0]]).map((d) => d[2]);
  const colors = pal(s);
  return {
    tooltip: { formatter: (p) => `${rows[p.value[1]]} × ${cols[p.value[0]]}: ${label(p.value[2])}` },
    grid: { left: 10, right: 20, top: 10, bottom: 70, containLabel: true },
    xAxis: { type: "category", data: cols, axisLabel: { rotate: 60, fontFamily: FONT, interval: 0, fontSize: 11 }, splitArea: { show: true } },
    yAxis: { type: "category", data: rows, inverse: true, axisLabel: { fontFamily: FONT, interval: 0, fontSize: 11 }, splitArea: { show: true } },
    visualMap: { min: Math.min(0, ...vals), max: Math.max(...vals, 1), calculable: true, orient: "horizontal", left: "center", bottom: 0,
      inRange: { color: s.reverse ? [colors[0], "#fff"] : ["#ffffff", colors[1] || colors[0], colors[0]] } },
    series: [{ type: "heatmap", data, label: { show: cols.length <= 15, fontSize: 10, formatter: (p) => label(p.value[2]) } }],
  };
}

// 생키: links [{source, target, value}]
export function sankey(links, s = {}) {
  const colors = pal(s);
  const names = [...new Set(links.flatMap((l) => [l.source, l.target]))];
  return {
    tooltip: { trigger: "item", formatter: (p) => (p.dataType === "edge" ? `${p.data.source} → ${p.data.target}: ${label(p.data.value)}` : p.name) },
    series: [{ type: "sankey", left: 30, right: 90, top: 20, bottom: 20, nodeGap: 14, emphasis: { focus: "adjacency" },
      data: names.map((n, i) => ({ name: n, itemStyle: { color: colors[i % colors.length] } })),
      links, lineStyle: { color: "gradient", curveness: 0.5, opacity: 0.4 }, label: { fontFamily: FONT, fontWeight: 700 } }],
  };
}

// 토픽 지도: [{topic, x, y, share, top_words}] → 거품 산점도 (LDAVis 의 Intertopic Distance Map 자리)
export function topicMap(rows, s = {}) {
  const colors = pal(s), max = Math.max(...rows.map((r) => r.share), 1);
  return {
    tooltip: { formatter: (p) => `토픽 ${p.data.topic} (${p.data.share}%)<br>${p.data.top_words}` },
    grid: { left: 30, right: 30, top: 30, bottom: 30 },
    xAxis: { type: "value", name: "PC1", splitLine: { lineStyle: { type: "dashed", color: "#e5e5e5" } }, axisLabel: { show: false } },
    yAxis: { type: "value", name: "PC2", splitLine: { lineStyle: { type: "dashed", color: "#e5e5e5" } }, axisLabel: { show: false } },
    series: [{ type: "scatter", data: rows.map((r, i) => ({ value: [r.x, r.y], ...r, symbolSize: 24 + 70 * Math.sqrt(r.share / max),
      itemStyle: { color: colors[i % colors.length], opacity: 0.75, borderColor: "#fff", borderWidth: 1 } })),
      label: { show: true, formatter: (p) => String(p.data.topic), color: "#fff", fontWeight: 800, fontFamily: FONT } }],
  };
}

// 토픽 성능: [{topics, perplexity, coherence}] → 이중 축 선 그래프
export function topicPerf(rows, s = {}) {
  const colors = pal(s);
  return {
    tooltip: { trigger: "axis" }, legend: { top: 4, data: ["Perplexity (낮을수록 좋음)", "Coherence (높을수록 좋음)"], textStyle: { fontFamily: FONT } },
    grid: { left: 10, right: 10, top: 44, bottom: 30, containLabel: true },
    xAxis: { type: "category", name: "토픽 수", data: rows.map((r) => r.topics) },
    yAxis: [{ type: "value", name: "Perplexity", scale: true }, { type: "value", name: "Coherence", scale: true, splitLine: { show: false } }],
    series: [{ name: "Perplexity (낮을수록 좋음)", type: "line", data: rows.map((r) => r.perplexity), itemStyle: { color: colors[0] }, lineStyle: { width: 2.5 } },
      { name: "Coherence (높을수록 좋음)", type: "line", yAxisIndex: 1, data: rows.map((r) => r.coherence), itemStyle: { color: colors[1] }, lineStyle: { width: 2.5 } }],
  };
}
