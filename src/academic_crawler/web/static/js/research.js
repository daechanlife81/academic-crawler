// 연구 기록은 원문 스냅샷을 사용한다. 준비·검토·승인을 별도 단계로 둔다.
import { $, $$, api, esc, sourceLabel, waitJob, loadingHtml, emptyHtml } from "./util.js";
import { pager } from "./datasets.js";

const LABELS = { positive: "긍정", neutral: "중립", negative: "부정", mixed: "혼합", notmentioned: "언급 없음" };
const STATUS = { prepared: "전송 준비", running: "실행 중", done: "완료", partial: "일부 완료", error: "실패" };
const KIND = { aspect: "속성별 감성", suggest: "속성 제안", snapshot: "로컬 스냅샷", topic_lda: "LDA 토픽" };
const PRESETS = {
  review: [{ name: "품질", description: "제품·서비스 자체의 성능, 완성도, 내구성에 대한 평가. 가격·배송 평가는 제외." }, { name: "가격", description: "구매 가격, 비용, 가격 대비 가치에 대한 평가." }, { name: "배송", description: "배송 속도, 포장, 도착 상태에 대한 평가." }],
  community: [{ name: "경험", description: "대상에 대한 직접 사용·참여 경험과 만족도 평가." }, { name: "접근성", description: "대상을 이용하거나 참여하기 쉬운 정도에 대한 평가." }],
};
export function safeResearchUrl(value) {
  try { const u = new URL(value); return ["http:", "https:"].includes(u.protocol) ? u.href : ""; } catch { return ""; }
}
const link = (url, label) => { const safe = safeResearchUrl(url); return safe ? `<a href="${esc(safe)}" target="_blank" rel="noopener noreferrer">${esc(label)}</a>` : esc(label); };
export function maskAdditionalTerms(masked, original, terms) {
  const value = Array.from(masked);
  for (const term of terms) {
    let from = 0, index;
    while ((index = original.indexOf(term, from)) !== -1) {
      const start = Array.from(original.slice(0, index)).length;
      value.fill("█", start, start + Array.from(term).length);
      from = index + term.length;
    }
  }
  return value.join("");
}
const chars = (text, start, end) => Array.from(String(text || "")).slice(start, end).join("");
export function documentHtml(doc, sentence) {
  const field = sentence?.field || "content", text = String(doc[field] || "");
  const content = sentence ? `${esc(chars(text, 0, sentence.start))}<mark>${esc(chars(text, sentence.start, sentence.end))}</mark>${esc(chars(text, sentence.end))}` : esc(text || doc.title);
  return `<div class="research_doc"><h4>#${esc(doc.no)} ${link(doc.url, doc.title || "원문 보기")}</h4>
    <p class="research_meta">${esc(sourceLabel(doc.source || ""))} · ${esc(doc.published_at || doc.date || "날짜 없음")}${doc.platform_id ? ` · ID ${esc(doc.platform_id)}` : ""}</p>
    ${doc.parent_url || doc.parent_id || doc.parent_title ? `<p>상위 글: ${link(doc.parent_url, doc.parent_title || doc.parent_id || "상위 글 보기")}</p>` : ""}
    <p class="research_text">${content}</p>${sentence ? `<p class="research_meta">${esc(field)} · 문자 ${sentence.start}~${sentence.end} · <code>${esc(sentence.id)}</code></p>` : ""}</div>`;
}

export async function render(main, params = {}) {
  main.innerHTML = `<div class="research contents"><section class="research_card"><h2>연구·근거</h2><p>원문과 설정을 보존하고, 전송 내용을 확인한 뒤 속성별 감성을 분석합니다.</p>
    <div class="research_controls"><label>데이터 <select data-dataset><option value="">데이터 선택</option></select></label><label>버전 <select data-version><option value="">수집 원문</option></select></label><a class="btn light_grey" href="#/research-import">리뷰·커뮤니티 가져오기</a></div></section>
    <p data-message role="status" aria-live="polite"></p><div data-body></div></div>`;
  const root = $(".research", main), body = $("[data-body]", root), message = $("[data-message]", root);
  const datasets = await api("/api/datasets");
  if (!main.isConnected) return;
  $("[data-dataset]", root).innerHTML += datasets.map((d) => `<option value="${esc(d.id)}">${esc(d.name)}</option>`).join("");
  let ds = datasets.find((d) => d.id === params.ds) || datasets[0], version = params.v || "", run = null, taxonomy = [], overrides = {}, dirty = false, busy = false, preparedPage = 1, predictionPage = 1, evidencePage = 1;
  let history = [], loadSerial = 0;
  const base = () => `/api/datasets/${ds.id}/research`;
  const error = (e) => { if (main.isConnected) { message.textContent = e.message; message.className = "research_error"; } };
  const say = (msg) => { message.textContent = msg; message.className = ""; };
  const action = async (fn) => {
    if (busy) return;
    busy = true; $$('button, input, select, textarea', root).forEach((el) => { el.dataset.wasDisabled = String(el.disabled); el.disabled = true; });
    try { await fn(); } catch (e) { error(e); } finally {
      busy = false;
      if (main.isConnected) { $$('[data-was-disabled]', root).forEach((el) => { el.disabled = el.dataset.wasDisabled === "true"; delete el.dataset.wasDisabled; }); updateApproval(); }
    }
  };
  const currentTaxonomy = () => $$("[data-tax-row]", body).map((row) => ({ name: $("[data-name]", row).value.trim(), description: $("[data-description]", row).value.trim() }));
  const markDirty = () => { dirty = true; $("[data-approve]", body)?.removeAttribute("checked"); if ($("[data-approve]", body)) $("[data-approve]", body).checked = false; updateApproval(); };
  const updateApproval = () => {
    const btn = $("[data-run]", body), checkbox = $("[data-approve]", body);
    if (btn) btn.disabled = busy || dirty || !checkbox?.checked || run?.status !== "prepared";
    const missingVersion = version && !ds?.versions.some((v) => String(v.v) === String(version));
    $$('[data-prepare]', body).forEach((b) => { b.disabled = busy || Boolean(missingVersion); });
    if ($("[data-dirty]", body)) $("[data-dirty]", body).hidden = !dirty;
    if ($("[data-reuse]", body)) $("[data-reuse]", body).disabled = busy || !run?.prepared?.taxonomy?.length;
    if ($("[data-add]", body)) $("[data-add]", body).disabled = busy || $$("[data-tax-row]", body).length >= 10;
  };
  const taxonomyHtml = () => taxonomy.map((a, i) => `<div class="research_tax_row" data-tax-row><label>속성 ${i + 1}<input data-name maxlength="100" value="${esc(a.name)}" placeholder="속성 이름"></label><label>정의<textarea data-description maxlength="1000" rows="2" placeholder="포함·제외 기준">${esc(a.description)}</textarea></label><button type="button" class="btn light_grey" data-remove="${i}">삭제</button></div>`).join("");
  const drawForm = () => {
    body.innerHTML = `<section class="research_card"><h3>1. 속성과 마스킹 설정</h3><p>속성 이름과 구체적인 정의를 최대 10개 입력하세요. 속성 제안도 별도의 전송 승인을 거칩니다.</p>
      <div class="research_controls"><label>속성 템플릿 <select data-preset><option value="">선택</option><option value="review">제품·서비스 리뷰</option><option value="community">커뮤니티</option></select></label><button class="btn light_grey" data-add>속성 추가</button><button class="btn light_grey" data-reuse ${run?.prepared?.taxonomy?.length ? "" : "disabled"}>선택 기록의 속성 재사용</button></div>
      <div data-taxonomy>${taxonomyHtml()}</div><label class="research_label">추가 마스킹 단어 (한 줄에 하나)<textarea data-mask-terms rows="3" placeholder="이름, 회사명 등 추가로 가릴 단어"></textarea></label>
      <div class="research_controls"><button class="btn mint" data-prepare="aspect">속성 분석 전송 준비</button><button class="btn light_grey" data-prepare="suggest">자동 속성 제안 전송 준비</button><button class="btn light_grey" data-prepare="snapshot">로컬 스냅샷 저장</button></div><p>준비·스냅샷 저장은 외부 호출 없이 처리합니다.</p></section>
      <div data-run-view></div><section class="research_card"><h3>실행 기록</h3><div data-history></div></section><section class="research_card"><h3>원문 근거</h3>
      <form class="research_controls" data-evidence-form><label>단어 <input data-word value="${esc(params.word || "")}"></label><label>토픽 번호 <input data-topic type="number" min="0" value="${esc(params.topic ?? "")}"></label><label>속성 <select data-aspect><option value="">전체</option></select></label><label>채널 <select data-source><option value="">전체</option></select></label><button class="btn light_grey">근거 조회</button></form><p>저장된 단어·토픽·감성 결과를 조회합니다. 새 모델 호출은 없습니다.</p><div data-evidence></div><div class="pager" data-evidence-pager></div></section>`;
    const redrawTaxonomy = () => { $("[data-taxonomy]", body).innerHTML = taxonomyHtml(); $("[data-add]", body).disabled = taxonomy.length >= 10; markDirty(); };
    $("[data-add]", body).onclick = () => { taxonomy = currentTaxonomy(); if (taxonomy.length < 10) taxonomy.push({ name: "", description: "" }); redrawTaxonomy(); };
    $("[data-taxonomy]", body).onclick = (e) => { const b = e.target.closest("[data-remove]"); if (b) { taxonomy = currentTaxonomy(); taxonomy.splice(+b.dataset.remove, 1); redrawTaxonomy(); } };
    $("[data-taxonomy]", body).oninput = markDirty;
    $("[data-mask-terms]", body).oninput = markDirty;
    $("[data-preset]", body).onchange = (e) => { if (PRESETS[e.target.value]) taxonomy = PRESETS[e.target.value].map((a) => ({ ...a })); redrawTaxonomy(); };
    $("[data-reuse]", body).onclick = () => { taxonomy = run.prepared.taxonomy.map((a) => ({ ...a })); redrawTaxonomy(); };
    $$('[data-prepare]', body).forEach((b) => { b.onclick = () => action(async () => {
      const kind = b.dataset.prepare, mask_terms = $("[data-mask-terms]", body).value.split("\n").map((s) => s.trim()).filter(Boolean);
      const masked_overrides = kind === run?.kind && kind !== "snapshot" ? Object.fromEntries(Object.entries(overrides).map(([id, text]) => [id, maskAdditionalTerms(text, run.prepared.sentences.find((sentence) => sentence.id === id).text, mask_terms)])) : {};
      const request = { version: version ? +version : null, kind, taxonomy: kind === "aspect" ? currentTaxonomy() : [], mask_terms, masked_overrides };
      say("전송 문장을 준비합니다…");
      const prepared = await api(`${base()}/prepare`, { json: request });
      if (!main.isConnected) return;
      run = prepared; dirty = false; overrides = {}; preparedPage = predictionPage = evidencePage = 1;
      say(kind === "snapshot" ? "로컬 스냅샷을 저장했습니다." : "전송 문장과 사용량을 확인하고 승인해 주세요.");
      await refreshHistory(); drawRun(); await loadEvidence();
    }); });
    $("[data-evidence-form]", body).onsubmit = (e) => { e.preventDefault(); evidencePage = 1; action(loadEvidence); };
    drawHistory(); drawRun();
  };
  const refreshHistory = async () => { const response = await api(base()); if (main.isConnected) { history = response.runs; drawHistory(); } };
  const drawHistory = () => {
    const el = $("[data-history]", body); if (!el) return;
    el.innerHTML = history.length ? `<div class="research_table"><table class="tbl01"><thead><tr><th>기록</th><th>버전</th><th>종류</th><th>상태</th><th>원문 상태</th></tr></thead><tbody>${history.map((r) => `<tr><td><button class="research_link" data-load="${esc(r.id)}">${esc(r.created)} · ${esc(r.id)}</button></td><td>${esc(r.version ?? "수집 원문")}</td><td>${esc(KIND[r.kind] || r.kind)}</td><td>${esc(STATUS[r.status] || r.status)}</td><td>${r.stale ? "원문 변경·삭제 (스냅샷 보존)" : "일치"}</td></tr>`).join("")}</tbody></table></div>` : "저장된 실행이 없습니다.";
    $$('[data-load]', el).forEach((b) => { b.onclick = () => action(async () => {
      run = await api(`${base()}/${b.dataset.load}`); if (!main.isConnected) return;
      dirty = false; overrides = {}; preparedPage = predictionPage = evidencePage = 1; drawRun(); await loadEvidence();
    }); });
  };
  const drawPrepared = () => {
    const el = $("[data-sentences]", body); if (!el || !run) return;
    const sentences = run.prepared.sentences || [], size = 20;
    el.innerHTML = sentences.slice((preparedPage - 1) * size, preparedPage * size).map((s) => `<article class="research_sentence"><p><code>${esc(s.id)}</code> · 문서 ${s.doc_no} · ${esc(s.field)} · 문자 ${s.start}~${s.end}</p><div class="research_pair"><div><strong>원문</strong><p class="research_text">${esc(s.text)}</p></div><div><label>외부 전송 문장<textarea readonly rows="3" data-masked="${esc(s.id)}">${esc(overrides[s.id] ?? s.masked_text)}</textarea></label>${run.status === "prepared" ? `<button class="btn light_grey sm" data-mask="${esc(s.id)}">선택 영역 추가 마스킹</button>` : ""}</div></div></article>`).join("") || "전송할 문장이 없습니다.";
    pager($("[data-sentence-pager]", body), preparedPage, Math.ceil(sentences.length / size), (p) => { preparedPage = p; drawPrepared(); });
    $$('[data-mask]', el).forEach((b) => { b.onclick = () => {
      const area = $$('[data-masked]', el).find((a) => a.dataset.masked === b.dataset.mask), start = area.selectionStart, end = area.selectionEnd;
      if (start === end) { say("전송 문장에서 가릴 영역을 먼저 선택하세요."); return; }
      const replacement = "█".repeat(Array.from(area.value.slice(start, end)).length);
      area.value = area.value.slice(0, start) + replacement + area.value.slice(end);
      overrides[b.dataset.mask] = area.value; markDirty();
    }; });
  };
  const drawPredictions = () => {
    const el = $("[data-predictions]", body); if (!el || !run) return;
    const predictions = run.effective_predictions || [], sentences = new Map((run.prepared.sentences || []).map((s) => [s.id, s])), documents = new Map(run.snapshot.documents.map((d) => [d.no, d]));
    el.innerHTML = predictions.slice((predictionPage - 1) * 20, predictionPage * 20).map((p, i) => {
      const s = sentences.get(p.sentence_id), annotation = (run.annotations || []).filter((a) => a.sentence_id === p.sentence_id && a.aspect === p.aspect).at(-1);
      return `<article class="research_sentence"><div class="research_controls"><strong>${esc(p.aspect)}: ${esc(LABELS[p.label] || p.label)}</strong><span>자동 판정 ${esc(LABELS[p.automatic_label || p.label] || p.label)} · 신뢰도 ${Number.isFinite(p.probability) ? (p.probability * 100).toFixed(1) + "%" : "기록 없음"}</span><span class="research_badge">${p.corrected ? "사용자 수정" : p.needs_review ? "검토 필요" : "자동 판정"}</span></div>
        ${s ? documentHtml(documents.get(s.doc_no) || {}, s) : ""}<form class="research_controls" data-annotation="${i}"><label>수정 감성 <select data-label>${Object.entries(LABELS).map(([k, v]) => `<option value="${k}" ${k === p.label ? "selected" : ""}>${v}</option>`).join("")}</select></label><label class="research_grow">검토 메모 <input maxlength="2000" data-note value="${esc(annotation?.note || "")}"></label><button class="btn light_grey">판정 저장</button></form></article>`;
    }).join("") || "문장 판정이 없습니다.";
    pager($("[data-prediction-pager]", body), predictionPage, Math.ceil(predictions.length / 20), (p) => { predictionPage = p; drawPredictions(); });
    $$('[data-annotation]', el).forEach((form) => { form.onsubmit = (e) => { e.preventDefault(); action(async () => {
      const p = predictions[(predictionPage - 1) * 20 + +form.dataset.annotation];
      run = await api(`${base()}/${run.id}/annotations`, { json: { sentence_id: p.sentence_id, aspect: p.aspect, label: $("[data-label]", form).value, note: $("[data-note]", form).value } });
      if (main.isConnected) { drawRun(); await loadEvidence(); say("판정과 검토 메모를 저장했습니다."); }
    }); }; });
  };
  const drawRun = () => {
    const el = $("[data-run-view]", body); if (!el) return;
    $("[data-reuse]", body).disabled = !run?.prepared?.taxonomy?.length;
    const aspectSelect = $("[data-aspect]", body), selectedAspect = aspectSelect.value;
    aspectSelect.innerHTML = '<option value="">전체</option>' + (run?.prepared?.taxonomy || []).map((a) => `<option value="${esc(a.name)}">${esc(a.name)}</option>`).join("");
    aspectSelect.value = selectedAspect;
    const sourceSelect = $("[data-source]", body), selectedSource = sourceSelect.value;
    const sources = run ? [...new Set(run.snapshot.documents.map((d) => d.source).filter(Boolean))] : Object.keys(ds.channels || {});
    sourceSelect.innerHTML = '<option value="">전체</option>' + sources.map((s) => `<option value="${esc(s)}">${esc(sourceLabel(s))}</option>`).join(""); sourceSelect.value = selectedSource;
    if (!run) { el.innerHTML = ""; return; }
    version = run.version ?? "";
    const versionSelect = $("[data-version]", root);
    $$('[data-missing]', versionSelect).forEach((option) => option.remove());
    if (version && !ds.versions.some((v) => String(v.v) === String(version))) versionSelect.insertAdjacentHTML("beforeend", `<option value="${esc(version)}" data-missing>정제 버전 ${esc(version)} (삭제됨 · 기록 조회)</option>`);
    versionSelect.value = version;
    const p = run.prepared, estimate = p.estimate || {}, result = run.result || {};
    el.innerHTML = `<section class="research_card"><h3>2. 전송 내용 확인 · ${esc(KIND[run.kind] || run.kind)}</h3><p>기록 <code>${esc(run.id)}</code> · ${esc(STATUS[run.status] || run.status)} · ${run.version ? `버전 ${run.version}` : "수집 원문"} ${run.stale ? '· <strong>원문 변경·삭제: 저장된 스냅샷으로 표시</strong>' : ""}</p>
      <p>문서 ${p.document_count ?? run.snapshot.documents.length}건 · 전송 문장 ${(p.sentences || []).length}개${p.sample ? ` · 표본 ${p.sampled_documents}건 (최대 ${p.sample_limit}건, 문서당 ${p.sample_chars_per_document}자)` : ""}${p.truncated ? " · 표본 길이 제한 적용" : ""}</p>
      <div class="research_estimate"><strong>예상 상한</strong> 요청 ${esc(estimate.requests ?? 0)}회 · 질문 ${esc(estimate.questions ?? 0)}개 · 입력 ${esc(estimate.tokens ?? 0)}토큰 · $${Number(estimate.usd || 0).toFixed(6)} · 캐시 ${esc(estimate.cached ?? 0)}개
        ${estimate.fallback ? `<p>${esc(estimate.fallback.note || "")} 백엔드: ${esc((estimate.fallback.backends || []).join(" → "))}${estimate.fallback.subscription ? " (CLI 구독 사용량 소비)" : ""}${estimate.fallback.max_extra_requests !== undefined ? ` · 폴백 추가 시도 최대 ${esc(estimate.fallback.max_extra_requests)}회 (승인한 요청 상한 내)` : ""}</p>` : ""}</div>
      <details open><summary>외부 전송 속성 정의 (실제 페이로드)</summary><pre>${esc(JSON.stringify(p.external_taxonomy ?? p.taxonomy ?? [], null, 2))}</pre></details>
      <details><summary>질문 기준과 모델 설정</summary><pre>${esc(JSON.stringify({ criteria: p.criteria, model: p.model, version: p.version, question_version: p.question_version, backends: p.backends }, null, 2))}</pre></details>
      <div data-sentences></div><div class="pager" data-sentence-pager></div><p data-dirty class="research_error" hidden>내용이 바뀌었습니다. 전송 준비를 다시 실행하고 새 내용과 사용량을 확인하세요.</p>
      ${run.status === "prepared" && ["aspect", "suggest"].includes(run.kind) ? `<label class="research_approval"><input type="checkbox" data-approve> 전송 문장과 예상 사용량 확인</label><button class="btn mint" data-run disabled>승인한 상한으로 ${run.kind === "suggest" ? "속성 제안" : "속성 분석"} 실행</button>` : ""}
      <div class="research_controls">${["zip", "xlsx", "json"].map((fmt) => `<a class="btn light_grey" href="${base()}/${run.id}/export?fmt=${fmt}" download>${fmt.toUpperCase()} 내보내기</a>`).join("")}</div></section>
      ${result.taxonomy?.length ? `<section class="research_card"><h3>제안된 속성</h3><pre>${esc(JSON.stringify(result.taxonomy, null, 2))}</pre><button class="btn light_grey" data-use-suggested>제안을 편집기에 복사</button><p>속성을 검토·편집한 뒤 속성 분석 전송을 별도로 준비하세요.</p></section>` : ""}
      ${run.status === "partial" || result.error || result.errors?.length ? `<section class="research_card research_error"><h3>${run.status === "partial" ? "일부 결과만 저장되었습니다" : "실행 안내"}</h3><p>${esc(result.error || "실행 중 오류 또는 폴백 기록이 있습니다.")}</p><pre>${esc(JSON.stringify({ missing: result.missing, errors: result.errors, usage: result.usage }, null, 2))}</pre></section>` : ""}
      ${(run.summary || []).length && ["done", "partial"].includes(run.status) ? `<section class="research_card"><h3>3. 속성별 결과</h3><p>비율의 분모는 해당 속성을 언급한 고유 문서 수입니다. ‘언급 없음’은 분모에서 제외하며, 같은 문서에 긍정·부정이 함께 있으면 혼합으로 집계합니다.</p><div class="research_table"><table class="tbl01"><thead><tr><th>속성</th><th>고유 문서</th>${["positive", "neutral", "negative", "mixed"].map((k) => `<th>${LABELS[k]}</th>`).join("")}</tr></thead><tbody>${run.summary.map((r) => `<tr><td><button class="research_link" data-aspect-evidence="${esc(r.aspect)}">${esc(r.aspect)}</button></td><td>${r.documents}</td>${["positive", "neutral", "negative", "mixed"].map((k) => `<td>${r[k]}건 (${r.percent[k]}%)</td>`).join("")}</tr>`).join("")}</tbody></table></div><h4>문장 판정과 원문 근거</h4><div data-predictions></div><div class="pager" data-prediction-pager></div></section>` : ""}`;
    drawPrepared(); drawPredictions(); updateApproval();
    $("[data-approve]", el)?.addEventListener("change", updateApproval);
    $("[data-use-suggested]", el)?.addEventListener("click", () => { taxonomy = result.taxonomy.map((a) => ({ ...a })); $("[data-taxonomy]", body).innerHTML = taxonomyHtml(); markDirty(); $("[data-taxonomy]", body).scrollIntoView({ block: "center" }); });
    $$('[data-aspect-evidence]', el).forEach((b) => { b.onclick = () => { aspectSelect.value = b.dataset.aspectEvidence; evidencePage = 1; action(loadEvidence); }; });
    $("[data-run]", el)?.addEventListener("click", () => action(async () => {
      if (dirty || !$("[data-approve]", body).checked) return;
      const id = run.id, path = base();
      const job = await api(`${path}/${id}/run`, { json: { input_hash: run.input_hash, approved: true, request_budget: estimate.requests, max_usd: estimate.usd } });
      run.status = "running"; say("분석 작업을 실행하고 있습니다.");
      await waitJob(job.job_id, (msg) => { if (!main.isConnected) throw new Error("화면 이동"); say(msg); });
      if (!main.isConnected) return;
      run = await api(`${path}/${id}`); dirty = false; await refreshHistory(); drawRun(); await loadEvidence();
      say(run.status === "done" ? "분석 결과를 저장했습니다." : "일부 결과만 저장되었습니다. 실행 안내를 확인하세요.");
    }));
  };
  const loadEvidence = async () => {
    const el = $("[data-evidence]", body); if (!el || !ds) return;
    const q = new URLSearchParams({ page: evidencePage, size: 50 }), word = $("[data-word]", body).value.trim(), topic = $("[data-topic]", body).value, aspect = $("[data-aspect]", body).value, source = $("[data-source]", body).value;
    if (word) q.set("word", word); if (topic !== "") q.set("topic", topic); if (aspect) q.set("aspect", aspect); if (source) q.set("source", source);
    if (!run && !version) { el.innerHTML = emptyHtml("원문 스냅샷을 저장하거나 정제 버전을 선택하면 근거를 조회할 수 있습니다."); return; }
    el.innerHTML = loadingHtml();
    try {
      const path = run ? `${base()}/${run.id}/evidence` : `/api/datasets/${ds.id}/versions/${version}/evidence`;
      const data = await api(`${path}?${q}`); if (!main.isConnected || !el.isConnected) return;
      el.innerHTML = `<p>총 ${data.total}건${data.stale ? " · 원문 변경·삭제: 스냅샷 근거" : ""}</p>` + data.rows.map((r) => `<article class="research_sentence">${r.prediction ? `<p>${esc(r.prediction.aspect)} · ${esc(LABELS[r.prediction.label])}</p>` : ""}${r.topic !== null && r.topic !== undefined ? `<p>토픽 ${esc(r.topic)}</p>` : ""}${documentHtml(r.document, r.sentence)}</article>`).join("");
      if (!data.total) el.insertAdjacentHTML("beforeend", emptyHtml("조건에 맞는 원문 근거가 없습니다."));
      pager($("[data-evidence-pager]", body), evidencePage, Math.ceil(data.total / 50), (p) => { evidencePage = p; action(loadEvidence); });
    } catch (e) { if (el.isConnected) el.innerHTML = `<p class="research_error">${esc(e.message)}</p>`; }
  };
  const selectDataset = async () => {
    const serial = ++loadSerial; run = null; overrides = {}; dirty = false; taxonomy = []; preparedPage = predictionPage = evidencePage = 1;
    if (!ds) { body.innerHTML = emptyHtml("먼저 데이터를 수집하거나 가져오세요."); return; }
    $("[data-dataset]", root).value = ds.id;
    $("[data-version]", root).innerHTML = '<option value="">수집 원문</option>' + ds.versions.map((v) => `<option value="${v.v}">정제 버전 ${v.v}</option>`).join("");
    if (version && !ds.versions.some((v) => String(v.v) === String(version))) version = "";
    $("[data-version]", root).value = version;
    body.innerHTML = loadingHtml();
    const response = await api(base()); if (!main.isConnected || serial !== loadSerial) return;
    history = response.runs;
    if (params.run) { const saved = await api(`${base()}/${encodeURIComponent(params.run)}`); if (!main.isConnected || serial !== loadSerial) return; run = saved; }
    drawForm(); await loadEvidence();
  };
  $("[data-dataset]", root).onchange = (e) => { ds = datasets.find((d) => d.id === e.target.value); version = ""; params = {}; action(selectDataset); };
  $("[data-version]", root).onchange = (e) => { version = e.target.value; params = {}; action(async () => { run = null; overrides = {}; dirty = false; preparedPage = predictionPage = evidencePage = 1; drawForm(); await loadEvidence(); }); };
  await selectDataset();
}
