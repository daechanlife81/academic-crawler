// Two separately approved immutable payloads; opening this page only reads local records.
import { $, esc } from "./util.js";
import { api } from "./util.js";

let pageToken = 0;
export const leave = () => { pageToken++; };
const json = (v) => esc(JSON.stringify(v, null, 2));
const safeURL = (value) => {
  try { const u = new URL(value); return ["http:", "https:"].includes(u.protocol) ? u.href : ""; }
  catch { return ""; }
};
const waitJob = async (id, current, message) => {
  while (current()) {
    const job = await api(`/api/jobs/${encodeURIComponent(id)}`);
    if (!current()) return;
    if (job.state === "done" || job.state === "error") return job;
    message(job.message);
    await new Promise((resolve) => setTimeout(resolve, 2000));
  }
};

export async function render(main, params) {
  const token = ++pageToken, alive = () => token === pageToken && main.isConnected;
  let detailSerial = 0, historySerial = 0, selected = "", record = null, busy = false, preparing = false;
  const searches = new Map();
  main.innerHTML = `<div class="research contents answers_page">
    <section class="research_card"><h2>근거 기반 답변</h2><p>저장한 검색 근거만 사용합니다. 초안 생성과 인용 근거 판정은 각각 별도 승인이 필요합니다.</p>
      <p class="guide">초안은 검증 전입니다. 판정 완료는 사실 보장이 아닙니다. supported도 모델의 판단이며, unsupported·contradicts·낮은 신뢰도·대체 모델 판정은 직접 검토하세요. 원문·전송 내용·결과는 계속 보존됩니다.</p></section>
    <section class="research_card"><h3>새 답변 준비 · 외부 호출 없음</h3><form data-prepare><fieldset data-prepare-controls>
      <label>저장된 검색 <select data-search><option value="">검색 선택</option></select></label><p data-search-status role="status"></p>
      <label>질문 (1~500자) <textarea data-question maxlength="500" required></textarea></label>
      <label>순위 (쉼표 구분, 최대 10개 · 비우면 앞 5개) <input data-ranks placeholder="1,2,3"></label>
      <label>추가 마스킹 단어 (줄마다 하나, 최대 100개) <textarea data-terms></textarea></label>
      <button class="btn mint" type="submit">마스킹·전송 내용 준비</button></fieldset></form><p data-prepare-status role="status" aria-live="polite"></p></section>
    <section class="research_card"><h3>보관 답변 · 최근 50개</h3><button class="btn light_grey" data-refresh>목록 새로고침</button><div data-history>목록 확인 중…</div></section>
    <section class="research_card"><h3>선택 답변</h3><p data-status role="status" aria-live="polite"></p><div data-detail>답변을 준비하거나 이력을 선택하세요.</div></section></div>`;
  const show = (selector, text) => { $(selector, main).textContent = text; };
  const drawSearches = () => {
    const value = $("[data-search]", main).value;
    $("[data-search]", main).innerHTML = '<option value="">검색 선택</option>' + [...searches.values()].map((s) =>
      `<option value="${esc(s.id)}">${esc(s.id)} · ${esc(s.query)} · ${esc(s.method)}</option>`).join("");
    $("[data-search]", main).value = value || (searches.has(params.search) ? params.search : "");
  };
  const loadSearches = async () => {
    try {
      const rows = await api("/api/discovery/searches");
      if (!alive()) return;
      rows.forEach((s) => searches.set(s.id, s)); drawSearches();
    } catch (e) { if (alive()) show("[data-search-status]", e.message); }
  };
  const loadPrefill = async () => {
    if (!params.search) return;
    if (!/^[0-9a-f]{12}$/.test(params.search)) { show("[data-search-status]", "검색 ID가 올바르지 않습니다."); return; }
    try {
      const s = await api(`/api/discovery/searches/${encodeURIComponent(params.search)}`);
      if (!alive()) return;
      searches.set(s.id, s); drawSearches();
    } catch (e) { if (alive()) show("[data-search-status]", `선택한 검색을 읽을 수 없습니다: ${e.message}`); }
  };
  const loadHistory = async () => {
    const serial = ++historySerial;
    try {
      const rows = await api("/api/answers");
      if (!alive() || serial !== historySerial) return;
      $("[data-history]", main).innerHTML = rows.map((r) => `<p><button class="btn light_grey" data-answer="${esc(r.id)}">${esc(r.id)} · ${esc(r.question)}</button> · ${esc(r.state)} · ${esc(r.created)}</p>`).join("") || "보관한 답변이 없습니다.";
    } catch (e) { if (alive() && serial === historySerial) show("[data-history]", e.message); }
  };
  const approval = (stage, p) => `<form data-stage="${stage}"><fieldset ${busy ? "disabled" : ""}><legend>${stage === "generate" ? "1. 초안 생성 승인" : "2. 인용 근거 판정 승인"}</legend>
    <p>요청 최대 ${esc(p.estimate.requests)}회 · Jev 예상 USD ${esc(p.estimate.usd)} · ${esc(p.estimate.note)}</p>
    <label>표시된 전송 해시 직접 입력 <input data-hash required pattern="[0-9a-f]{64}" autocomplete="off"></label><p><code>${esc(p.input_hash)}</code></p>
    <label>요청 상한 (1~${esc(p.estimate.requests)}) <input data-budget type="number" required min="1" max="${esc(p.estimate.requests)}" step="1"></label>
    ${stage === "verify" ? '<label>Jev USD 상한 <input data-usd type="number" min="0" step="any" required></label>' : ""}
    <label><input data-approved type="checkbox" required> 표시된 정확한 마스킹 payload와 사용량을 확인하고 이 단계를 한 번 승인합니다.</label>
    <button class="btn violet" type="submit">${stage === "generate" ? "검증 전 초안 생성" : "유료 인용 근거 판정 실행"}</button></fieldset></form>`;
  const draw = (r) => {
    const p = r.prepared, v = r.verification, result = r.result || r.draft;
    $("[data-detail]", main).innerHTML = `<p>${esc(r.id)} · ${esc(r.state)} · 검색 ${esc(r.search_id)}</p><p>${esc(r.message || "")}</p>
      <a class="btn light_grey" href="/api/answers/${encodeURIComponent(r.id)}/export" download>고정 원문·설정·payload·결과 JSON 다운로드</a><button class="btn light_grey" data-reload>저장 상태 새로고침</button>
      <h4>자동·추가 마스킹 미리보기</h4><p>원문은 로컬 보관입니다. 아래 generation의 prompt/schema/instruction만 생성 모델에 전송됩니다. 문서 전체를 읽었다는 뜻이 아니며 실제 범위를 확인하세요.</p>
      <details><summary>원래 질문 · 로컬</summary><pre>${esc(p.question)}</pre></details><p>마스킹 질문: ${esc(p.masked_question)}</p>
      ${p.sources.map((s) => {
        const e = p.evidence.find((e) => e.source_id === s.id), url = safeURL(e?.document?.url || e?.document?.parent_url);
        return `<article><h4 id="answer-source-${esc(s.id)}">${esc(s.id)} · 검색 순위 ${esc(s.rank)}</h4><pre>${json(s.coverage)}</pre>
          <details><summary>고정 원문·출처 · 로컬</summary><pre>${json(e)}</pre>${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">HTTP(S) 참조 링크</a>` : ""}<pre>${esc(s.text)}</pre></details><pre>${esc(s.masked_text)}</pre></article>`;
      }).join("")}
      <details open><summary>정확한 생성 payload · 모델·schema·instruction</summary><pre>${json(p.generation)}</pre></details>
      ${r.state === "prepared" ? `<details><summary>추가 같은 길이 마스킹 편집</summary><p>숨길 문자만 █로 바꾸세요. 새 준비를 저장한 뒤 새 해시를 승인해야 합니다.</p><form data-remask><label>질문<textarea data-mask="question">${esc(p.masked_question)}</textarea></label>${p.sources.map((s) => `<label>${esc(s.id)}<textarea data-mask="${esc(s.id)}">${esc(s.masked_text)}</textarea></label>`).join("")}<button class="btn light_grey" type="submit">추가 마스킹으로 새 답변 준비</button></form></details>${approval("generate", p)}` : ""}
      ${r.state === "insufficient" ? "<p>근거 부족 · 답변을 생성할 수 없습니다.</p>" : ""}
      ${result ? `<h4>${r.result ? "모델 인용 판정 결과 · 사실 보장 아님" : "초안 · 검증 전"}</h4><p>상태 ${esc(result.status)} · 완료 ${esc(result.complete)} · 부분 ${esc(result.partial)} · 누락 ${esc((result.missing || []).join(", "))}</p>
        ${(result.claims || []).map((c) => `<article><p>${esc(c.id)} · ${esc(c.text)} · ${esc(c.status)} · 검토 필요 ${esc(c.needs_review)}</p>${c.citations.map((cite) => `<p><a href="#answer-source-${esc(cite.source_id)}" data-evidence="${esc(cite.source_id)}">${esc(cite.source_id)} 고정 근거 보기</a> · ${esc(cite.quote)} · ${esc(cite.status || "unverified")} · 신뢰도 ${esc(cite.confidence)} · ${esc(cite.confidence_source || "검증 전")}</p>`).join("")}</article>`).join("")}
        <details open><summary>전체 결과·실사용량·오류·모델·인용 위치</summary><pre>${json(result)}</pre></details>` : ""}
      ${v ? `<h4>정확한 두 번째 검증 payload · 별도 승인</h4><p>모델 ${esc(v.payload.model)} · 질문 ${esc(Object.keys(v.payload.questions).length)}개 · 기준 ${esc(v.review_threshold)}. Jev 실패 때만 표시된 fallback을 남은 요청 안에서 사용합니다. 대체 모델의 자기 신뢰도는 검토가 필요합니다.</p>
        <details open><summary>실제 state/questions/model · fallback prompt/schema/instruction · 예상 사용량</summary><pre>${json(v)}</pre></details>${r.state === "draft" ? approval("verify", v) : ""}` : ""}`;
    $("[data-reload]", main).onclick = () => loadDetail(r.id);
    $("[data-detail]", main).querySelectorAll("[data-evidence]").forEach((a) => { a.onclick = (event) => {
      event.preventDefault(); const target = $("#answer-source-" + a.dataset.evidence, main);
      target?.nextElementSibling?.nextElementSibling?.setAttribute("open", ""); target?.scrollIntoView();
    }; });
    const remask = $("[data-remask]", main);
    if (remask) remask.onsubmit = async (event) => {
      event.preventDefault(); if (busy || preparing) return;
      const overrides = Object.fromEntries([...remask.querySelectorAll("[data-mask]")].map((el) => [el.dataset.mask, el.value]));
      await prepare({search_id: r.search_id, question: p.question, ranks: p.sources.map((s) => s.rank), mask_terms: p.mask_terms, masked_overrides: overrides});
    };
    $("[data-detail]", main).querySelectorAll("[data-stage]").forEach((form) => { form.onsubmit = (event) => execute(event, form, r); });
  };
  const loadDetail = async (id) => {
    const serial = ++detailSerial; selected = id; record = null;
    try {
      const r = await api(`/api/answers/${encodeURIComponent(id)}`);
      if (!alive() || serial !== detailSerial) return;
      record = r; draw(r);
    } catch (e) { if (alive() && serial === detailSerial) show("[data-status]", e.message); }
  };
  const prepare = async (body) => {
    const serial = detailSerial;
    preparing = true; $("[data-prepare-controls]", main).disabled = true;
    try {
      const r = await api("/api/answers/prepare", {json: body});
      if (!alive()) return;
      if (serial === detailSerial) { selected = r.id; detailSerial++; record = r; draw(r); }
      show("[data-prepare-status]", "로컬 준비 완료 · 외부 호출 없음"); loadHistory();
    } catch (e) { if (alive()) show("[data-prepare-status]", e.message); }
    finally { preparing = false; if (alive()) $("[data-prepare-controls]", main).disabled = false; }
  };
  const execute = async (event, form, r) => {
    event.preventDefault(); if (busy || preparing || record?.id !== r.id) return;
    const stage = form.dataset.stage, p = stage === "generate" ? r.prepared : r.verification;
    const input_hash = $("[data-hash]", form).value, request_budget = Number($("[data-budget]", form).value);
    if (input_hash !== p.input_hash || !$("[data-approved]", form).checked || !Number.isInteger(request_budget) || request_budget < 1 || request_budget > p.estimate.requests) { show("[data-status]", "정확한 해시·승인·요청 상한을 확인하세요."); return; }
    const body = {approved: true, input_hash, request_budget};
    if (stage === "verify") {
      body.max_usd = Number($("[data-usd]", form).value);
      if (!Number.isFinite(body.max_usd) || body.max_usd < p.estimate.usd) { show("[data-status]", "USD 상한이 예상 사용량보다 작습니다."); return; }
    }
    busy = true; form.querySelector("fieldset").disabled = true;
    const serial = ++detailSerial, current = () => alive() && selected === r.id && serial === detailSerial;
    try {
      const started = await api(`/api/answers/${encodeURIComponent(r.id)}/${stage}`, {json: body});
      if (!current()) return;
      show("[data-status]", `서버 작업 ${started.job_id}`);
      const job = await waitJob(started.job_id, current, (message) => show("[data-status]", message));
      if (!current()) return;
      show("[data-status]", job?.state === "error" ? job.message : "단계 종료 · 저장된 결과를 확인하세요.");
      await loadDetail(r.id); if (alive()) loadHistory();
    } catch (e) { if (current()) { show("[data-status]", e.message); await loadDetail(r.id); } }
    finally { busy = false; if (alive() && record) draw(record); }
  };
  $("[data-prepare]", main).onsubmit = async (event) => {
    event.preventDefault(); if (preparing || busy) return;
    const text = $("[data-ranks]", main).value.trim();
    await prepare({search_id: $("[data-search]", main).value, question: $("[data-question]", main).value,
      ranks: text ? text.split(",").map((v) => Number(v.trim())) : null,
      mask_terms: $("[data-terms]", main).value.split("\n").filter((v) => v.length)});
  };
  $("[data-refresh]", main).onclick = loadHistory;
  $("[data-history]", main).onclick = (event) => { const button = event.target.closest("[data-answer]"); if (button) loadDetail(button.dataset.answer); };
  await Promise.allSettled([loadSearches(), loadPrefill(), loadHistory()]);
}
