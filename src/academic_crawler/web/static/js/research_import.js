// 기존 보유데이터 업로드와 별도로, 컬럼을 명시해 리뷰·커뮤니티 표를 가져온다.
import { $, $$, api, esc, loadingHtml } from "./util.js";

const FIELDS = { content: "본문 (필수)", title: "제목", source: "출처", date: "날짜", url: "원문 URL", platform_id: "플랫폼 ID", parent_id: "상위 글 ID", parent_url: "상위 글 URL", rating: "평점", rating_scale: "평점 척도", published_at: "게시 시각" };
const ALIASES = { content: ["content", "본문", "내용", "리뷰", "댓글"], title: ["title", "제목"], source: ["source", "출처", "채널"], date: ["date", "날짜", "일자"], url: ["url", "URL", "링크"], platform_id: ["platform_id", "id", "ID"], parent_id: ["parent_id"], parent_url: ["parent_url"], rating: ["rating", "평점", "별점"], rating_scale: ["rating_scale", "평점척도"], published_at: ["published_at", "게시시각"] };
export async function render(main) {
  main.innerHTML = `<div class="research contents"><section class="research_card"><h2>리뷰·커뮤니티 가져오기</h2><p>xlsx 또는 csv의 컬럼을 지정하고 전체 오류를 확인한 뒤 가져옵니다.</p><div class="research_controls"><label>표 파일 <input type="file" accept=".xlsx,.csv" data-file></label><label>데이터 이름 <input data-name required maxlength="200"></label><label>데이터 종류 <select data-preset><option value="review">리뷰</option><option value="community">커뮤니티·댓글</option><option value="general">일반 문서</option></select></label></div><p data-status role="status" aria-live="polite">파일을 선택하세요.</p></section>
    <section class="research_card" data-mapping hidden><h3>컬럼 매핑</h3><p>본문은 필수입니다. 연결하지 않은 선택 항목은 가져오지 않습니다.</p><div class="research_mapping" data-fields></div><div class="research_controls"><button class="btn light_grey" data-preview>전체 행 검증·미리보기</button><button class="btn mint" data-import disabled>검증한 데이터 가져오기</button></div><p data-current>매핑 후 검증을 실행하세요.</p></section><section class="research_card" data-preview-box hidden></section></div>`;
  const root = $(".research", main), status = $("[data-status]", root), importButton = $("[data-import]", root);
  let upload = null, previewKey = "", valid = false, busy = false, changeSerial = 0;
  const mapping = () => Object.fromEntries($$('[data-field]', root).map((el) => [el.dataset.field, el.value]).filter(([, value]) => value));
  const request = () => ({ upload_id: upload.upload_id, preset: $("[data-preset]", root).value, mapping: mapping() });
  const key = () => JSON.stringify(request());
  const invalidate = () => { changeSerial++; valid = false; importButton.disabled = true; $("[data-current]", root).textContent = "설정을 바꿨습니다. 전체 행 검증을 다시 실행하세요."; };
  const act = async (fn) => {
    if (busy) return; busy = true;
    const controls = $$('button, input, select', root); controls.forEach((el) => { el.dataset.wasDisabled = String(el.disabled); el.disabled = true; });
    try { await fn(); } catch (e) { if (main.isConnected) { status.textContent = e.message; status.className = "research_error"; } } finally { busy = false; if (main.isConnected) { controls.forEach((el) => { el.disabled = el.dataset.wasDisabled === "true"; delete el.dataset.wasDisabled; }); importButton.disabled = !valid || !upload || previewKey !== key(); } }
  };
  $("[data-file]", root).onchange = (e) => act(async () => {
    const file = e.target.files[0]; upload = null; invalidate(); $("[data-mapping]", root).hidden = true; $("[data-preview-box]", root).hidden = true;
    if (!file) return;
    if (!/\.(xlsx|csv)$/i.test(file.name)) throw new Error("xlsx 또는 csv 파일을 선택하세요.");
    status.className = ""; status.textContent = "파일을 업로드합니다.";
    const fd = new FormData(); fd.append("file", file); const result = await api("/api/upload", { method: "POST", body: fd }); if (!main.isConnected) return;
    upload = result; $("[data-name]", root).value = file.name.replace(/\.(xlsx|csv)$/i, "");
    $("[data-fields]", root).innerHTML = Object.entries(FIELDS).map(([field, label]) => { const detected = upload.detected?.[field] || ALIASES[field].find((a) => upload.columns.includes(a)); return `<label>${esc(label)}<select data-field="${field}" ${field === "content" ? "required" : ""}><option value="">지정 안 함</option>${upload.columns.map((c) => `<option value="${esc(c)}" ${c === detected ? "selected" : ""}>${esc(c)}</option>`).join("")}</select></label>`; }).join("");
    $("[data-mapping]", root).hidden = false; status.textContent = `${file.name} · ${upload.columns.length}개 컬럼. 매핑을 확인하고 검증하세요.`;
  });
  $("[data-fields]", root).onchange = invalidate; $("[data-preset]", root).onchange = invalidate;
  $("[data-preview]", root).onclick = () => act(async () => {
    if (!mapping().content) throw new Error("본문 컬럼을 지정하세요.");
    const payload = request(), serial = changeSerial, validatedKey = JSON.stringify(payload), box = $("[data-preview-box]", root); box.hidden = false; box.innerHTML = loadingHtml("전체 행을 검증합니다.");
    const preview = await api("/api/upload/preview", { json: payload }); if (!main.isConnected || serial !== changeSerial) return;
    previewKey = validatedKey; valid = !preview.errors.length;
    $("[data-current]", root).textContent = valid ? `전체 ${preview.total}행 검증 완료. 가져올 수 있습니다.` : `전체 ${preview.total}행에서 오류 ${preview.errors.length}개. 원본 파일 또는 매핑을 수정하세요.`;
    box.innerHTML = `<h3>원본 미리보기 (첫 ${preview.rows.length}행 / 전체 ${preview.total}행)</h3><div class="research_table"><table class="tbl01"><thead><tr><th>파일 행</th>${preview.columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>${preview.rows.map((r, i) => `<tr><td>${i + 2}</td>${preview.columns.map((c) => `<td>${esc(r[c])}</td>`).join("")}</tr>`).join("")}</tbody></table></div><h4>전체 검증 오류 (${preview.errors.length}개)</h4>${preview.errors.length ? `<ul class="research_error">${preview.errors.map((e) => `<li>${e.row ? `파일 ${e.row}행` : "매핑"}: ${esc(e.message)}</li>`).join("")}</ul>` : "<p>오류가 없습니다.</p>"}`;
    status.textContent = valid ? "전체 행 검증을 완료했습니다." : "오류를 수정한 뒤 다시 검증하세요.";
  });
  $("[data-import]", root).onclick = () => act(async () => {
    if (!valid || previewKey !== key()) throw new Error("현재 매핑으로 전체 행 검증을 먼저 실행하세요.");
    const name = $("[data-name]", root).value.trim(); if (!name) throw new Error("데이터 이름을 입력하세요.");
    const result = await api("/api/upload/import", { json: { ...request(), name } }); if (!main.isConnected) return;
    valid = false; status.textContent = "데이터를 가져왔습니다.";
    $("[data-preview-box]", root).innerHTML = `<h3>가져오기 완료</h3><p>${esc(result.name)} · ${esc(result.count)}건</p><div class="research_controls"><a class="btn mint" href="#/research?ds=${esc(result.id)}">연구·근거 열기</a><a class="btn light_grey" href="#/collects?ds=${esc(result.id)}">수집리스트 열기</a></div>`;
  });
}
