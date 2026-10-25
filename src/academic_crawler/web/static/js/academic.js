// 저장된 원문에서만 계산하는 학술 관계·출처 비교.
import { $, $$, api, esc, fmt, sourceLabel, layer, toast } from "./util.js";
import { pager } from "./datasets.js";

const table = (heads, rows) => `<div class="table-wrap"><table class="tbl01"><thead><tr>${heads.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead>
  <tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("") || `<tr><td colspan="${heads.length}">해당 자료가 없습니다.</td></tr>`}</tbody></table></div>`;
const text = (v) => esc(v === null || v === undefined || v === "unknown" || v === "" ? "알 수 없음" : v);
const safeLink = (value, label) => {
  try {
    const u = new URL(value);
    if (["https:", "http:"].includes(u.protocol)) return `<a href="${esc(u.href)}" target="_blank" rel="noopener noreferrer">${esc(label)}</a>`;
  } catch { /* URL 없는 문서도 원문은 제공한다. */ }
  return esc(label);
};
const button = (ids, label) => `<button class="btn line sm" data-evidence="${esc(ids.join(","))}">${esc(label)}</button>`;

export async function render(main, params) {
  const datasets = await api("/api/datasets"), selected = new Set((params.ds || "").split(",").filter((id) => datasets.some((d) => d.id === id)));
  datasets.sort((a, b) => Number(b.origin === "academic") - Number(a.origin === "academic"));
  main.innerHTML = `<div class="research contents academic_page">
    <section class="research_card"><h2>학술 관계·출처 비교</h2>
      <p class="guide">데이터셋을 최대 5개 선택하세요. 수집 원문의 DOI·OpenAlex ID로 중복 후보를 확인하고 인용·공저자·기관 관계를 계산합니다.
      OpenAlex에는 한국 논문도 포함됩니다. 아래 표는 수집 출처의 차이를 보여줍니다.</p>
      <details ${selected.size ? "" : "open"}><summary>비교할 데이터셋 선택</summary><div class="academic_datasets">
        ${datasets.map((d) => `<label><input type="checkbox" data-ds="${esc(d.id)}" ${selected.has(d.id) ? "checked" : ""}> ${esc(d.name)} · ${fmt(d.count)}건 (${esc(Object.keys(d.channels || {}).map(sourceLabel).join(", "))})</label>`).join("") || "저장된 데이터셋이 없습니다."}
      </div></details><button class="btn violet" data-analyze>관계·비교 보기</button> <a class="btn light_grey" href="#/collect">학술자료 수집</a>
      <span data-status role="status"></span></section><div data-results></div></div>`;
  let data = null, analyzedIds = [], graphKind = "citations", worksPage = 1;
  const results = $("[data-results]", main), status = $("[data-status]", main);

  const evidence = (ids) => {
    const works = (data?.works || []).filter((w) => ids.includes(w.id));
    layer({ title: "관계의 원문 근거", wide: true, white: true, html: works.map((w) => `<section class="pd20"><h3>${esc(w.title || w.id)}</h3>
      <p>DOI ${text(w.doi)} · 저자 ${esc(w.authors.join(", ") || "알 수 없음")}</p>
      ${w.records.map((r) => `<details><summary>${esc(sourceLabel(r.source || "기타"))} · ${esc(r.dataset || "출처 미상")} #${text(r.no)} ${safeLink(r.url, "원문 링크")}</summary>
        <p>${esc(r.title || "")}</p><p class="academic_original">${esc(r.content || "초록 미제공")}</p>
        ${r.abstract_en ? `<p class="academic_original">${esc(r.abstract_en)}</p>` : ""}
        <details><summary>관계 계산에 사용한 메타데이터</summary><pre class="academic_original">${esc(JSON.stringify({doi: r.doi, openalex_id: r.openalex_id,
          referenced_works: r.referenced_works, cited_by_count: r.cited_by_count, authors: r.authors, authorships: r.authorships}, null, 2))}</pre></details></details>`).join("")}</section>`).join("") || "원문 근거가 없습니다." });
  };
  results.addEventListener("click", (e) => {
    const b = e.target.closest("[data-evidence]");
    if (b) evidence(b.dataset.evidence.split(","));
  });

  const comparison = (rows, dimension) => table([...(dimension ? [dimension === "year" ? "연도" : "언어"] : []), "출처", "원문 행", "고유 자료", "DOI 있음", "초록 있음", "저자 있음", "인용정보 있음"],
    rows.map((r) => [...(dimension ? [text(r[dimension])] : []), esc(sourceLabel(r.source)), fmt(r.rows), fmt(r.works), fmt(r.with_doi), fmt(r.with_abstract), fmt(r.with_authors), fmt(r.with_citation_metadata)]));

  const drawWorks = () => {
    const q = $("[data-work-search]", results).value.trim().toLowerCase();
    const works = data.works.filter((w) => `${w.title} ${w.doi || ""} ${w.authors.join(" ")}`.toLowerCase().includes(q));
    worksPage = Math.min(worksPage, Math.max(1, Math.ceil(works.length / 25)));
    $("[data-works]", results).innerHTML = table(["자료", "DOI", "연도", "언어", "피인용수", "원문 행", "근거"], works.slice((worksPage - 1) * 25, worksPage * 25).map((w) => [
      esc(w.title || w.id), text(w.doi), text(w.year), text(w.language), text(w.cited_by_count), fmt(w.row_count), button([w.id], "원문 보기")]));
    pager($("[data-works-pager]", results), worksPage, Math.ceil(works.length / 25), (p) => { worksPage = p; drawWorks(); });
  };

  const drawGraph = () => {
    const graph = data.graphs[graphKind], labels = new Map(graph.nodes.map((n) => [n.id, n.label]));
    const nodes = graph.nodes.slice(0, 24), positions = new Map(nodes.map((n, i) => [n.id, {
      x: 420 + 300 * Math.cos(2 * Math.PI * i / Math.max(1, nodes.length)), y: 255 + 200 * Math.sin(2 * Math.PI * i / Math.max(1, nodes.length)) }]));
    const edges = graph.edges.filter((e) => positions.has(e.source) && positions.has(e.target)).slice(0, 60);
    const svg = nodes.length ? `<svg viewBox="0 0 840 510" role="img" aria-label="${esc(graphKind === "citations" ? "선택 자료 내부 인용: 화살표는 인용한 자료에서 인용된 자료로 향함" : "공동 참여 관계 미리보기")}">
      <defs><marker id="academic_arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#9c91ba"/></marker></defs>
      ${edges.map((e) => { const a = positions.get(e.source), b = positions.get(e.target); return `<line x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}" stroke="#c0b8d4" ${graphKind === "citations" ? 'marker-end="url(#academic_arrow)"' : ""}/>`; }).join("")}
      ${nodes.map((n) => { const p = positions.get(n.id); return `<g><title>${esc(n.label)}</title><circle cx="${p.x}" cy="${p.y}" r="6" fill="#7951a3"/>
        <text x="${p.x}" y="${p.y - 12}" text-anchor="middle" font-size="12">${esc(Array.from(n.label).slice(0, 17).join(""))}</text></g>`; }).join("")}</svg>` : "";
    $("[data-graph]", results).innerHTML = `<p class="guide">전체 노드 ${fmt(graph.total_nodes)} · ${graph.total_edges_scope === "selected_nodes" ? "표시 노드 사이의" : "전체"} 연결 ${fmt(graph.total_edges)}.
      ${graph.truncated ? "표는 표시 상한 내 결과입니다." : ""} 그림은 노드 24개·연결 60개까지 보여줍니다. 수치는 전체 로컬 자료에서 계산합니다.
      ${graphKind === "citations" ? `인용 방향: 인용한 자료 → 인용된 자료. 선택 자료 밖의 참고문헌 ${fmt(graph.unmatched_references)}건은 연결하지 않습니다.` : "연결 가중치는 함께 참여한 고유 자료 수입니다. ID가 없는 이름끼리는 연결하지 않습니다."}</p>
      <div class="academic_graph">${svg}</div>${table(["시작", "도착", "가중치", "근거 자료"], graph.edges.map((e) => [
        esc(labels.get(e.source) || e.source), esc(labels.get(e.target) || e.target), fmt(e.weight), button(e.work_ids, `${e.work_ids.length}개 원문`)]))}`;
  };

  const draw = () => {
    const s = data.summary, query = new URLSearchParams();
    analyzedIds.forEach((id) => query.append("dataset_ids", id));
    results.innerHTML = `<section class="research_card"><h3>분석 범위</h3><p>원문 ${fmt(s.input_rows)}행 · 고유 자료 ${fmt(s.unique_works)}개 · 중복 후보 ${fmt(s.duplicate_rows)}행 · DOI 있는 고유 자료 ${fmt(s.doi_works)}개</p>
      <p class="guide">${data.datasets.map((d) => `${esc(d.name)} (${fmt(d.count)}행)`).join(" · ")}<br>수집 상한과 메타데이터 누락으로 전체 학술 모집단을 대표하지 않을 수 있습니다. 미제공 인용수는 ‘알 수 없음’으로 표시합니다.
        OpenAlex 목록은 저자가 100명을 넘는 논문에서 일부만 제공할 수 있습니다.</p>
      ${data.datasets.filter((d) => d.info?.collection).map((d) => d.info.monitor_id ? `<p>${esc(d.name)}: 모니터링에서 새로 발견·변경된 자료입니다.
        <a href="#/monitors?id=${esc(d.info.monitor_id)}&run=${esc(d.info.run_id)}">실행 당시 전체 관측·수집 범위 보기</a></p>` : `<p>${esc(d.name)}: ${d.info.collection.complete === true ? "검색 결과 전체 수집" : d.info.collection.complete === false ? "일부 결과 수집" : "전수 여부 알 수 없음"} · ${fmt(d.info.collection.requests)}회 요청
        ${esc((d.info.collection.keywords || []).map((k) => `${k.keyword}: ${k.returned}/${k.total ?? "?"} (${k.reason})`).join(" · "))}</p>`).join("")}
      <div class="research_controls"><a class="btn light_grey" href="/api/academic/export?${query}&fmt=json" download>JSON 내보내기</a>
      <a class="btn light_grey" href="/api/academic/export?${query}&fmt=xlsx" download>XLSX 내보내기</a></div>
      <p class="guide">${data.limitations.map(esc).join(" · ")}</p></section>
      <section class="research_card"><h3>출처별 범위와 메타데이터</h3>${comparison(data.comparison.sources)}
        <p class="guide">같은 자료가 여러 출처에 있으면 각 출처의 고유 자료 수에 포함됩니다. ‘있음’ 열은 원문 행 기준입니다.</p>
        <details><summary>연도별 비교</summary>${comparison(data.comparison.years, "year")}</details>
        <details><summary>언어별 비교</summary>${comparison(data.comparison.languages, "language")}</details></section>
      <section class="research_card"><h3>중복 후보</h3><p class="guide">DOI 또는 OpenAlex ID가 같은 원문입니다. 원본은 모두 유지됩니다. DOI가 없는 동명 논문은 자동 병합하지 않습니다.</p>
        ${table(["자료", "DOI", "원문 행", "검토"], data.duplicates.map((d) => [text(data.works.find((w) => w.id === d.work_id)?.title), text(d.doi), fmt(d.row_count), button([d.work_id], "원문 비교")]))}</section>
      <section class="research_card"><h3>학술 관계</h3><label>관계 <select data-graph-kind><option value="citations">선택 자료 내부 인용</option><option value="coauthors">공저자</option><option value="institutions">공동 기관</option></select></label><div data-graph></div></section>
      <section class="research_card"><h3>고유 자료와 원문 근거</h3><input type="search" data-work-search aria-label="학술자료 검색" placeholder="제목·DOI·저자 검색"><div data-works></div><div data-works-pager></div></section>`;
    $("[data-graph-kind]", results).value = graphKind;
    $("[data-graph-kind]", results).onchange = (e) => { graphKind = e.target.value; drawGraph(); };
    $("[data-work-search]", results).oninput = () => { worksPage = 1; drawWorks(); };
    drawGraph(); drawWorks();
  };
  $("[data-analyze]", main).onclick = async () => {
    const ids = $$("[data-ds]:checked", main).map((i) => i.dataset.ds);
    if (!ids.length || ids.length > 5) return toast("비교할 데이터셋을 1~5개 선택해 주세요.", true);
    const b = $("[data-analyze]", main);
    b.disabled = true; status.textContent = " 저장된 원문을 비교하고 있습니다…";
    try {
      data = await api("/api/academic/analyze", { json: { dataset_ids: ids } });
      analyzedIds = ids; worksPage = 1; draw(); status.textContent = " 분석 완료 · 외부 요청 없음";
    } catch (e) { status.textContent = " 분석 실패"; toast(e.message, true); }
    finally { b.disabled = false; }
  };
  if (selected.size) $("[data-analyze]", main).click();
}
