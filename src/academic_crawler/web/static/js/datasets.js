// 수집리스트 + 여러 화면이 같이 쓰는 오른쪽 데이터 목록 패널
import { $, $$, api, esc, toast, withBusy, dsName, sourceLabel, ORIGIN_LABEL } from "./util.js";
import { go } from "./app.js";

export const period = (m) => (m.period ? `${m.period[0]} ~ ${m.period[1]}` : m.info?.start ? `${m.info.start} ~ ${m.info.end}` : "-");
export const channelsText = (m) => Object.entries(m.channels).map(([k, n]) => `${sourceLabel(k)} ${n.toLocaleString()}`).join(", ");

// 수집정보 표 (TEXTOM 전처리 정보의 '수집정보'와 같은 항목)
export function collectInfo(m) {
  return `<table class="info-table"><tbody>
    <tr><th>데이터명</th><td colspan="3">${esc(m.name)}</td></tr>
    <tr><th>수집 채널</th><td colspan="3">${esc(channelsText(m))}</td></tr>
    <tr><th>수집 기간</th><td>${esc(period(m))}</td><th>출처</th><td>${esc(ORIGIN_LABEL[m.origin] || m.origin)}</td></tr>
    <tr><th>수집 건수</th><td>${m.count.toLocaleString()}건</td><th>수집 일시</th><td>${esc(m.created.replace("T", " "))}</td></tr>
    <tr><th>수집 범위</th><td colspan="3">${m.origin === "local" ? (m.info.full_text ? "제목, 원문 본문, URL" : "제목, 검색 요약, URL") : "제목, 본문, URL"}</td></tr>
  </tbody></table>`;
}

/* ── 오른쪽 데이터 목록 (전처리·정제리스트·분석 공용) ── */
export async function dataPanel(el, { selected, onSelect, button }) {
  el.innerHTML = `<div class="side-search"><input type="search" placeholder="키워드검색" aria-label="데이터 검색"></div>
    <p class="side-total">총 <b>-</b> 건</p>
    <div class="table-wrap"><table class="list-table side-table"><thead><tr><th>데이터명</th><th>수집일</th><th>버전</th></tr></thead><tbody></tbody></table></div>
    ${button ? `<button class="btn dark-round block" data-act>${esc(button.label)} »</button>` : ""}`;
  const all = await api("/api/datasets");
  const draw = (q = "") => {
    const rows = all.filter((m) => m.name.includes(q));
    $(".side-total b", el).textContent = rows.length;
    $("tbody", el).innerHTML = rows.map((m) => `<tr data-id="${m.id}" class="${m.id === selected ? "sel" : ""}" tabindex="0">
      <td class="name" title="${esc(m.name)}">${esc(m.name)}</td><td>${esc(m.created.slice(2, 10))}</td><td class="num">${m.versions.length}</td></tr>`).join("")
      || `<tr><td colspan="3" class="empty">데이터가 없습니다<br><a href="#/collect">데이터 수집</a>에서 만드세요</td></tr>`;
  };
  draw();
  $("input", el).addEventListener("input", (e) => draw(e.target.value.trim()));
  const pick = (tr) => {
    if (!tr?.dataset.id) return;
    selected = tr.dataset.id;
    $$("tbody tr", el).forEach((r) => r.classList.toggle("sel", r === tr));
    onSelect(all.find((m) => m.id === selected));
  };
  $("tbody", el).addEventListener("click", (e) => pick(e.target.closest("tr")));
  $("tbody", el).addEventListener("keydown", (e) => e.key === "Enter" && pick(e.target.closest("tr")));
  if (button) $("[data-act]", el).onclick = () => button.onClick(selected);
  const first = all.find((m) => m.id === selected);
  if (first) onSelect(first);
  return all;
}

/* ── 수집리스트 화면 ── */
export async function render(main, params) {
  main.innerHTML = `
  <div class="card">
    <div class="card-head"><h2>수집리스트</h2><div class="tools">
      <input type="search" id="ds-search" placeholder="데이터명 검색" aria-label="수집리스트 검색">
      <button class="btn" id="merge" title="체크한 데이터 2개 이상을 하나로 합칩니다">데이터 통합하기</button>
      <a class="btn violet" href="#/collect">+ 데이터 수집</a></div></div>
    <div class="table-wrap"><table class="list-table" id="ds-table"></table></div>
  </div>
  <div class="card" id="ds-detail" hidden></div>`;
  const all = await api("/api/datasets");
  const draw = (q = "") => {
    const rows = all.filter((m) => m.name.includes(q));
    $("#ds-table", main).innerHTML = `<thead><tr><th class="ck"></th><th class="num">번호</th><th>데이터명</th><th>출처</th><th>수집 채널</th><th>수집 기간</th>
      <th class="num">건수</th><th class="num">정제 버전</th><th>수집일</th><th>관리</th></tr></thead>
      <tbody>${rows.map((m, i) => `<tr data-id="${m.id}" class="${m.id === params.ds ? "sel" : ""}">
        <td class="ck"><input type="checkbox" value="${m.id}" aria-label="${esc(m.name)} 선택"></td><td class="num">${rows.length - i}</td><td class="name"><button class="link" data-open="${m.id}">${esc(m.name)}</button></td>
        <td><span class="badge ${m.origin}">${esc(ORIGIN_LABEL[m.origin] || m.origin)}</span></td>
        <td class="wrap">${esc(channelsText(m))}</td><td>${esc(period(m))}</td><td class="num">${m.count.toLocaleString()}</td>
        <td class="num">${m.versions.length}</td><td>${esc(m.created.slice(0, 10))}</td>
        <td><div class="row-actions"><button class="btn sm cyan" data-refine="${m.id}">전처리</button>
          <button class="btn sm" data-del="${m.id}" data-name="${esc(m.name)}">삭제</button></div></td></tr>`).join("")
        || `<tr><td colspan="10" class="empty">수집리스트가 비어 있습니다. <a href="#/collect">데이터 수집</a>에서 만드세요.</td></tr>`}</tbody>`;
  };
  draw();
  $("#ds-search", main).addEventListener("input", (e) => draw(e.target.value.trim()));
  $("#merge", main).onclick = () => {
    const ids = $$("#ds-table tbody input:checked", main).map((b) => b.value);
    if (ids.length < 2) return toast("통합할 데이터를 2개 이상 체크하세요", true);
    const first = all.find((m) => m.id === ids[0]);
    const name = prompt("통합 데이터명", `${first.name.replace(/^"|"$/g, "")} 외 ${ids.length - 1}개의 데이터`);
    if (!name?.trim()) return;
    withBusy($("#merge", main), async () => {
      const meta = await api("/api/datasets/merge", { json: { ids, name: name.trim() } });
      toast(`${meta.count.toLocaleString()}건으로 통합했습니다`);
      render(main, { ds: meta.id });
    });
  };
  $("#ds-table", main).addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.open) showDetail(main, b.dataset.open);
    if (b.dataset.refine) go("refine", { ds: b.dataset.refine });
    if (b.dataset.del && confirm(`'${b.dataset.name}' 데이터와 정제 버전을 모두 삭제합니다.`)) {
      withBusy(b, async () => { await api(`/api/datasets/${b.dataset.del}`, { method: "DELETE" }); toast("삭제했습니다"); render(main, {}); });
    }
  });
  if (params.ds) showDetail(main, params.ds);
}

async function showDetail(main, id) {
  const box = $("#ds-detail", main);
  $$("#ds-table tbody tr", main).forEach((tr) => tr.classList.toggle("sel", tr.dataset.id === id));
  const m = await api(`/api/datasets/${id}`);
  box.hidden = false;
  box.innerHTML = `<div class="card-head"><h2>${esc(dsName(m.name))} <small>수집정보</small></h2><div class="tools">
      <button class="btn" data-rename>이름 변경</button><button class="btn cyan" data-refine>데이터 전처리 »</button></div></div>
    ${collectInfo(m)}
    <div class="card-head sub"><h3>원문 데이터</h3><div class="tools"><input type="search" id="doc-q" placeholder="원문 검색" aria-label="원문 검색"></div></div>
    <div class="table-wrap"><table class="list-table docs-table" id="doc-table"></table></div><div class="pager" id="doc-pager"></div>`;
  $("[data-refine]", box).onclick = () => go("refine", { ds: id });
  $("[data-rename]", box).onclick = () => {
    const name = prompt("새 데이터명", dsName(m.name));
    if (name?.trim()) withBusy(null, async () => { await api(`/api/datasets/${id}`, { method: "PATCH", json: { name: name.trim() } }); render(main, { ds: id }); });
  };
  let page = 1;
  const load = async () => {
    const q = $("#doc-q", box).value.trim();
    const d = await api(`/api/datasets/${id}/docs?page=${page}&size=20&q=${encodeURIComponent(q)}`);
    $("#doc-table", box).innerHTML = `<thead><tr><th class="num">번호</th><th>채널</th><th>날짜</th><th>제목</th><th>본문</th></tr></thead>
      <tbody>${d.rows.map((r) => `<tr><td class="num">${r.no}</td><td>${esc(sourceLabel(r.source))}</td><td>${esc(r.date || "-")}</td>
        <td class="title">${r.url ? `<a href="${esc(r.url)}" target="_blank" rel="noopener noreferrer">${esc(r.title)}</a>` : esc(r.title)}</td>
        <td class="clip">${esc(r.content)}</td></tr>`).join("") || `<tr><td colspan="5" class="empty">없음</td></tr>`}</tbody>`;
    pager($("#doc-pager", box), page, Math.ceil(d.total / 20), (p) => { page = p; load(); }, d.total);
  };
  $("#doc-q", box).addEventListener("keydown", (e) => { if (e.key === "Enter") { page = 1; load(); } });
  load();
  box.scrollIntoView({ behavior: "smooth", block: "start" });
}

// TEXTOM .paging: « ‹ 1 2 3 › » (번호는 테두리 없음, 현재 쪽은 보라 밑줄). total 은 받지만 표시하지 않는다.
export function pager(el, page, pages, onPage) {
  pages = Math.max(1, pages || 1);
  const from = Math.max(1, Math.min(page - 4, pages - 9)), to = Math.min(pages, from + 9);
  const nums = Array.from({ length: to - from + 1 }, (_, i) => from + i);
  el.innerHTML = `<button class="pg-edge" data-p="1" ${page <= 1 ? "disabled" : ""} aria-label="처음"><i class="fas fa-angle-double-left"></i></button>
    <button class="pg-edge" data-p="${page - 1}" ${page <= 1 ? "disabled" : ""} aria-label="이전"><i class="fas fa-angle-left"></i></button>
    <span class="pg-num">${nums.map((n) => `<button data-p="${n}" class="${n === page ? "on" : ""}">${n}</button>`).join("")}</span>
    <button class="pg-edge" data-p="${page + 1}" ${page >= pages ? "disabled" : ""} aria-label="다음"><i class="fas fa-angle-right"></i></button>
    <button class="pg-edge" data-p="${pages}" ${page >= pages ? "disabled" : ""} aria-label="끝"><i class="fas fa-angle-double-right"></i></button>`;
  el.querySelectorAll("button").forEach((b) => (b.onclick = () => onPage(+b.dataset.p)));
}
