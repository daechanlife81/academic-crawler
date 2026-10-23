// 데이터 미리보기 (새 창 900×900, TEXTOM 수집리스트 '원문 미리보기'): 채널(섹션)별 원문 표
import { $, api, esc, sourceLabel, fmtSize } from "./util.js";
import { pager } from "./datasets.js";

export async function render(main, params) {
  const m = await api(`/api/datasets/${params.ds}`);
  const src = params.src || "", v = params.v || "";  // v 가 있으면 정제 데이터
  main.innerHTML = `<div class="win_page">
    <div class="win_head"><h1>데이터 미리보기</h1></div>
    <div class="win_body">
      <div class="boxchoice preview"><h6>▸ ${esc(m.name)}</h6><span>${v ? "정제 데이터" : esc(src ? sourceLabel(src) : "전체 채널")} · ${fmtSize(m.size)}</span></div>
      <div class="tbl_top"><label>총 <b><em id="total">-</em></b> 건</label>
        <div class="search_input"><input type="text" id="q" placeholder="원문 검색" aria-label="원문 검색"><a id="go" title="검색"><i class="fas fa-search"></i></a></div></div>
      <div class="win_table"><table class="tbl01"><thead><tr><th>번호</th><th>날짜</th><th>제목</th><th>${v ? "정제 데이터" : "본문"}</th><th>URL</th></tr></thead><tbody></tbody></table></div>
      <div class="pager"></div>
    </div></div>`;
  let page = 1;
  const load = async () => {
    const q = $("#q", main).value.trim();
    const d = await api(`/api/datasets/${m.id}/docs?page=${page}&size=50&src=${encodeURIComponent(src)}&q=${encodeURIComponent(q)}${v ? `&v=${v}` : ""}`);
    $("#total", main).textContent = d.total.toLocaleString();
    $("tbody", main).innerHTML = d.rows.map((r) => `<tr><td>${r.no}</td><td>${esc(r.date || "-")}</td><td class="l">${esc(r.title)}</td>
      <td class="l clip">${esc(v ? r.tokens : r.content)}</td><td>${r.url ? `<a href="${esc(r.url)}" target="_blank" rel="noopener noreferrer" title="${esc(r.url)}"><i class="fas fa-external-link-alt"></i></a>` : "-"}</td></tr>`).join("")
      || `<tr><td colspan="5" class="no_list">데이터가 존재하지 않습니다.</td></tr>`;
    pager($(".pager", main), page, Math.ceil(d.total / 50), (p) => { page = p; load(); });
  };
  const search = () => { page = 1; load(); };
  $("#go", main).onclick = search;
  $("#q", main).addEventListener("keydown", (e) => e.key === "Enter" && search());
  load();
}
