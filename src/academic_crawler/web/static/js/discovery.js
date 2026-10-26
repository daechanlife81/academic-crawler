// 선택한 로컬 자료의 유사도와, 저장 당시 원문·자막을 함께 확인한다.
import { $, api, esc, fmt, sourceLabel } from "./util.js";

let pageToken = 0;
export const leave = () => { pageToken++; };
const methodLabel = (method) => method === "embedding" ? "E5 임베딩" : method === "lsa" ? "LSA" : "TF-IDF";
const waitJob = async (jobId, current, onMessage) => {
  while (current()) {
    const job = await api(`/api/jobs/${encodeURIComponent(jobId)}`);
    if (!current()) return;
    if (job.state === "done") return job.result;
    if (job.state === "error") throw new Error(job.message);
    onMessage(job.message);
    await new Promise((resolve) => setTimeout(resolve, 2000));
  }
};
const time = (ms) => {
  if (!Number.isInteger(ms) || ms < 0) return "-";
  const seconds = Math.floor(ms / 1000);
  return `${String(Math.floor(seconds / 3600)).padStart(2, "0")}:${String(Math.floor(seconds / 60) % 60).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}.${String(ms % 1000).padStart(3, "0")}`;
};
const range = (d) => `${time(d.start_ms)} ~ ${time(d.end_ms)}`;
const safeLink = (value, label) => {
  try {
    const url = new URL(value);
    if (["http:", "https:"].includes(url.protocol)) return `<a href="${esc(url.href)}" target="_blank" rel="noopener noreferrer">${esc(label)}</a>`;
  } catch { /* 원문 URL이 없어도 저장된 근거는 표시한다. */ }
  return "";
};
const datasetLink = (id, label) => `<a href="#/collects?ds=${encodeURIComponent(id)}">${esc(label)}</a>`;

export async function render(main, params) {
  const token = ++pageToken, alive = () => token === pageToken && main.isConnected;
  let datasets = [], history = [], resultSerial = 0, historySerial = 0, subtitleSerial = 0, datasetsReady = false, searching = false, subtitleBusy = false, upload = null;
  let modelStates = [], modelSerial = 0, modelBusy = false;
  const selected = new Set((params.ds || "").split(",").filter(Boolean).slice(0, 5));
  const versions = new Map();
  main.innerHTML = `<div class="research contents discovery_page">
    <section class="research_card"><h2>문서·자막 탐색</h2>
      <p class="research_estimate">검색 계산과 원문은 로컬에 유지됩니다. LSA·TF-IDF는 모델 다운로드가 없고,
        다국어 E5는 아래 모델 관리에서 명시적으로 준비한 무료 모델을 사용합니다. 점수는 상대적 코사인 유사도이며 신뢰도·사실 여부가 아닙니다.</p>
      <p class="guide">데이터셋 1~5개 · 검색 대상 최대 5,000문서·5,000,000자 · 검색어 1~500자 · 결과 1~100건.
        한도를 넘으면 표본을 뽑지 않고 거절합니다. 원문은 제목·본문·영문 초록, 정제 버전은 저장된 토큰으로 검색하며 빈 토큰 행은 제외합니다.</p>
      <form data-search-form><fieldset data-search-controls disabled><legend>탐색 조건</legend>
        <details open><summary>데이터셋과 원문·정제 버전 선택 <span data-selected-count></span></summary><div class="discovery_datasets" data-datasets>데이터셋을 불러오고 있습니다.</div></details>
        <label>검색어 <textarea data-query rows="2" maxlength="500" required placeholder="선택 자료에서 찾을 표현을 입력하세요."></textarea></label>
        <div class="research_controls"><label>계산 방식 <select data-mode><option value="lsa">LSA · 선택 자료의 연관성</option><option value="tfidf">TF-IDF · 표현 유사도</option><option value="embedding">E5 · 다국어 구간 유사도</option></select></label>
          <label>결과 수 <input type="number" data-limit min="1" max="100" step="1" value="20" required></label><button class="btn violet" type="submit">선택 자료 탐색</button></div>
      </fieldset></form><p data-search-status role="status" aria-live="polite">조건을 선택한 뒤 탐색을 실행하세요.</p>
      <p class="guide">LSA는 선택 자료에서만 연관성을 배우며 작은 자료는 TF-IDF로 전환될 수 있습니다. 두 방식은 사전 학습한 동의어·다국어 모델이 아니며 문자 2~4그램 어휘를 최대 20,000개 사용합니다.
        E5는 사전 학습한 다국어 모델로 최대 20,000구간을 비교합니다. 검색어는 접두어·특수 토큰을 포함해 최대 512토큰이며 잘라내지 않습니다. 정제 버전은 저장된 토큰을 검색하며 형태소 분석을 다시 하지 않습니다.</p>
    </section>
    <section class="research_card"><h3>로컬 모델 관리</h3>
      <p class="guide">상태 조회·방식 선택·검색은 모델을 다운로드하지 않습니다. 아래 준비 버튼을 누르면 알려진 고정 모델 파일만 한 번 무료로 내려받습니다.
        이후 추론은 로컬에서 실행하며 파일·임베딩 캐시는 직접 삭제하기 전까지 디스크에 남습니다. Whisper 음성 전사와 프레임 OCR은 <a href="#/media">미디어 전사·프레임 OCR</a>에서 실행합니다.</p>
      <div data-models>모델 상태를 확인하고 있습니다.</div><p data-model-status role="status" aria-live="polite"></p>
    </section>
    <section class="research_card"><h3>저장된 탐색</h3><div class="research_controls"><label class="research_grow">최근 50건 <select data-history disabled><option value="">기록을 불러오고 있습니다.</option></select></label></div>
      <p class="guide">기록 선택과 JSON 다운로드는 당시 원문·조건·결과를 읽습니다. 현재 자료로 재검색하지 않습니다.
        반복 탐색은 로컬 계산 캐시를 재사용할 수 있습니다. 원문을 별도 저장하므로 탐색이 쌓이면 디스크 사용량이 늘어납니다. 자동 삭제는 없습니다.</p></section>
    <div data-results aria-live="polite"></div>
    <section class="research_card"><h3>자막 가져오기</h3><p>UTF-8 SRT·WebVTT 파일만 지원합니다 (BOM 허용, 최대 2MiB·5,000개 자막 구간).
      음성 인식이나 영상·음원 다운로드는 하지 않습니다. 미디어 URL은 원문 참조 링크로만 보관합니다.</p>
      <form data-subtitle-form><fieldset data-subtitle-controls><legend>별도 자막 데이터셋 만들기</legend>
        <div class="research_controls"><label>자막 파일 <input type="file" data-subtitle-file accept=".srt,.vtt" required></label>
          <button class="btn light_grey" type="button" data-subtitle-preview>업로드·미리보기</button></div>
        <div class="research_controls"><label class="research_grow">자료 이름 <input data-subtitle-name maxlength="200" required></label>
          <label class="research_grow">미디어 URL (선택, HTTP·HTTPS) <input type="url" data-media-url maxlength="2000" placeholder="https://…"></label>
          <button class="btn mint" type="submit" data-subtitle-import disabled>미리본 자막 가져오기</button></div>
      </fieldset></form><p data-subtitle-status role="status" aria-live="polite">파일을 선택하고 먼저 미리보기를 확인하세요.</p><div data-subtitle-evidence></div>
      <p class="guide">WebVTT는 텍스트·시간 중심의 지원 범위입니다. NOTE·STYLE·REGION은 검색하지 않습니다.
        겹치는 시간·반복 문구·0초 시작·파일 순서를 유지합니다. 자막의 첫 정제는 중복제거가 꺼져 있습니다.</p>
    </section></div>`;
  const searchControls = $("[data-search-controls]", main), searchStatus = $("[data-search-status]", main), historySelect = $("[data-history]", main);
  const subtitleControls = $("[data-subtitle-controls]", main), subtitleStatus = $("[data-subtitle-status]", main), importButton = $("[data-subtitle-import]", main);
  const modelList = $("[data-models]", main), modelStatus = $("[data-model-status]", main);
  const drawModels = () => {
    modelList.innerHTML = modelStates.map((m) => `<article><h4>${esc(m.title)} (${esc(m.key)})</h4>
      <p>예상 다운로드 약 ${fmt(Math.ceil(m.download_bytes / 1000000))} MB · 파일 ${m.model_ready ? "준비됨" : "미준비"} · 실행 환경 ${m.runtime_ready ? "준비됨" : "미준비"}</p>
      ${!m.runtime_ready ? `<p class="guide">실행 환경 설치 안내: <code>${esc(m.install_hint)}</code></p>` : ""}
      <p class="research_meta">${esc(m.repo)} · 리비전 ${esc(m.revision)}</p>
      <button class="btn light_grey" type="button" data-setup="${esc(m.key)}" ${modelBusy || m.model_ready ? "disabled" : ""}>${esc(m.key)} 모델 파일 준비 · 무료 다운로드</button>
      ${(m.notice || []).map((n) => `<p class="guide">${esc(n)}</p>`).join("")}</article>`).join("");
  };
  modelList.onclick = async (e) => {
    const key = e.target.dataset.setup;
    if (!key || modelBusy || !modelStates.some((m) => m.key === key && !m.model_ready)) return;
    const serial = ++modelSerial, current = () => alive() && serial === modelSerial;
    modelBusy = true; drawModels(); modelStatus.className = ""; modelStatus.textContent = `${key} 모델 준비를 요청합니다…`;
    try {
      const started = await api(`/api/models/${encodeURIComponent(key)}/setup`, { method: "POST" });
      if (!current()) return;
      const state = await waitJob(started.job_id, current, (message) => { modelStatus.textContent = message; });
      if (!current()) return;
      modelStates = modelStates.map((m) => m.key === key ? state : m);
      modelStatus.textContent = state.ready ? `${key} 모델 준비 완료 · 로컬 실행 가능` : `${key} 파일 준비 완료 · 위 실행 환경 설치 안내를 확인하세요.`;
    } catch (e) { if (current()) { modelStatus.textContent = e.message; modelStatus.className = "research_error"; } }
    finally { if (current()) { modelBusy = false; drawModels(); } }
  };

  const drawDatasets = () => {
    $("[data-datasets]", main).innerHTML = datasets.map((d) => `<div class="discovery_dataset"><label class="discovery_choice"><input type="checkbox" data-ds="${esc(d.id)}" ${selected.has(d.id) ? "checked" : ""}>
      <span>${esc(d.name)} · ${fmt(d.count)}건</span></label><select data-version="${esc(d.id)}" aria-label="${esc(d.name)} 검색 버전" ${selected.has(d.id) ? "" : "disabled"}>
      <option value="">수집 원문</option>${(d.versions || []).map((v) => `<option value="${esc(v.v)}" ${versions.get(d.id) === String(v.v) ? "selected" : ""}>정제 v${esc(v.v)} · ${fmt(v.docs)}문서</option>`).join("")}</select></div>`).join("") || `<p>저장된 데이터셋이 없습니다. <a href="#/collect">데이터 수집</a> 또는 자막 가져오기를 이용하세요.</p>`;
    $("[data-selected-count]", main).textContent = `(${selected.size}/5개)`;
  };
  const drawHistory = (current = "") => {
    historySelect.innerHTML = `<option value="">저장된 탐색을 선택하세요.</option>${history.map((h) => `<option value="${esc(h.id)}">${esc(h.created)} · ${esc(h.query)} · ${esc(methodLabel(h.method))} · ${fmt(h.result_count)}건</option>`).join("")}`;
    historySelect.value = current;
    historySelect.disabled = searching || !history.length;
  };
  const drawResult = (data) => {
    const c = data.coverage;
    $("[data-results]", main).innerHTML = `<section class="research_card"><h3>저장된 탐색 결과</h3>
      ${data.stale ? `<p class="research_estimate">현재 원본·정제 버전이 변경되었거나 없어졌습니다. 아래 근거는 탐색 당시의 스냅샷입니다. 현재 데이터셋 링크의 내용은 달라질 수 있습니다.</p>` : ""}
      <p><b>${esc(data.query)}</b> · 적용 방식 ${esc(methodLabel(data.method))} (요청 ${esc(methodLabel(data.mode))}) · 결과 ${fmt(data.results.length)}건</p>
      <p>검색 포함 ${fmt(c.included)}문서 · 제외 ${fmt(c.excluded)}문서 · 검색 문자열 ${fmt(c.characters)}자</p>
      ${data.method === "embedding" ? `<p>검색 구간 ${fmt(c.passages)}개 · 겹침을 제외한 원본 토큰 ${fmt(c.covered_tokens)}개</p>` : ""}
      <p>선택 자료: ${data.selections.map((s) => `${esc(s.metadata.name)} (${esc(s.dataset)}) · ${s.version == null ? "수집 원문" : `정제 v${esc(s.version)}`}`).join("<br>")}</p>
      <p class="research_meta">탐색 ${esc(data.id)} · ${esc(data.created)}</p>
      ${(data.notice || []).map((n) => `<p class="guide">${esc(n)}</p>`).join("")}
      <p class="guide">점수는 선택 자료 안의 상대적 유사도입니다. 신뢰도·사실 판정이 아니며 다른 탐색의 점수와 직접 비교하지 마세요.</p>
      <a class="btn light_grey" href="/api/discovery/searches/${encodeURIComponent(data.id)}/export" download>당시 원문·결과 JSON 다운로드</a>
      <a class="btn light_grey" href="#/answers?search=${encodeURIComponent(data.id)}">이 검색으로 근거 기반 답변 준비</a>
      <details><summary>저장한 자료 범위·계산 설정·해시</summary><pre>${esc(JSON.stringify({ selections: data.selections, parameters: data.parameters, input_hash: data.input_hash, corpus_hash: data.corpus_hash }, null, 2))}</pre></details>
      ${data.results.map((r) => {
        const d = r.document;
        return `<article class="research_sentence"><h4>${fmt(r.rank)}. ${esc(d.title || d.parent_title || `문서 #${d.no}`)} <span class="research_badge">유사도 ${Number(r.score).toFixed(6)}</span></h4>
          <p class="research_meta">현재 소유 참조: ${datasetLink(d.dataset, d.dataset_name || d.dataset)} (${esc(d.dataset)}) #${esc(d.no)} · ${d.version == null ? "수집 원문" : `정제 v${esc(d.version)}`}
            · ${esc(sourceLabel(d.source || "출처 미상"))} · ${esc(d.date || "날짜 미제공")}</p>
          ${d.start_ms != null && d.end_ms != null ? `<p>자막 구간 ${esc(range(d))} · 구간 ID ${esc(d.cue_id ?? "-")}</p>` : ""}
          <p>${safeLink(d.url, "원문 참조 링크")}${d.parent_url && d.parent_url !== d.url ? ` ${safeLink(d.parent_url, "상위 자료 참조 링크")}` : ""}</p>
          ${r.passage ? `<blockquote class="research_text">${esc(r.passage.text)}</blockquote><p class="guide">최선 검색 구간 · searchable_text [${esc(r.passage.start)}, ${esc(r.passage.end)}) 문자 위치.
            원문 검색은 제목·본문·영문 초록을 합친 문자열, 정제 검색은 저장된 토큰 문자열의 위치입니다. 아래 전체 원문의 위치와 다를 수 있습니다.</p>` : ""}
          <p class="research_text">${esc(d.content || "본문 미제공")}</p>${d.abstract_en ? `<p class="research_text">${esc(d.abstract_en)}</p>` : ""}
          <p class="research_meta">상속 원문 참조: ${(d.provenance || []).map((p) => `${datasetLink(p.dataset, p.dataset)} #${esc(p.no)}`).join(" · ") || "미제공"}</p>
          <details><summary>저장 당시 문서 전체</summary><pre>${esc(JSON.stringify(d, null, 2))}</pre></details></article>`;
      }).join("") || `<p class="empty_area">양의 유사도 결과가 없습니다. 선택 자료·정제 토큰에 있는 표현으로 검색어를 바꿔 보세요. 결과가 비어 있는 것은 오류가 아닙니다.</p>`}</section>`;
  };
  const resultAction = async (request, fresh = false) => {
    if (searching) return;
    const serial = ++resultSerial;
    searching = true; searchControls.disabled = true; historySelect.disabled = true;
    searchStatus.className = ""; searchStatus.textContent = fresh ? "선택 자료를 계산하고 탐색 기록을 저장합니다…" : "저장 당시 결과를 읽습니다…";
    try {
      const data = await request(() => alive() && serial === resultSerial);
      if (!alive() || serial !== resultSerial) return;
      if (fresh) history = [{ id: data.id, created: data.created, query: data.query, method: data.method, result_count: data.results.length }, ...history.filter((h) => h.id !== data.id)].slice(0, 50);
      drawResult(data); drawHistory(data.id);
      searchStatus.textContent = fresh ? "탐색 완료 · 로컬 기록 저장됨" : "저장 당시 결과 조회 완료 · 재계산 없음";
    } catch (e) { if (alive() && serial === resultSerial) { searchStatus.textContent = e.message; searchStatus.className = "research_error"; } }
    finally { if (alive() && serial === resultSerial) { searching = false; searchControls.disabled = !datasetsReady; historySelect.disabled = !history.length; } }
  };
  $("[data-datasets]", main).onchange = (e) => {
    const id = e.target.dataset.ds;
    if (id) {
      if (e.target.checked && selected.size >= 5) { e.target.checked = false; searchStatus.textContent = "데이터셋은 최대 5개 선택할 수 있습니다."; return; }
      if (e.target.checked) selected.add(id); else selected.delete(id);
      drawDatasets();
    } else if (e.target.dataset.version) versions.set(e.target.dataset.version, e.target.value);
  };
  $("[data-search-form]", main).onsubmit = (e) => {
    e.preventDefault();
    const selections = [...selected].map((dataset) => ({ dataset, version: versions.get(dataset) ? Number(versions.get(dataset)) : null }));
    const query = $("[data-query]", main).value.trim(), limit = Number($("[data-limit]", main).value), mode = $("[data-mode]", main).value;
    if (!selections.length || selections.length > 5 || !query || query.length > 500 || !Number.isInteger(limit) || limit < 1 || limit > 100) {
      searchStatus.textContent = "데이터셋 1~5개, 검색어 1~500자, 결과 수 1~100을 확인하세요."; return;
    }
    resultAction(async (current) => {
      if (mode !== "embedding") return api("/api/discovery/search", { json: { selections, query, mode, limit } });
      const started = await api("/api/discovery/embedding-search", { json: { selections, query, limit } });
      if (!current()) return;
      return waitJob(started.job_id, current, (message) => { searchStatus.textContent = message; });
    }, true);
  };
  historySelect.onchange = () => { if (historySelect.value) resultAction(() => api(`/api/discovery/searches/${encodeURIComponent(historySelect.value)}`)); };

  const subtitleAction = async (action) => {
    if (subtitleBusy) return;
    const serial = ++subtitleSerial;
    subtitleBusy = true; subtitleControls.disabled = true; subtitleStatus.className = "";
    try { await action(() => alive() && serial === subtitleSerial); }
    catch (e) { if (alive() && serial === subtitleSerial) { subtitleStatus.textContent = e.message; subtitleStatus.className = "research_error"; } }
    finally { if (alive() && serial === subtitleSerial) { subtitleBusy = false; subtitleControls.disabled = false; importButton.disabled = !upload; } }
  };
  $("[data-subtitle-file]", main).onchange = (e) => {
    upload = null; importButton.disabled = true; $("[data-subtitle-evidence]", main).innerHTML = "";
    $("[data-subtitle-name]", main).value = (e.target.files[0]?.name || "").replace(/\.(srt|vtt)$/i, "").slice(0, 200);
    subtitleStatus.textContent = "선택한 파일을 업로드·미리보기로 확인하세요.";
  };
  $("[data-subtitle-preview]", main).onclick = () => subtitleAction(async (current) => {
    const file = $("[data-subtitle-file]", main).files[0];
    upload = null;
    $("[data-subtitle-evidence]", main).innerHTML = "";
    if (!file || !/\.(srt|vtt)$/i.test(file.name)) throw new Error("SRT 또는 WebVTT(.vtt) 파일을 선택하세요.");
    if (file.size > 2 * 1024 * 1024) throw new Error("자막 파일은 최대 2MiB입니다.");
    subtitleStatus.textContent = "자막 파일 전체를 검증합니다…";
    const body = new FormData(); body.append("file", file);
    const data = await api("/api/discovery/subtitles/preview", { method: "POST", body });
    if (!current()) return;
    upload = data;
    $("[data-subtitle-evidence]", main).innerHTML = `<h4>첫 ${fmt(data.documents.length)}개 / 전체 ${fmt(data.info.cue_count)}개 자막 구간</h4>
      <div class="research_table"><table class="tbl01"><thead><tr><th>구간 ID</th><th>시작 ~ 종료</th><th>자막 원문</th></tr></thead><tbody>${data.documents.map((d) => `<tr><td>${esc(d.cue_id)}</td><td>${esc(range(d))}</td><td class="l">${esc(d.content)}</td></tr>`).join("")}</tbody></table></div>
      ${(data.notice || []).map((n) => `<p class="guide">${esc(n)}</p>`).join("")}<details><summary>파일 메타데이터</summary><pre>${esc(JSON.stringify(data.info, null, 2))}</pre></details>`;
    subtitleStatus.textContent = "전체 검증 완료. 이름과 참조 URL을 확인한 뒤 별도 데이터셋으로 가져오세요.";
  });
  $("[data-subtitle-form]", main).onsubmit = (e) => {
    e.preventDefault();
    subtitleAction(async (current) => {
      if (!upload) throw new Error("자막 미리보기를 먼저 확인하세요.");
      const name = $("[data-subtitle-name]", main).value.trim(), media_url = $("[data-media-url]", main).value.trim();
      if (!name) throw new Error("자료 이름을 입력하세요.");
      if (media_url && !safeLink(media_url, "참조")) throw new Error("미디어 URL은 HTTP 또는 HTTPS 주소여야 합니다.");
      subtitleStatus.textContent = "검증한 자막을 별도 데이터셋으로 저장합니다…";
      const meta = await api("/api/discovery/subtitles/import", { json: { upload_id: upload.upload_id, name, media_url } });
      if (!current()) return;
      upload = null; datasets.unshift({ ...meta, versions: meta.versions || [] }); drawDatasets();
      subtitleStatus.innerHTML = `${esc(meta.name)} · ${fmt(meta.count)}개 자막 구간 저장됨. ${datasetLink(meta.id, "수집리스트에서 보기")} · <a href="#/refine?ds=${encodeURIComponent(meta.id)}">자막 정제하기</a>`;
    });
  };

  const historyRequest = ++historySerial;
  const modelRequest = ++modelSerial;
  await Promise.allSettled([
    api("/api/datasets").then((loaded) => {
      if (!alive()) return;
      datasets = [...datasets, ...loaded.filter((d) => !datasets.some((m) => m.id === d.id))];
      for (const id of selected) if (!datasets.some((d) => d.id === id)) selected.delete(id);
      datasetsReady = true; drawDatasets(); searchControls.disabled = searching;
    }).catch((e) => {
      if (!alive()) return;
      $("[data-datasets]", main).textContent = e.message;
      searchStatus.textContent = "데이터셋을 불러오지 못했습니다. 화면을 다시 여세요.";
    }),
    api("/api/discovery/searches").then((loaded) => {
      if (!alive() || historyRequest !== historySerial) return;
      // 초기 응답보다 먼저 저장된 새 탐색과 현재 선택을 유지한다.
      history = [...history, ...loaded.filter((h) => !history.some((current) => current.id === h.id))]
        .sort((a, b) => b.created.localeCompare(a.created) || b.id.localeCompare(a.id)).slice(0, 50);
      drawHistory(historySelect.value);
    }).catch(() => {
      if (!alive() || historyRequest !== historySerial || history.length) return;
      historySelect.innerHTML = `<option value="">탐색 기록을 불러오지 못했습니다.</option>`;
    }),
    api("/api/models").then((loaded) => {
      if (!alive() || modelRequest !== modelSerial) return;
      modelStates = loaded; drawModels();
    }).catch((e) => {
      if (!alive() || modelRequest !== modelSerial) return;
      modelList.textContent = e.message;
      modelStatus.textContent = "모델 상태를 불러오지 못했습니다. LSA·TF-IDF는 계속 사용할 수 있습니다.";
    }),
  ]);
}
