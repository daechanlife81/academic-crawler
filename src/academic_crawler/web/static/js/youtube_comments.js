// 저장된 동영상에서 댓글을 별도 로컬 데이터셋으로 모은다.
import { $, $$, api, esc, waitJob, loadingHtml } from "./util.js";
import { safeResearchUrl } from "./research.js";

const REASONS = { commentsDisabled: "댓글 사용 중지", quotaExceeded: "일일 할당량 초과", dailyLimitExceeded: "일일 한도 초과", request_budget: "요청 상한 도달", per_video_cap: "동영상별 저장 상한 도달", missing_key: "YouTube 키 없음", network_error: "네트워크 오류", invalid_response: "응답 형식 오류", forbidden: "접근 제한", videoNotFound: "동영상 없음", keyInvalid: "키 오류", accessNotConfigured: "API 설정 필요", insufficientPermissions: "권한 부족" };
export async function render(main, params = {}) {
  main.innerHTML = `<div class="research contents"><section class="research_card"><h2>YouTube 댓글 수집</h2><p>저장된 동영상을 선택해 댓글을 새 데이터셋으로 수집합니다. 날짜는 댓글 게시일(UTC) 기준입니다.</p><p data-status role="status" aria-live="polite"></p><div data-body>${loadingHtml()}</div></section></div>`;
  const root = $(".research", main), body = $("[data-body]", root), status = $("[data-status]", root);
  if (!params.ds) { body.innerHTML = '<p>수집리스트에서 YouTube 동영상 데이터를 선택하세요. <a href="#/collects">수집리스트</a></p>'; return; }
  const base = `/api/datasets/${encodeURIComponent(params.ds)}/youtube-comments`, response = await api(`${base}/videos`);
  if (!main.isConnected) return;
  const videos = response.videos; let estimate = null, estimateKey = "", busy = false;
  body.innerHTML = `<div class="research_table"><table class="tbl01"><thead><tr><th>선택 (최대 50개)</th><th>저장 문서</th><th>동영상</th></tr></thead><tbody>${videos.map((v, i) => { const safe = safeResearchUrl(v.url); return `<tr><td><input type="checkbox" data-video="${esc(v.id)}" ${i < 10 ? "checked" : ""} aria-label="${esc(v.title || v.id)} 선택"></td><td>${esc(v.no)}</td><td>${safe ? `<a href="${esc(safe)}" target="_blank" rel="noopener noreferrer">${esc(v.title || v.id)}</a>` : esc(v.title || v.id)}</td></tr>`; }).join("") || '<tr><td colspan="3">저장된 YouTube 동영상이 없습니다.</td></tr>'}</tbody></table></div>
    <p data-selected></p><div class="research_controls"><label>영상별 최대 댓글 <input data-per-video type="number" value="100" min="1" max="500"></label><label><input type="checkbox" data-replies> 답글 포함</label><label>요청 상한 <input data-budget type="number" value="100" min="1" max="500"></label><label>게시 시작일 <input type="date" data-start></label><label>게시 종료일 <input type="date" data-end></label></div>
    <div class="research_controls"><button class="btn light_grey" data-estimate ${videos.length ? "" : "disabled"}>요청량 확인</button><button class="btn mint" data-start-job disabled>확인한 상한으로 댓글 수집 시작</button></div><div data-estimate-view></div><div data-result></div>`;
  const request = () => {
    const video_ids = $$('[data-video]:checked', root).map((el) => el.dataset.video);
    if (!video_ids.length || video_ids.length > 50) throw new Error("동영상을 1~50개 선택하세요.");
    const per_video = +$("[data-per-video]", root).value, request_budget = +$("[data-budget]", root).value;
    if (![per_video, request_budget].every((n) => Number.isInteger(n) && n >= 1 && n <= 500)) throw new Error("영상별 댓글 수와 요청 상한은 1~500 정수로 입력하세요.");
    const start = $("[data-start]", root).value || null, end = $("[data-end]", root).value || null;
    if (start && end && start > end) throw new Error("시작일은 종료일보다 늦을 수 없습니다.");
    return { video_ids, max_videos: video_ids.length, per_video, include_replies: $("[data-replies]", root).checked, request_budget, start, end };
  };
  const invalidate = () => { estimate = null; $("[data-start-job]", root).disabled = true; $("[data-estimate-view]", root).innerHTML = ""; $("[data-selected]", root).textContent = `${$$('[data-video]:checked', root).length}개 동영상 선택`; };
  const act = async (fn) => {
    if (busy) return; busy = true; const controls = $$('button, input', root); controls.forEach((el) => { el.dataset.wasDisabled = String(el.disabled); el.disabled = true; });
    try { await fn(); } catch (e) { if (main.isConnected) { status.textContent = e.message; status.className = "research_error"; } } finally { busy = false; if (main.isConnected) { controls.forEach((el) => { el.disabled = el.dataset.wasDisabled === "true"; delete el.dataset.wasDisabled; }); $("[data-start-job]", root).disabled = !estimate; } }
  };
  $$('input', root).forEach((el) => el.addEventListener("input", invalidate)); invalidate();
  $("[data-estimate]", root).onclick = () => act(async () => {
    const payload = request(); estimate = await api(`${base}/estimate`, { json: payload }); if (!main.isConnected) return;
    estimateKey = JSON.stringify(payload); status.className = ""; status.textContent = "선택 내용과 상한을 확인한 뒤 시작 버튼으로 수집하세요.";
    $("[data-estimate-view]", root).innerHTML = `<div class="research_estimate">동영상 ${estimate.videos.length}개 · 최대 저장 ${estimate.max_documents}건 · 요청 상한 ${estimate.max_requests}회 · YouTube 할당량 최대 ${estimate.quota_units} 단위<p>날짜 필터와 답글 조회도 요청을 사용합니다. 상한에 도달하면 받은 댓글을 보존하고 일부 완료로 표시합니다.</p></div>`;
  });
  $("[data-start-job]", root).onclick = () => act(async () => {
    const payload = request(); if (!estimate || estimateKey !== JSON.stringify(payload)) throw new Error("현재 선택으로 요청량을 다시 확인하세요.");
    estimate = null; status.className = ""; status.textContent = "댓글 수집을 시작합니다.";
    const { job_id } = await api(base, { json: payload });
    const job = await waitJob(job_id, (msg) => { if (!main.isConnected) throw new Error("화면 이동"); status.textContent = msg; }); if (!main.isConnected) return;
    const result = job.result; status.textContent = result.complete ? "댓글 수집을 완료했습니다." : "일부 동영상만 수집했습니다. 동영상별 사유를 확인하세요.";
    $("[data-result]", root).innerHTML = `<h3>동영상별 수집 결과</h3><p>사용 요청 ${esc(result.requests)}회${result.dataset ? " · 댓글 데이터셋 저장됨" : " · 저장한 댓글 없음"}</p><div class="research_table"><table class="tbl01"><thead><tr><th>동영상</th><th>상태</th><th>저장 댓글</th><th>사유</th></tr></thead><tbody>${(result.videos || []).map((v) => `<tr><td>${esc(videos.find((video) => video.id === v.id)?.title || v.id)}</td><td>${esc(({ done: "완료", partial: "일부 완료", skipped: "건너뜀", error: "실패" })[v.state] || v.state)}</td><td>${esc(v.count)}</td><td>${esc(REASONS[v.reason] || v.reason || "-")}</td></tr>`).join("")}</tbody></table></div>${result.dataset ? `<div class="research_controls"><a class="btn mint" href="#/collects?ds=${esc(result.dataset)}">댓글 수집리스트 열기</a><a class="btn light_grey" href="#/research?ds=${esc(result.dataset)}">댓글 연구·근거 열기</a></div>` : ""}`;
  });
}
