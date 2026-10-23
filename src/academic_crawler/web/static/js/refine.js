// 데이터 전처리: 컬럼선택 · 형태소 분석 · 데이터 정제 (TEXTOM 데이터 전처리와 같은 항목) → 정제리스트에 새 버전
import { $, $$, api, esc, toast, withBusy, waitJob, dsName } from "./util.js";
import { go } from "./app.js";
import { dataPanel, collectInfo } from "./datasets.js";

const POS = { noun: "명사", verb: "동사", adjective: "형용사", foreign: "외국어", number: "숫자" };
const COL = { title: "제목", content: "본문" };
const colChecks = (name, checked = ["title", "content"]) =>
  Object.entries(COL).map(([k, v]) => `<label class="chk"><input type="checkbox" name="${name}" value="${k}" ${checked.includes(k) ? "checked" : ""}> ${v}</label>`).join("");

export async function render(main, params) {
  const groups = await api("/api/dict").catch(() => []);
  main.innerHTML = `<div class="split">
    <div class="split-main">
      <div class="card title-card"><h2 id="sel-name">수집리스트에서 전처리 할 데이터를 선택하세요.</h2></div>
      <form class="card" id="refine-form">
        <nav class="box-tabs"><a class="on">형태소 분석</a><a href="#pre-clean" data-jump>데이터 정제</a></nav>
        <section class="opt-sec">
          <div class="form-table">
            <div class="row"><div class="th">컬럼선택</div><div class="td">${colChecks("columns")}<p class="note">텍스트 분석을 진행할 컬럼을 선택해주세요.</p></div></div>
          </div>
          <h3 class="sec-title">형태소 분석 <span class="radios"><label class="chk"><input type="radio" name="morph" value="1" checked> 옵션선택</label><label class="chk"><input type="radio" name="morph" value="0"> 선택안함</label></span></h3>
          <p class="note" data-when="morph0">형태소 분석을 적용하지 않고 수집된 원문 그대로(띄어쓰기 단위) 분석을 진행합니다.</p>
          <div class="form-table" data-when="morph1">
            <div class="row"><div class="th">분석언어</div><div class="td"><label class="chk"><input type="radio" name="language" value="ko" checked> 한국어</label><label class="chk"><input type="radio" name="language" value="en"> ENG</label></div></div>
            <div class="row"><div class="th">분석기</div><div class="td"><span data-when="ko"><label class="chk"><input type="radio" checked disabled> Kiwi (kiwipiepy)</label>
                <p class="note">TEXTOM의 MeCab-IMC 자리입니다. 이 컴퓨터에서 kiwipiepy로 한국어 형태소를 나눕니다.</p></span>
              <span data-when="en"><label class="chk"><input type="radio" checked disabled> 영문 단어 토큰</label>
                <p class="note">TEXTOM의 CoreNLP 자리입니다. 영문 단어를 소문자로 나누고 영어 불용어(the, and …)를 뺍니다. 품사는 고르지 않습니다.</p></span></div></div>
            <div class="row" data-when="ko"><div class="th">분석품사</div><div class="td chips">
              ${Object.entries(POS).map(([k, v]) => `<label class="chk"><input type="checkbox" name="pos" value="${k}" ${k === "noun" ? "checked disabled" : ""}> ${v}</label>`).join("")}</div></div>
            <div class="row"><div class="th">사용자 사전</div><div class="td">
              <label class="chk"><input type="radio" name="use_dict" value="1"> 사용</label><label class="chk"><input type="radio" name="use_dict" value="0" checked> 사용안함</label>
              <div class="dict-pick" data-when="dict1">${groups.length ? groups.map((g) => `<label class="chk"><input type="checkbox" name="dictionaries" value="${esc(g.name)}"> ${esc(g.name)} <small>(${g.used}/${g.count})</small></label>`).join("")
                : `<span class="note">사전 그룹이 없습니다.</span>`} <a href="#/dict">사용자사전설정 »</a></div>
              <p class="note">정제할 키워드를 사용자사전에 먼저 등록해주세요. 여러 번 분석할 때 사용자 사전을 쓰면 반복 작업 없이 같은 정제를 적용합니다.</p></div></div>
            <div class="row"><div class="th">최소 단어 길이</div><div class="td inline"><input type="number" name="min_len" value="2" min="1" max="10"> 글자 이상</div></div>
            <div class="row" data-when="ko"><div class="th">사용자 단어 <small>선택</small></div><div class="td"><textarea name="user_words" rows="2" placeholder="디지털웰빙&#10;스크린타임"></textarea>
              <p class="note">한 줄에 한 단어. 쪼개지 않고 한 단어로 셀 복합어입니다 (사전 없이 바로 쓸 때).</p></div></div>
          </div>
        </section>
        <section class="opt-sec" id="pre-clean">
          <h3 class="sec-title">데이터 정제 <span class="radios"><label class="chk"><input type="radio" name="clean" value="1" checked> 옵션선택</label><label class="chk"><input type="radio" name="clean" value="0"> 선택안함</label></span></h3>
          <p class="note" data-when="clean0">데이터 정제를 적용하지 않고 분석을 진행합니다.</p>
          <div class="form-table" data-when="clean1">
            <div class="row"><div class="th">중복제거</div><div class="td">
              <label class="chk"><input type="radio" name="dedup" value="1" checked> 완전일치</label><label class="chk"><input type="radio" name="dedup" value="0"> 선택안함</label>
              <span class="inline-cols" data-when="dedup1">컬럼 선택: ${colChecks("dedup_columns")}</span>
              <p class="note">선택한 컬럼을 기준으로 값이 완전히 일치하는 데이터를 제거합니다.</p></div></div>
            <div class="row"><div class="th">스팸 필터링</div><div class="td">
              <label class="chk"><input type="radio" name="spam" value="1"> 키워드</label><label class="chk"><input type="radio" name="spam" value="0" checked> 선택안함</label>
              <div class="spam-box" data-when="spam1">
                <div>컬럼 선택: ${colChecks("spam_columns")}</div>
                <label>키워드 포함 <input name="spam_include" placeholder="쉼표로 여러 개: 디지털, 웰빙"></label>
                <label>키워드 제외 <input name="spam_exclude" placeholder="쉼표로 여러 개: 광고, 대출, 이벤트"></label>
                <div>조건 <label class="chk"><input type="radio" name="spam_mode" value="and" checked> AND</label><label class="chk"><input type="radio" name="spam_mode" value="or"> OR</label></div>
              </div>
              <p class="note">선택한 컬럼을 기준으로 특정 단어를 포함한 데이터를 남기거나 제거합니다.<br>
                1. 키워드 포함: 해당 단어를 포함한 데이터만 분석에 활용합니다. 2. 키워드 제외: 해당 단어를 포함한 데이터를 분석에서 제외합니다.<br>
                3. AND: 입력한 포함·제외 조건을 모두 만족하도록 필터링합니다. 4. OR: 포함·제외 조건 중 하나만 만족하여도 남깁니다.</p></div></div>
            <div class="row"><div class="th">불용어 <small>선택</small></div><div class="td"><textarea name="stopwords" rows="2" placeholder="것&#10;수"></textarea><p class="note">한 줄에 하나. 분석에서 뺄 단어입니다.</p></div></div>
            <div class="row"><div class="th">유의어 <small>선택</small></div><div class="td"><textarea name="synonyms" rows="2" placeholder="스마트폰,휴대폰,핸드폰"></textarea><p class="note">한 줄에 '대표어,유의어,…'. 유의어를 대표어로 바꿔 셉니다.</p></div></div>
          </div>
        </section>
        <section class="opt-sec">
          <h3 class="sec-title">전처리 이력</h3>
          <table class="list-table history"><thead><tr><th>기능명</th><th>상세내역</th></tr></thead><tbody id="history"></tbody></table>
        </section>
        <div class="actions"><span class="status" id="refine-status"></span><button class="btn violet lg" type="submit" disabled>데이터 전처리하기</button></div>
      </form>
      <div class="card" id="sel-info" hidden></div>
    </div>
    <aside class="split-side card" id="side"></aside>
  </div>`;
  const form = $("#refine-form", main);
  $("[data-jump]", form).onclick = (e) => { e.preventDefault(); $("#pre-clean", form).scrollIntoView({ behavior: "smooth" }); };
  const opts = () => {
    const f = new FormData(form);
    const morph = f.get("morph") === "1", clean = f.get("clean") === "1";
    return {
      columns: f.getAll("columns"), morph, language: f.get("language"), pos: ["noun", ...f.getAll("pos")], min_len: +f.get("min_len"),
      dictionaries: f.get("use_dict") === "1" ? f.getAll("dictionaries") : [], user_words: morph ? f.get("user_words") : "",
      dedup: clean && f.get("dedup") === "1", dedup_columns: f.getAll("dedup_columns"),
      spam: clean && f.get("spam") === "1", spam_columns: f.getAll("spam_columns"), spam_include: f.get("spam_include"),
      spam_exclude: f.get("spam_exclude"), spam_mode: f.get("spam_mode"),
      stopwords: clean ? f.get("stopwords") : "", synonyms: clean ? f.get("synonyms") : "",
    };
  };
  const sync = () => {
    const o = opts(), f = new FormData(form);
    const on = { morph1: o.morph, morph0: !o.morph, ko: o.language === "ko", en: o.language === "en", dict1: f.get("use_dict") === "1",
      clean1: f.get("clean") === "1", clean0: f.get("clean") !== "1", dedup1: f.get("dedup") === "1", spam1: f.get("spam") === "1" };
    $$("[data-when]", form).forEach((el) => (el.hidden = !on[el.dataset.when]));
    $("#history", form).innerHTML = historyRows(o).map(([k, v]) => `<tr><td>${esc(k)}</td><td class="name">${esc(v)}</td></tr>`).join("");
  };
  form.addEventListener("input", sync);
  form.addEventListener("change", sync);
  sync();

  let ds = null;
  dataPanel($("#side", main), { selected: params.ds, onSelect: async (m) => {
    ds = m;
    $("#sel-name", main).innerHTML = `<span class="ico-edit">✎</span> ${esc(m.name)}`;
    $("button[type=submit]", form).disabled = false;
    const info = $("#sel-info", main);
    info.hidden = false;
    info.innerHTML = `<div class="card-head"><h3>수집정보</h3></div>${collectInfo(m)}`;
    history.replaceState(null, "", `#/refine?ds=${m.id}`);
  } });
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    if (!ds) return toast("데이터를 선택하세요", true);
    const body = opts();
    if (!body.columns.length) return toast("분석할 컬럼을 하나 이상 고르세요", true);
    if (body.spam && !body.spam_include.trim() && !body.spam_exclude.trim()) return toast("스팸 필터링 키워드를 입력하세요", true);
    const status = $("#refine-status", main);
    withBusy(e.submitter, async () => {
      const { job_id } = await api(`/api/datasets/${ds.id}/refine`, { json: body });
      status.className = "status running";
      const job = await waitJob(job_id, (m) => (status.textContent = m)).catch((err) => { status.className = "status err"; status.textContent = err.message; throw err; });
      status.textContent = "";
      toast(`${dsName(ds.name)} 정제 버전 ${job.result.version}을 만들었습니다`);
      go("cleans", { ds: ds.id, v: job.result.version });
    });
  });
}

// 전처리 이력 표 (정제리스트의 전처리 정보에도 씀)
export function historyRows(o = {}) {
  if (o.source) return [["정제", o.source]];
  const cols = (c) => (c || ["title", "content"]).map((k) => COL[k] || k).join(", ");
  const lines = (s) => (s || "").split(/[\n,]/).map((x) => x.trim()).filter(Boolean);
  const rows = [["컬럼선택", cols(o.columns)]];
  if (o.morph === false) rows.push(["형태소 분석", "선택안함 (띄어쓰기 단위)"]);
  else {
    rows.push(["형태소 분석", o.language === "en" ? "ENG · 영문 단어 토큰" : `한국어 · Kiwi · ${(o.pos || ["noun"]).map((p) => POS[p] || p).join(", ")}`]);
    if (o.dictionaries?.length) rows.push(["사용자 사전", o.dictionaries.join(", ")]);
    if (lines(o.user_words).length) rows.push(["사용자 단어", lines(o.user_words).join(", ")]);
  }
  rows.push(["최소 단어 길이", `${o.min_len ?? 2}글자 이상`]);
  rows.push(["중복제거", o.dedup === false ? "선택안함" : `완전일치 (${cols(o.dedup_columns)})`]);
  if (o.spam) {
    const inc = lines(o.spam_include), exc = lines(o.spam_exclude);
    rows.push(["스팸 필터링", [cols(o.spam_columns), inc.length && `포함 [${inc.join(", ")}]`, exc.length && `제외 [${exc.join(", ")}]`,
      (o.spam_mode || "and").toUpperCase()].filter(Boolean).join(" · ")]);
  }
  if (lines(o.stopwords).length) rows.push(["불용어", lines(o.stopwords).join(", ")]);
  if ((o.synonyms || "").trim()) rows.push(["유의어", (o.synonyms || "").split("\n").filter((x) => x.trim()).join(" / ")]);
  return rows;
}
