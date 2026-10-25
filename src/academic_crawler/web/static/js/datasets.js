// 수집리스트 + 여러 화면이 같이 쓰는 오른쪽 데이터 목록 패널
import { $, $$, api, esc, toast, ui, openWin, fmtSize, sourceLabel, ORIGIN_LABEL } from "./util.js";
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
    <tr><th>수집 범위</th><td colspan="3">${m.origin === "local" ? (m.info.full_text ? "제목, 원문 본문, URL" : "제목, 검색 요약, URL") : m.origin === "academic" ? "제목, 제공 초록, 학술 메타데이터, URL" : "제목, 본문, URL"}</td></tr>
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

/* ── 수집리스트 화면 (TEXTOM /collect/collect_list): 탭 · 행 클릭 선택 · 오른쪽 '데이터 선택' ── */
const TABS = { list: ["local", "textom", "merge"], academic: ["academic"], upload: ["upload"] };
const JOB_KIND = { list: "collect", academic: "academic" };
const PAGE_SIZE = 10;
let poll = null;
export const leave = () => clearTimeout(poll);

// "네이버(블로그,뉴스) 다음(카페)" — TEXTOM channel_kind 표기
export function channelKind(m) {
  const groups = {};
  for (const src of Object.keys(m.channels)) {
    const [portal, kind] = src.split(":");
    (groups[portal] ??= []).push(kind ? sourceLabel(kind) : "");
  }
  return Object.entries(groups).map(([p, ks]) => `${sourceLabel(p)}${ks.some(Boolean) ? `(${ks.filter(Boolean).join(",")})` : ""}`).join(" ");
}
const researchActions = (m) => `<div class="pd20"><a class="btn light_grey" href="#/research?ds=${esc(m.id)}">연구·근거</a> <a class="btn light_grey" href="#/discovery?ds=${esc(m.id)}">문서·자막 탐색</a> <a class="btn light_grey" href="#/monitors?ds=${esc(m.id)}">이 조건으로 모니터링</a>${Object.keys(m.channels || {}).some((s) => /^(kci|openalex):/.test(s)) || m.origin === "academic" ? ` <a class="btn light_grey" href="#/academic?ds=${esc(m.id)}">학술 관계·비교</a>` : ""}${Object.keys(m.channels || {}).some((s) => s === "youtube" || s === "youtube:video") ? ` <a class="btn light_grey" href="#/youtube-comments?ds=${esc(m.id)}">YouTube 댓글 수집</a>` : ""}</div>`;
const termOf = (m) => (m.info?.start ? `${m.info.start}~${m.info.end}` : m.period ? `${m.period[0]}~${m.period[1]}` : "-");

export async function render(main, params) {
  let tab = "list", page = 1, q = "";
  const chks = new Set(params.ds ? [params.ds] : []);
  main.innerHTML = `<div class="with-aside">
    <div class="contents list_page">
      <div class="tab_fd" role="tablist"><a class="on" data-tab="list">포털</a><a data-tab="academic">학술(KCI·OpenAlex)</a><a data-tab="upload">보유데이터</a></div>
      <div class="scrollarea box"><div class="list_box">
        <div class="search_input"><input type="text" id="search_keyword" placeholder="키워드검색" aria-label="키워드검색"><a id="btn_search" title="검색"><i class="fas fa-search fa-lg"></i></a></div>
        <div class="tbl_top"><label><b><em id="select_count">0</em>개</b> 선택 / 총 <em id="total_count">-</em> 개</label>
          <button class="btn_delete" title="삭제"><i class="fas fa-trash-alt"></i> 삭제</button></div>
        <div class="wrap_scroll"><table class="tbl01 collect_list"><thead></thead><tbody></tbody></table></div>
        <div class="pager"></div>
      </div></div>
    </div>
    <aside class="aside">
      <div class="box_top"><h2>데이터 선택</h2></div>
      <div id="preview_data"></div>
      <div class="btnarea_aside pd20"><button class="btn_violet_round" id="btn_clean_data">데이터 전처리하기<i class="fas fa-angle-double-right"></i></button></div>
    </aside></div>`;
  let all = [], jobs = [];
  const load = async () => { [all, jobs] = await Promise.all([api("/api/datasets"), api("/api/jobs")]); };
  const rowsOf = () => {
    const running = jobs.filter((j) => j.kind === JOB_KIND[tab] && (j.state !== "done" || (tab === "academic" && !j.result?.dataset)) && (!q || j.title.includes(q)))
      .map((j) => ({ job: j, id: `job_${j.id}`, name: j.title, created: j.created }));
    return [...running, ...all.filter((m) => TABS[tab].includes(m.origin) && (!q || m.name.includes(q)))];
  };
  const head = () => (tab === "upload" ? ["키워드", "수집날짜", "용량", "수집상태"] : ["키워드", "채널", "기간", "수집날짜", "용량", "수집상태"]);
  const draw = () => {
    const rows = rowsOf(), pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
    page = Math.min(page, pages);
    $("#total_count", main).textContent = rows.length;
    $("#select_count", main).textContent = chks.size;
    $(".collect_list thead", main).innerHTML = `<tr><th><input type="checkbox" id="select_ckb_all" aria-label="전체 선택"></th>${head().map((h) => `<th>${h}</th>`).join("")}</tr>`;
    const slice = rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
    $(".collect_list tbody", main).innerHTML = slice.map((r) => {
      const state = r.job ? (r.job.state === "error" ? `<span title="${esc(r.job.message)}">수집실패</span>`
        : r.job.state === "done" ? `<span title="${esc((r.job.result?.keywords || []).map((k) => k.reason).join(", "))}">${r.job.result?.complete ? "검색 결과 없음" : "수집 중단 · 0건"}</span>` : "수집중")
        : r.info?.collection?.complete === false ? "일부 수집" : "수집완료";
      const cells = tab === "upload" ? [esc(r.created.slice(0, 10)), r.job ? "-" : fmtSize(r.size), state]
        : [r.job ? "-" : esc(channelKind(r)), r.job ? "-" : esc(termOf(r)), esc(r.created.slice(0, 10)), r.job ? "-" : fmtSize(r.size), state];
      return `<tr data-id="${r.id}" class="${chks.has(r.id) ? "checked" : ""}"><td><input type="checkbox" ${chks.has(r.id) ? "checked" : ""} tabindex="-1" aria-label="${esc(r.name)} 선택"></td>
        <td class="l kw">${esc(r.name)}</td>${cells.map((c) => `<td>${c}</td>`).join("")}</tr>`;
    }).join("") || `<tr><td colspan="${head().length + 1}" class="no_list">${q ? "검색 결과가 없습니다." : "수집하신 이력이 없습니다."}</td></tr>`;
    $("#select_ckb_all", main).checked = slice.length > 0 && slice.every((r) => chks.has(r.id));
    pager($(".pager", main), page, pages, (p) => { page = p; draw(); });
    clearTimeout(poll);
    if (rows.some((r) => r.job?.state === "running")) poll = setTimeout(async () => { await load(); draw(); drawAside(); }, 5000);
  };
  const drawAside = async () => {
    const box = $("#preview_data", main);
    const picked = [...chks].map((id) => all.find((m) => m.id === id)).filter(Boolean);
    if (!picked.length) {
      box.innerHTML = `<section class="pd20"><div class="boxchoice preview"><h6>-</h6><span>-</span></div>
        <table class="tbl01 mt15"><thead><tr><th>채널</th><th>섹션</th><th>수집량(건)</th><th>용량</th><th>원문</th></tr></thead>
        <tbody><tr><td colspan="5">조회할 데이터를 선택해주세요.</td></tr></tbody></table></section>`;
      return;
    }
    // 보유데이터는 카드 없이 표 하나에 행만 늘린다 (TEXTOM 수집리스트 보유데이터 탭)
    const eyeOf = (m, src) => `<button class="btn line lavender sm" data-preview="${m.id}" data-src="${esc(src)}"><i class="fas fa-eye"></i> 미리보기</button>`;
    if (picked.every((m) => m.origin === "upload")) {
      box.innerHTML = `<section class="pd20"><table class="tbl01"><thead><tr><th>데이터명</th><th>수집날짜</th><th>용량</th><th>원문</th></tr></thead>
        <tbody>${picked.map((m) => `<tr><td class="l">${esc(m.name)}</td><td>${esc(m.created.slice(0, 10))}</td><td>${fmtSize(m.size)}</td><td>${eyeOf(m, "")}</td></tr>`).join("")}</tbody></table>${picked.map(researchActions).join("")}</section>`;
      return;
    }
    const sections = await Promise.all(picked.map(async (m) => {
      const chans = await api(`/api/datasets/${m.id}/channels`);
      const eye = (src) => `<button class="btn line lavender sm" data-preview="${m.id}" data-src="${esc(src)}"><i class="fas fa-eye"></i> 미리보기</button>`;
      let headRow, body;
      if (m.origin === "upload") {
        headRow = "<th>데이터명</th><th>수집날짜</th><th>용량</th><th>원문</th>";
        body = `<tr><td>${esc(m.name)}</td><td>${esc(m.created.slice(0, 10))}</td><td>${fmtSize(m.size)}</td><td>${eye("")}</td></tr>`;
      } else if (m.origin === "academic") {
        headRow = "<th>채널</th><th>수집량(건)</th><th>용량</th><th>원문</th>";
        body = chans.map((c) => `<tr><td>${esc(sourceLabel(c.source))}</td><td>${c.count.toLocaleString()}</td><td>${fmtSize(c.size)}</td><td>${eye(c.source)}</td></tr>`).join("");
      } else {
        headRow = "<th>채널</th><th>섹션</th><th>수집량(건)</th><th>용량</th><th>원문</th>";
        body = chans.map((c) => { const [p, k] = c.source.split(":");
          return `<tr><td>${esc(sourceLabel(p))}</td><td>${esc(k ? sourceLabel(k) : "-")}</td><td>${c.count.toLocaleString()}</td><td>${fmtSize(c.size)}</td><td>${eye(c.source)}</td></tr>`; }).join("");
      }
      return `<section class="pd20"><div class="boxchoice preview"><h6>▸ ${esc(m.name)}</h6><span>${esc(termOf(m).replace("~", " ~ "))}</span></div>
        <table class="tbl01 mt15"><thead><tr>${headRow}</tr></thead><tbody>${body}</tbody></table>${researchActions(m)}</section>`;
    }));
    box.innerHTML = sections.join("");
  };
  const toggle = (id, on) => { if (on) chks.add(id); else chks.delete(id); };
  $$(".tab_fd a", main).forEach((a) => (a.onclick = () => {
    tab = a.dataset.tab; page = 1; chks.clear();
    $$(".tab_fd a", main).forEach((x) => x.classList.toggle("on", x === a));
    draw(); drawAside();
  }));
  const search = () => { q = $("#search_keyword", main).value.trim(); page = 1; draw(); };
  $("#btn_search", main).onclick = search;
  $("#search_keyword", main).addEventListener("keydown", (e) => e.key === "Enter" && search());
  $(".collect_list", main).addEventListener("click", (e) => {
    if (e.target.id === "select_ckb_all") {
      const on = e.target.checked;
      $$(".collect_list tbody tr[data-id]", main).forEach((tr) => toggle(tr.dataset.id, on));
    } else {
      const tr = e.target.closest("tbody tr[data-id]");
      if (!tr) return;
      e.preventDefault();
      toggle(tr.dataset.id, !chks.has(tr.dataset.id));
    }
    draw(); drawAside();
  });
  $("#preview_data", main).addEventListener("click", (e) => {
    const b = e.target.closest("[data-preview]");
    if (b) openWin("preview", { ds: b.dataset.preview, src: b.dataset.src }, "preview", 900, 900);
  });
  $(".btn_delete", main).onclick = async () => {
    if (!chks.size) return ui.alert("삭제할 데이터를 선택해주세요.");
    if (!(await ui.confirm("선택한 데이터를 삭제하시겠습니까?"))) return;
    for (const id of chks) if (!id.startsWith("job_")) await api(`/api/datasets/${id}`, { method: "DELETE" }).catch((err) => toast(err.message, true));
    chks.clear();
    await load(); draw(); drawAside();
  };
  $("#btn_clean_data", main).onclick = async () => {
    if (!chks.size) return ui.alert("데이터가 선택되지 않았습니다.");
    if ([...chks].some((id) => id.startsWith("job_"))) return ui.alert("수집이 완료되지 않은 데이터가 있습니다. 수집 완료 후 시도해주세요.");
    if (!(await ui.confirm("선택한 데이터를 전처리하시겠습니까?"))) return;
    go("refine", { ds: [...chks].join(",") });  // 여러 개는 전처리 화면의 '데이터 통합하기'로 합친다
  };
  await load();
  const first = all.find((m) => m.id === params.ds);
  if (first) tab = Object.keys(TABS).find((t) => TABS[t].includes(first.origin));
  $$(".tab_fd a", main).forEach((x) => x.classList.toggle("on", x.dataset.tab === tab));
  draw(); drawAside();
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
