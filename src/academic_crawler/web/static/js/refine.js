// 데이터 전처리: 형태소 분석 + 데이터 정제 옵션 → 정제리스트에 새 버전
import { $, api, esc, toast, withBusy, waitJob, dsName } from "./util.js";
import { go } from "./app.js";
import { dataPanel, collectInfo } from "./datasets.js";

export function render(main, params) {
  main.innerHTML = `<div class="split">
    <div class="split-main">
      <div class="card title-card"><h2 id="sel-name">수집리스트에서 전처리 할 데이터를 선택하세요.</h2></div>
      <form class="card" id="refine-form">
        <section class="opt-sec">
          <h3>형태소 분석</h3>
          <div class="form-table">
            <div class="row"><div class="th">분석언어</div><div class="td"><label class="chk"><input type="radio" name="lang" value="ko" checked> 한국어</label></div></div>
            <div class="row"><div class="th">분석기</div><div class="td"><label class="chk"><input type="radio" checked> Kiwi (kiwipiepy)</label>
              <p class="note">TEXTOM의 MeCab-IMC 자리입니다. 이 컴퓨터에서 kiwipiepy로 형태소를 나눕니다.</p></div></div>
            <div class="row"><div class="th">분석품사</div><div class="td chips">
              <label class="chk"><input type="checkbox" name="pos" value="noun" checked disabled> 명사</label>
              <label class="chk"><input type="checkbox" name="pos" value="verb"> 동사</label>
              <label class="chk"><input type="checkbox" name="pos" value="adjective"> 형용사</label>
              <label class="chk"><input type="checkbox" name="pos" value="foreign"> 외국어</label>
              <label class="chk"><input type="checkbox" name="pos" value="number"> 숫자</label></div></div>
            <div class="row"><div class="th">최소 단어 길이</div><div class="td inline"><input type="number" name="min_len" value="2" min="1" max="10"> 글자 이상</div></div>
            <div class="row"><div class="th">사용자 단어</div><div class="td"><textarea name="user_words" rows="2" placeholder="디지털웰빙&#10;스크린타임"></textarea>
              <p class="note">한 줄에 한 단어. 한 단어로 묶어 셀 복합어를 적습니다.</p></div></div>
          </div>
        </section>
        <section class="opt-sec">
          <h3>데이터 정제</h3>
          <div class="form-table">
            <div class="row"><div class="th">중복제거</div><div class="td"><label class="chk"><input type="radio" name="dedup" value="1" checked> 완전일치</label>
              <label class="chk"><input type="radio" name="dedup" value="0"> 선택안함</label>
              <p class="note">제목+본문 값이 완전히 일치하는 데이터를 제거합니다.</p></div></div>
            <div class="row"><div class="th">불용어</div><div class="td"><textarea name="stopwords" rows="2" placeholder="것&#10;수"></textarea>
              <p class="note">한 줄에 하나. 분석에서 뺄 단어입니다.</p></div></div>
            <div class="row"><div class="th">유의어</div><div class="td"><textarea name="synonyms" rows="2" placeholder="스마트폰,휴대폰,핸드폰"></textarea>
              <p class="note">한 줄에 '대표어,유의어,…'. 유의어를 대표어로 바꿔 셉니다.</p></div></div>
          </div>
        </section>
        <div class="actions"><span class="status" id="refine-status"></span><button class="btn violet lg" type="submit" disabled>데이터 전처리하기</button></div>
      </form>
      <div class="card" id="sel-info" hidden></div>
    </div>
    <aside class="split-side card" id="side"></aside>
  </div>`;
  let ds = null;
  dataPanel($("#side", main), { selected: params.ds, onSelect: async (m) => {
    ds = m;
    $("#sel-name", main).innerHTML = `<span class="ico-edit">✎</span> ${esc(m.name)}`;
    $("#refine-form button[type=submit]", main).disabled = false;
    const info = $("#sel-info", main);
    info.hidden = false;
    info.innerHTML = `<div class="card-head"><h3>수집정보</h3></div>${collectInfo(m)}`;
    history.replaceState(null, "", `#/refine?ds=${m.id}`);
  } });
  $("#refine-form", main).addEventListener("submit", (e) => {
    e.preventDefault();
    if (!ds) return toast("데이터를 선택하세요", true);
    const f = new FormData(e.target);
    const body = { pos: ["noun", ...f.getAll("pos")], min_len: +f.get("min_len"), dedup: f.get("dedup") === "1",
      stopwords: f.get("stopwords"), synonyms: f.get("synonyms"), user_words: f.get("user_words") };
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
