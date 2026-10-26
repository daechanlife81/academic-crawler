// Owned sources and frozen recognition evidence; each action is explicit.
import { $, api, esc, fmt } from "./util.js";

let pageToken = 0;
export const leave = () => { pageToken++; };
const waitJob = async (id, current, message) => {
  while (current()) {
    const job = await api(`/api/jobs/${encodeURIComponent(id)}`);
    if (!current()) return;
    if (job.state === "done") return job.result;
    if (job.state === "error") throw new Error(job.message);
    message(job.message);
    await new Promise((resolve) => setTimeout(resolve, 2000));
  }
};
const timestamp = (ms) => `${(Number(ms) / 1000).toFixed(3)}초`;
const datasetLinks = (id) => id ? `<a href="#/collects?ds=${encodeURIComponent(id)}">수집리스트</a> · <a href="#/refine?ds=${encodeURIComponent(id)}">정제하기</a> · <a href="#/discovery?ds=${encodeURIComponent(id)}">이 자료로 탐색 준비</a>` : "데이터셋 없음 · 빈 인식 결과";

export async function render(main, params) {
  const token = ++pageToken, alive = () => token === pageToken && main.isConnected;
  let selection = "", selectSerial = 0, runSerial = 0, listSerial = 0, modelSerial = 0;
  let importing = false, preparing = false, modelStates = [], selectedReady = false;
  const busyMedia = new Set();
  main.innerHTML = `<div class="research contents media_page">
    <section class="research_card"><h2>미디어 전사·프레임 OCR</h2><p>최대 250MiB·30분 미디어를 로컬에 보관합니다. 음성 전사와 균등 샘플 프레임의 한국어·영어 문자 인식은 각각 직접 실행하세요.</p>
      <p class="guide">인식 오류가 있을 수 있습니다. 프레임 샘플 사이의 장면은 포함하지 않으며 객체·사람 신원을 판별하지 않습니다. 원본·프레임·실행 기록은 디스크에 계속 남고 자동 삭제되지 않습니다.</p></section>
    <section class="research_card"><h3>실행 환경·로컬 모델</h3><div data-runtime>실행 도구 상태 확인 중…</div><div data-models>모델 상태 확인 중…</div><p data-model-status role="status" aria-live="polite"></p>
      <p class="guide">상태 조회는 파일을 다운로드하지 않습니다. 모델 파일 준비 버튼을 직접 누르면 표시된 무료 고정 파일을 내려받습니다. 모델 준비의 전체 완료 시간은 네트워크에 따라 달라집니다.</p></section>
    <section class="research_card"><h3>미디어 가져오기</h3><form data-import><fieldset data-import-controls><legend>로컬 파일 또는 공개 직접 URL</legend>
      <label>자료 이름 (선택) <input data-name maxlength="200"></label><label>파일 <input data-file type="file" accept="audio/*,video/*"></label>
      <button class="btn mint" type="submit" data-mode="upload">파일 업로드·검증</button><label>공개 직접 파일 URL <input data-url type="url" maxlength="2000" placeholder="https://…"></label>
      <button class="btn light_grey" type="submit" data-mode="download">URL 다운로드·검증</button></fieldset></form><p class="guide">MP4/MOV/MKV/WebM/WAV/FLAC/MP3/OGG/AAC 계열. URL은 공개 HTTP(S) 파일만 지원하며 로그인·쿠키·사이트 추출은 지원하지 않습니다.</p>
      <p data-import-status role="status" aria-live="polite"></p></section>
    <section class="research_card"><h3>보관 미디어 · 최근 50개</h3><button class="btn light_grey" data-refresh>목록 새로고침</button><div data-list>목록 확인 중…</div></section>
    <section class="research_card"><h3>선택 미디어·실행</h3><div data-detail>보관한 미디어를 선택하세요.</div><fieldset data-process disabled><legend>명시적 로컬 처리</legend>
      <label>결과 자료 이름 (선택) <input data-run-name maxlength="200"></label><label>음성 언어 <select data-language><option value="auto">자동 감지</option><option value="ko">한국어</option><option value="en">영어</option></select></label>
      <button class="btn violet" data-transcribe>음성 전사 실행</button><label>최대 프레임 수 <input data-count type="number" min="1" max="30" step="1" value="10"></label><button class="btn mint" data-frames>프레임 OCR 실행</button></fieldset>
      <p data-process-status role="status" aria-live="polite"></p><div data-history></div></section><div data-result></div></div>`;
  const show = (selector, value) => { $(selector, main).textContent = value; };
  const drawModels = () => {
    $("[data-models]", main).innerHTML = modelStates.filter((m) => ["whisper", "ocr"].includes(m.key)).map((m) => `<article><h4>${esc(m.title)} (${esc(m.key)})</h4>
      <p>예상 무료 파일 다운로드 ${fmt(m.download_bytes)}바이트 (약 ${fmt(Math.ceil(m.download_bytes / 1000000))}MB) · 파일 ${m.model_ready ? "준비됨" : "미준비"} · 실행 환경 ${m.runtime_ready ? "준비됨" : "미준비"}</p>
      ${!m.runtime_ready ? `<p>설치 안내: <code>${esc(m.install_hint)}</code></p>` : ""}<button class="btn light_grey" data-setup="${esc(m.key)}" ${preparing || m.model_ready ? "disabled" : ""}>${esc(m.key)} 파일 준비 · 무료 다운로드</button></article>`).join("");
  };
  const loadList = async () => {
    const serial = ++listSerial;
    try {
      const rows = await api("/api/media");
      if (!alive() || serial !== listSerial) return;
      $("[data-list]", main).innerHTML = rows.map((m) => `<p><button class="btn light_grey" data-media="${esc(m.id)}">${esc(m.name)}</button> · ${esc(m.state)} · ${esc(m.created)}${m.message ? ` · ${esc(m.message)}` : ""}</p>`).join("") || "보관한 미디어가 없습니다.";
    } catch (e) { if (alive() && serial === listSerial) show("[data-list]", e.message); }
  };
  const drawResult = (data) => {
    const r = data.result;
    if (!r) { show("[data-result]", `${data.state} · ${data.message || "완료 결과가 아직 없습니다."}`); return; }
    const base = `/api/media/${encodeURIComponent(data.media_id)}/runs/${encodeURIComponent(data.id)}`;
    $("[data-result]", main).innerHTML = `<section class="research_card"><h3>보관한 실행 결과</h3><p>${esc(data.state)} · ${esc(data.message || "")}</p><p>문서 ${fmt(r.document_count)}개 · ${datasetLinks(data.dataset || r.dataset)}</p>
      ${data.state === "error" ? '<p class="guide">저장 단계 오류가 있는 보존 근거입니다. 다운로드는 당시 저장된 파일 그대로이며, 데이터셋 연결 정보는 위 실행 상태를 확인하세요.</p>' : ""}
      <a class="btn light_grey" href="${base}/export" download>당시 원문·설정·결과 JSON 다운로드</a>
      ${(r.notice || []).map((n) => `<p class="guide">${esc(n)}</p>`).join("")}
      ${r.info.kind === "transcript" ? `<h4>첫 ${fmt(Math.min(20, r.documents.length))}개 / 전체 ${fmt(r.document_count)}개 전사 구간</h4>${r.documents.slice(0, 20).map((d) => `<article class="research_sentence"><p>${timestamp(d.start_ms)} ~ ${timestamp(d.end_ms)} · ${esc(d.cue_id)}</p><p class="research_text">${esc(d.content)}</p></article>`).join("")}` : ""}
      ${(r.frames || []).map((f) => `<article class="research_sentence"><h4>프레임 ${esc(f.index)} · ${timestamp(f.time_ms)}</h4>
        <img src="${base}/frames/${encodeURIComponent(f.index)}" alt="보관한 샘플 프레임 ${esc(f.index)}" loading="lazy" style="max-width:100%;height:auto">
        <p>OCR 엔진 단어 평균 점수: ${f.confidence == null ? "없음" : Number(f.confidence).toFixed(2)} (확률 아님)</p><p class="research_text">${esc(f.text || "인식한 문자가 없습니다.")}</p>
        <details><summary>인식 단어·위치·엔진 점수 근거</summary><pre>${esc(JSON.stringify(f.words, null, 2))}</pre></details><p class="research_meta">프레임 SHA256 ${esc(f.sha256)}</p></article>`).join("")}
      <details><summary>원본 해시·모델·설정·실제 디코딩 길이</summary><pre>${esc(JSON.stringify({ media_sha256: r.info.media_sha256, probe: r.info.probe, decoded_duration_ms: r.info.decoded_duration_ms, model: r.info.model, settings: r.info.settings }, null, 2))}</pre></details></section>`;
  };
  const selectRun = async (mid, rid) => {
    const serial = ++runSerial, current = () => alive() && serial === runSerial && selection === mid;
    try { const data = await api(`/api/media/${encodeURIComponent(mid)}/runs/${encodeURIComponent(rid)}`); if (current()) drawResult(data); }
    catch (e) { if (current()) show("[data-result]", e.message); }
  };
  const selectMedia = async (mid) => {
    const serial = ++selectSerial, current = () => alive() && serial === selectSerial && selection === mid;
    selection = mid; selectedReady = false; runSerial++; $("[data-process]", main).disabled = true;
    show("[data-process-status]", ""); show("[data-detail]", "미디어 상태 확인 중…"); show("[data-history]", ""); show("[data-result]", "");
    try {
      const m = await api(`/api/media/${encodeURIComponent(mid)}`);
      if (!current()) return;
      $("[data-detail]", main).innerHTML = `<h4>${esc(m.name)}</h4><p>${esc(m.id)} · ${esc(m.state)} · ${fmt(m.bytes || 0)}바이트</p>${m.message ? `<p>${esc(m.message)}</p>` : ""}${m.state === "ready" ? `<a href="/api/media/${encodeURIComponent(mid)}/source" download>보관 원본 파일 다운로드</a><p>길이 ${timestamp(m.probe.duration_ms)} · 음성 ${m.probe.has_audio ? "있음" : "없음"} · 영상 ${m.probe.has_video ? "있음" : "없음"}</p><p class="research_meta">SHA256 ${esc(m.sha256)}</p>` : ""}`;
      selectedReady = m.state === "ready";
      $("[data-process]", main).disabled = busyMedia.has(mid) || !selectedReady;
      $("[data-transcribe]", main).disabled = !m.probe?.has_audio;
      $("[data-frames]", main).disabled = !m.probe?.has_video;
      $("[data-history]", main).innerHTML = `<h4>보관 실행 이력</h4>${m.runs.map((r) => `<p><button class="btn light_grey" data-run="${esc(r.id)}">${esc(r.operation)} · ${esc(r.created)}</button> · ${esc(r.state)}${r.message ? ` · ${esc(r.message)}` : ""}</p>`).join("") || "실행 기록이 없습니다."}`;
    } catch (e) { if (current()) show("[data-detail]", e.message); }
  };
  $("[data-refresh]", main).onclick = loadList;
  $("[data-list]", main).onclick = (e) => { if (e.target.dataset.media) selectMedia(e.target.dataset.media); };
  $("[data-history]", main).onclick = (e) => { if (e.target.dataset.run) selectRun(selection, e.target.dataset.run); };
  $("[data-import]", main).onsubmit = async (e) => {
    e.preventDefault(); if (importing) return;
    const current = alive, mode = e.submitter?.dataset.mode;
    importing = true; $("[data-import-controls]", main).disabled = true;
    try {
      const name = $("[data-name]", main).value.trim();
      let started;
      if (mode === "upload") {
        const file = $("[data-file]", main).files[0];
        if (!file || !file.size || file.size > 250 * 1024 * 1024) throw new Error("비어 있지 않은 250MiB 이하 파일을 선택하세요.");
        const body = new FormData(); body.append("file", file); body.append("name", name);
        show("[data-import-status]", "파일을 서버에 보관합니다…");
        started = await api("/api/media/upload", { method: "POST", body });
      } else {
        const url = $("[data-url]", main).value.trim();
        if (!/^https?:\/\//i.test(url)) throw new Error("공개 HTTP(S) 직접 파일 주소를 입력하세요.");
        started = await api("/api/media/download", { json: { url, name } });
      }
      if (!current()) return;
      const result = await waitJob(started.job_id, current, (m) => show("[data-import-status]", m));
      if (!current()) return;
      show("[data-import-status]", `검증 완료 · ${result.media_id}`); await loadList();
    } catch (e) { if (current()) { show("[data-import-status]", e.message); await loadList(); } }
    finally { if (current()) { importing = false; $("[data-import-controls]", main).disabled = false; } }
  };
  const process = async (operation) => {
    if (!selection || busyMedia.has(selection)) return;
    const mid = selection, serial = selectSerial;
    const current = () => alive() && selection === mid && serial === selectSerial;
    busyMedia.add(mid); $("[data-process]", main).disabled = true;
    try {
      const name = $("[data-run-name]", main).value.trim();
      const count = Number($("[data-count]", main).value);
      if (operation === "frames" && (!Number.isInteger(count) || count < 1 || count > 30)) throw new Error("프레임 수는 1~30 정수여야 합니다.");
      const body = operation === "transcribe" ? { name, language: $("[data-language]", main).value } : { name, max_frames: count };
      const started = await api(`/api/media/${encodeURIComponent(mid)}/${operation}`, { json: body });
      if (!current()) return;
      await waitJob(started.job_id, current, (m) => show("[data-process-status]", m));
      if (!current()) return;
      busyMedia.delete(mid);
      const refresh = selectSerial + 1; await selectMedia(mid);
      if (alive() && selection === mid && refresh === selectSerial) { show("[data-process-status]", "완료 · 원문과 실행 설정을 보관했습니다."); await selectRun(mid, started.run_id); }
    } catch (e) { if (current()) { busyMedia.delete(mid); const refresh = selectSerial + 1; await selectMedia(mid); if (alive() && selection === mid && refresh === selectSerial) show("[data-process-status]", e.message); } }
    finally { busyMedia.delete(mid); if (alive() && selection === mid) $("[data-process]", main).disabled = !selectedReady; }
  };
  $("[data-transcribe]", main).onclick = () => process("transcribe");
  $("[data-frames]", main).onclick = () => process("frames");
  $("[data-models]", main).onclick = async (e) => {
    const key = e.target.dataset.setup;
    if (preparing || !["whisper", "ocr"].includes(key) || !modelStates.some((m) => m.key === key && !m.model_ready)) return;
    const serial = ++modelSerial, current = () => alive() && serial === modelSerial;
    preparing = true; drawModels();
    try {
      const started = await api(`/api/models/${key}/setup`, { method: "POST" }); if (!current()) return;
      const state = await waitJob(started.job_id, current, (m) => show("[data-model-status]", m)); if (!current()) return;
      modelStates = modelStates.map((m) => m.key === key ? state : m); show("[data-model-status]", "모델 파일 준비 완료. 실행 환경 상태도 확인하세요.");
    } catch (e) { if (current()) show("[data-model-status]", e.message); }
    finally { if (current()) { preparing = false; drawModels(); } }
  };
  const modelsRequest = ++modelSerial;
  await Promise.allSettled([
    loadList(),
    api("/api/models").then((data) => { if (alive() && modelsRequest === modelSerial) { modelStates = data; drawModels(); } }).catch((e) => { if (alive() && modelsRequest === modelSerial) show("[data-models]", e.message); }),
    api("/api/media/runtime").then((data) => { if (alive()) { $("[data-runtime]", main).innerHTML = Object.entries(data.tools).map(([key, value]) => `<p>${esc(key)}: ${value.ready ? "준비됨" : "미준비"} ${esc(value.version || "")}</p>`).join("") + `<p>${esc(data.install_hint)}</p>`; } }).catch((e) => { if (alive()) show("[data-runtime]", e.message); }),
    /^[0-9a-f]{12}$/.test(params.media || "") ? selectMedia(params.media) : Promise.resolve(),
  ]);
}
