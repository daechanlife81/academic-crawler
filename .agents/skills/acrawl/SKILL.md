---
name: acrawl
description: acrawl(TEXTOM 을 재현한 한국어 텍스트마이닝 도구)로 문서를 수집·정제·분석할 때 쓴다. 네이버·다음·구글·YouTube·KCI 수집, 보유데이터·빅카인즈 엑셀 가져오기, 형태소 정제, 빈도·TF-IDF·N-gram·동시출현 매트릭스·네트워크·토픽 분석, xlsx 내보내기. acrawl MCP 도구(acrawl_*)를 부르는 순서, 비용·한도 규칙, TEXTOM 계정 작업의 승인 규칙이 있다. Use for acrawl, TEXTOM, Korean text mining, news or blog collection, word frequency, topic modeling.
---

# acrawl

acrawl 은 TEXTOM(빅데이터 텍스트 분석 플랫폼)을 개인 용도로 재현한 도구다. 공식 검색 API 로 문서를 모으고, kiwipiepy 로 형태소를 나누고, TEXTOM 과 같은 분석 표를 만든다. 웹 화면(`acrawl web`), CLI(`acrawl`), MCP 서버(`acrawl mcp`)는 같은 코드와 같은 데이터 저장소를 쓴다.

## 준비

- API 키는 저장소 루트의 `.env` 에 있다 (항목은 `.env.example`). `.env` 를 열거나 키 값을 출력하지 않는다. 어떤 키가 있는지는 `acrawl_status` 의 `has_key` 로 본다.
- Claude Code 는 저장소의 `.mcp.json` 으로 MCP 서버를 켠다 (처음 한 번 사용자가 승인한다).
- Codex 는 한 번 등록한다: `codex mcp add acrawl -- uv --directory <저장소 경로> run acrawl mcp`
- 웹 화면은 `uv run acrawl web` 으로 켠다 (기본 포트 3001). `acrawl_status` 의 `web_ui` 가 이 주소다. MCP 서버는 웹 서버 없이 돈다.
- 다른 컴퓨터에서는 켜 둔 `acrawl web` 의 `/mcp/` 로 등록한다: `claude mcp add --transport http acrawl http://<서버 IP>:3001/mcp/`, `codex mcp add acrawl --url http://<서버 IP>:3001/mcp/`.
  이렇게 연결하면 `acrawl_import_file`·`acrawl_import_subtitles`의 로컬 경로는 쓸 수 없어 사용자가 웹 화면 보유데이터 탭·문서·자막 탐색에서 올리고, `acrawl_export` 는 파일 대신 내려받는 `url` 을 돌려준다. 작업은 웹 서버에서 돌아 웹 화면에 '수집중' 행으로 보인다.

## MCP 로 작업하는 순서

1. `acrawl_status` 로 채널별 키 유무, 한도 수치, Serper 남은 크레딧을 본다.
2. `acrawl_estimate` 로 수집 조건의 Serper 크레딧과 YouTube 검색 횟수를 계산한다. Serper 채널을 고르면 결과를 사용자에게 알리고 진행할지 묻는다.
3. `acrawl_collect` 로 수집한다. 학술 논문은 `acrawl_collect_academic`, 내 파일(txt·xlsx·csv, 빅카인즈 뉴스 엑셀, TEXTOM 정제데이터)은 `acrawl_import_file` 이다. 수집 도구는 작업 id 를 바로 돌려준다.
4. `acrawl_jobs(job_id)` 를 몇 초 간격으로 부른다. `state` 가 `done` 이면 `result.dataset` 이 데이터셋 id 다. `error` 면 `message` 가 이유다.
5. `acrawl_datasets` 와 `acrawl_docs` 로 모인 문서를 확인한다.
6. `acrawl_refine` 으로 형태소 분석과 정제를 한다. 작업이 끝나면 `result.version` 이 정제 버전이다.
7. `acrawl_tables`, `acrawl_network` 로 분석 표를 받는다. 토픽 분석은 `acrawl_topic` 작업을 만들고 `acrawl_jobs` 로 결과를 본다.
8. `acrawl_export` 로 분석 표를 xlsx 로 저장하고 경로(HTTP 연결이면 `url`)를 사용자에게 알린다.

표 결과는 앞 `top` 행만 오고, `total` 이 전체 행 수다. 문서는 `page`·`size` 로 나눠 받는다.

TEXTOM 계정 도구는 `ACRAWL_TEXTOM=1` 일 때만 등록된다(기본 숨김). 켜져 있으면 TEXTOM 계정의 데이터는 `acrawl_textom_list`, `acrawl_textom_results` 로 읽고 `acrawl_textom_import` 로 로컬 수집리스트에 가져온다. 셋 다 브라우저의 TEXTOM 로그인 세션이 있어야 하고, TEXTOM 용량을 쓰지 않는다.

## 비용과 한도

수치는 `acrawl_status` 의 `limits` 에서 읽는다. 이 문서에 옮겨 적지 않는다.

- google:web 과 google:facebook 은 유료 Serper 크레딧을 쓴다. 수집 전에 `acrawl_estimate` 로 사용량과 남은 크레딧을 사용자에게 알린다.
- YouTube 는 하루에 검색 100회까지다.
- 네이버 검색 API 는 모든 네이버 채널이 월 호출 한도 하나를 나눠 쓴다.
- 수집 중에 Serper 크레딧이 떨어지거나 YouTube 한도를 넘으면 그 채널만 멈추고, 받은 문서와 다른 채널은 저장된다.
- KCI 는 `KCI_API_KEY` 가 있어야 수집할 수 있다. `acrawl_status` 의 `kci:article` 에 `requested` 가 있으면 키를 신청해 두고 발급을 기다리는 중이다.
- OpenAlex는 `acrawl_collect_academic(..., provider="openalex")`로 익명 수집이 기본이다. 먼저 `acrawl_academic_estimate`로 요청·USD 상한을 알린다. 기존 `OPENALEX_API_KEY`를 쓰려면 선불 잔액 차감 가능성까지 알리고 승인받아 `use_api_key=true`, `approved_usage=true`를 함께 준다. 가입·충전은 하지 않는다. 부분 수집은 작업 결과의 `keywords[].reason`과 `complete`를 확인한다.

## MCP 에 없는 일

- TEXTOM 계정 연동은 기본으로 꺼져 있다. 켜져 있을 때 TEXTOM 계정에 쓰는 일(`acrawl textom collect`, `acrawl textom refine`, `acrawl textom analyze --kind matrix`)은 계정의 유료 수집 용량과 분석을 쓴다. 사용자가 명시적으로 승인한 뒤에만 실행하고, `-y` 로 확인을 건너뛰지 않는다.
- Jev 감성분석은 유료 API 다. 웹 화면 분석 메뉴의 감성분석, 또는 `acrawl local senti doc out/web/datasets/<id>/versions/<v>.jsonl --method jev` 를 쓴다. CLI 는 실행 전에 예상 비용을 보여 준다. 사용자가 승인한 뒤에만 진행한다.
- 사용자사전은 `acrawl dict add`, `rm`, `use`, `import`, `list`, `show` 로 고친다 (웹 화면 사용자사전과 같은 파일). 정제할 때 `acrawl_refine` 의 `options.dictionary` 에 그룹 이름을 넣는다.
- 데이터셋·정제 버전 삭제, 이름 바꾸기, 키워드 정제(바로편집)는 웹 화면에서 한다.

## 데이터 위치

- 데이터셋은 저장소의 `out/web/datasets/<id>/` 에 있다. `raw.jsonl` 이 원문, `versions/<v>.jsonl` 이 정제 버전이다. 웹 화면과 같은 곳이라 수집리스트·정제리스트에 바로 보인다.
- 사용자사전은 `data/dict/<그룹>.tsv`, 내보낸 xlsx 는 `out/exports/` 에 있다.
- stdio 에서는 작업 목록이 MCP 서버 프로세스의 메모리에 있다. 웹 화면의 '수집중' 행에는 MCP 작업이 보이지 않고, 끝난 데이터셋만 보인다. MCP 서버가 꺼지면 진행 중인 작업도 멈춘다.

## 연구 확장

- 자동 모니터링은 웹 **자동 모니터링** 또는 `acrawl monitor`를 쓴다. `acrawl_monitor_create(config, baseline_dataset?)`는 일시정지 정의만 저장하며, `acrawl_monitor_estimate(config)`와 `acrawl_monitors(monitor_id?, run_id?)`는 외부 호출 없이 읽는다. 실행·활성화는 MCP에 없고, 웹/CLI에서 기간·주기·요청 상한을 승인해야 한다. 무료 채널·익명 OpenAlex만 자동 실행한다. 웹 서버가 켜진 동안 확인하며 CLI `tick`도 이미 활성화한 일정만 실행한다. 알림은 앱 안에만 남긴다. 누락을 삭제로 해석하거나 새 발견을 새 발행으로 설명하지 않는다. 포털의 complete:null과 KCI의 월/연도 날짜 정밀도를 확인한다. 오류·비정상 중단 시 일시정지하며 외부 요청을 자동 재시도하지 않는다.

- 학술 관계·비교는 `acrawl_academic_analysis(dataset_ids)` 또는 `acrawl research academic DATASET_A DATASET_B -o academic.xlsx`로 읽는다. 외부 조회 없이 DOI·OpenAlex ID 중복 후보, 선택 자료 내부 인용, ID가 있는 공저자·기관 관계, 출처·연도·언어별 메타데이터 범위를 보여준다. 원본을 삭제하지 않는다. OpenAlex에는 한국 논문도 있으므로 국내·해외 집단으로 설명하지 않는다. 인용수 미제공을 0으로 취급하지 않는다. 공저자·기관 연결은 표시 노드 사이만 계산하고 가중치는 전체 선택 자료를 쓴다.

- `acrawl_comment_estimate(ds_id, ...)`로 저장된 YouTube 영상의 댓글 수집 상한·API 쿼터를 먼저 알린 뒤 `acrawl_collect_comments`를 쓴다. 새 데이터셋은 `acrawl_jobs` 결과의 `dataset`에 있다. 영상별 `complete`·`reason`을 함께 확인한다. 댓글 비활성화·호출 상한 도달은 전수 수집 완료가 아니다.
- 리뷰·커뮤니티 파일의 평점·원본 ID·부모 ID를 유지하려면 웹의 열 매핑 가져오기 또는 `acrawl research import 파일 mapping.json --preset review`를 쓴다. 기존 업로드 방식은 유지된다.
- `acrawl_research(ds_id, run_id?)`는 저장된 연구 실행과 수정 이력을 읽는다. `acrawl_evidence`는 실행 당시 원문을 단어·토픽·속성별로 조회하고 재분석하지 않는다. `acrawl_research_export`는 JSON/XLSX/ZIP 다운로드 URL을 돌려준다.
- 유료 속성별 감성 실행은 MCP에 없다. 웹의 속성별 감성 화면 또는 `acrawl research prepare` → 마스킹 검토 → `acrawl research run`을 쓴다. 실행 전에 전송 문장·속성 기준과 예상 사용량을 확인한다. `suggest`도 먼저 전송 표본을 준비하며, 실제 자동 제안은 승인한 실행에서만 한다.
- 댓글·리뷰·자막의 첫 정제에서는 중복제거가 꺼져 있다. 동일 문구를 쓴 서로 다른 응답·자막 구간을 임의로 지우지 않기 위함이다.
- 연구 실행은 데이터셋의 `research/<run_id>/`에 저장된다. 정제 버전 변경·삭제 뒤에도 스냅샷은 남고 `stale`로 표시된다. 데이터셋 삭제 시에는 함께 삭제된다. 서버 재시작 후 완료/부분 결과 조회는 되지만 중단된 외부 호출은 자동 재개하지 않는다.

## 로컬 문서·자막 탐색

- 웹 **문서·자막 탐색**, CLI `acrawl discovery`, MCP는 같은 로컬 API·저장소를 쓴다. 데이터셋 1~5개를 각각 원문(`version:null`) 또는 저장된 정제 버전으로 선택한다. 검색 중 외부 추론·유료 API·모델 자동 다운로드는 없다. E5 모델 준비는 별도 명시적 작업이다. 데이터셋 링크로 미리 선택해도 자동 검색하지 않는다.
- `acrawl_search(selections=[{"dataset":"DATASET_ID","version":null}], query="디지털 웰빙", mode="lsa", limit=20)`는 탐색 결과를 저장하는 쓰기 도구다. `mode="tfidf"`는 표현 유사도 기준선이다. LSA는 선택한 자료에서만 연관성을 배우며 사전 학습 동의어·다국어 모델이 아니다. 코사인 점수는 상대적 유사도이며 신뢰도·사실 판정이 아니다. 작은 자료는 TF-IDF로 전환한다. 어휘에 없는 검색어·양의 유사도 없음은 빈 결과이고 오류가 아니다.
- 고정 한도: 검색어는 앞뒤 공백 제외 1~500자, 결과 1~100건(기본 20건), 포함 문서 최대 5,000개·검색 문자열 최대 5,000,000자다. 초과하면 표본을 뽑지 않고 거절한다. 원문은 제목·본문·영문 초록, 정제 버전은 저장된 토큰을 사용하고 빈 토큰 행은 제외한다. 검색어는 같은 문자 벡터화로 비교하고 형태소 분석을 다시 하지 않는다. TF-IDF는 문자 `char_wb` 2~4그램·최대 어휘 20,000개·`sublinear_tf=True`, LSA 성분은 `min(64,max(2,문서수//5),문서수-1,어휘수-1)`·`random_state=0`이다. 선택 어휘 밖의 표현은 검색되지 않을 수 있다.
- `acrawl_searches()`는 최근 50건 기록, `acrawl_searches(search_id="SEARCH_ID")`는 저장 당시 근거를 읽는다. 원문·선택 버전 메타데이터·검색어·설정·라이브러리 버전·해시·순위 결과는 웹 데이터 경로 `searches/<id>.json`에 고정 저장한다. 원본 수정·삭제·서버 재시작 뒤에도 남고 현재 자료가 달라지거나 없어지면 `stale`이다. 기록 조회·`/api/discovery/searches/<id>/export`의 JSON 다운로드는 재계산하지 않는다. HTTP 조회는 전체 자료 스냅샷을 생략하나 순위 결과의 원문은 제공하며, JSON 다운로드는 전체 스냅샷을 포함한다. 새 검색 근거의 원문은 별도로 복사한다. LSA·TF-IDF는 실제 문자열·순서·설정이 같은 최근 두 자료의 프로세스 내 인덱스를 재사용한다. 이력은 파일 크기·수정 시각이 일치하는 요약 파일을 읽고 없거나 손상되면 원본에서 복구한다. 고정 JSON은 바꾸지 않는다. 실행 가능한 pickle/joblib 인덱스나 자동 삭제는 없다.
- `acrawl_import_subtitles(path="/absolute/path/captions.vtt", name="강의 자막", media_url="https://example.org/lecture", preview_only=true)`로 UTF-8 SRT/WebVTT(BOM 허용)를 전체 검증하고 첫 20개 구간을 확인한다. `preview_only=false`는 별도 로컬 데이터셋을 만든다. 파일 최대 2MiB·5,000개 구간이다. WebVTT 헤더·선택적 ID/설정과 NOTE/STYLE/REGION을 지원하되 표시용 블록은 검색하지 않는다. 잘못된 시간·본문 누락·종료가 시작 이하인 구간·인코딩 오류는 조용히 버리지 않고 거절한다. 완전한 자막 재생 엔진은 아니다. 경로 가져오기는 stdio 전용이고 HTTP MCP에서는 웹 자막 패널에 올린다.
- 자막의 `source=media:subtitle`, `kind=transcript`, `cue_id`, `start_ms`/`end_ms`, 파일 SHA256·순번 기반 ID, 이름/참조 URL과 원문 출처를 보존한다. 파일명·해시는 데이터셋 정보에 남고 서버 파일 경로는 제공하지 않는다. 반복 문구·겹침·순서·0초 시작을 유지하고 날짜·화자는 추정하지 않는다. 기존 정제·연구·내보내기를 쓸 수 있으며 첫 정제는 중복제거가 꺼져 있다. HTTP(S) 미디어 URL은 참조일 뿐 내려받거나 재생·삽입하지 않는다.
- 사전 학습 검색은 `acrawl_embedding_search(selections=[{"dataset":"DATASET_ID","version":null}], query="전기차 충전", limit=20)` 작업을 만들고 `acrawl_jobs`로 결과를 읽는다. 기존 `acrawl_search`의 LSA/TF-IDF 인자는 유지한다. E5는 고정 `intfloat/multilingual-e5-small@614241f622f53c4eeff9890bdc4f31cfecc418b3`, CPU·로컬 파일·안전한 가중치를 사용한다. 384토큰 창·64토큰 겹침, 최대20,000구간으로 검색 문자열 전체를 덮고 최상위 구간의 정확한 문자 위치와 모델/설정/범위를 보존한다. 벡터 캐시는 실제 텍스트·모델·설정 해시별 숫자 배열+JSON이며 문서 ID/근거는 캐시하지 않는다. 유사도는 사실·신뢰도 판정이 아니다.
- `acrawl_models()`는 다운로드 없이 전체 모델 레지스트리의 로컬 준비 상태를 읽는다. 반환 목록에서 `key="e5"` 항목을 선택한다. 선택적 실행 환경은 `uv sync --extra research-ai`, 모델 준비는 웹 버튼 또는 명시적 `acrawl_setup_model(key="e5")` 작업이다. E5 공개 모델 다운로드는 약493MB이며 문서 추론은 외부 전송하지 않는다. 임베딩 검색과 모델 준비 CLI는 실행 중인 `acrawl web` 서버가 필요하다. `--server` 기본값은 `http://127.0.0.1:3001`; 대기30분 초과 후 `acrawl discovery job JOB_ID --server URL`로 같은 서버의 작업을 조회한다. 서버 재시작은 진행 중 메모리 작업을 복원하지 않는다. 모델·벡터·검색 기록은 자동 삭제하지 않는다.
- 웹 **미디어 전사·프레임 OCR**과 `acrawl media`는 최대250MiB·30분 파일 업로드/공개 직접 HTTP(S) 파일 다운로드를 제공한다. 로그인·쿠키·사이트 전용 추출은 없다. FFmpeg/ffprobe/Tesseract5, 선택적 `research-ai` 실행 환경과 명시적 whisper/ocr 모델 준비가 필요하다. 음성은 CPU int8·4스레드·VAD로 시간 구간을 만들며 오인식·빈 결과를 표시한다. OCR은 기본10/최대30 균등 시점·긴 변1280px 이하 프레임의 한국어/영어 글자·상자·엔진 점수를 보존한다. 점수는 정확성 확률이 아니고 인물·사물·프레임 사이 사건을 추정하지 않는다.
- `acrawl_media(media_id?,run_id?)`는 목록/원본 메타데이터/고정 실행을 읽는다. `acrawl_import_media(path,name?)`는 stdio 로컬 파일만, HTTP MCP는 웹 업로드를 사용한다. `acrawl_download_media(url,name?)`, `acrawl_transcribe_media(media_id,language="auto",name?)`, `acrawl_media_frames(media_id,max_frames=10,name?)`는 작업 ID를 반환하고 `acrawl_jobs`로 확인한다. 모든 모델 준비·다운로드·전사/OCR은 명시적 요청에서만 실행한다. 미디어 CLI도 같은 실행 중 웹 서버와 `--server`를 사용한다.
- 미디어 결과의 `media_id/run_id/media_sha256`, 전사 `start_ms/end_ms`, OCR `frame_index/time_ms/frame_sha256`를 유지한다. 일반 데이터셋·정제·탐색으로 연결하며 `visual_text`도 첫 정제 중복제거를 끈다. 빈 인식은 데이터셋을 만들지 않지만 빈 OCR 프레임은 남는다. 실행 당시 원문·설정·모델·프레임은 데이터셋 삭제와 서버 재시작 뒤에도 고정 내보내기로 읽는다. signed URL 등 전체 참조는 소유 실행/문서 근거에만 남기고 목록·작업 메시지에는 넣지 않는다. 중단된 실행은 자동 재시도하지 않는다. 원본·프레임·모델·기록은 자동 삭제하지 않는다.
- 웹 **근거 기반 답변**, CLI `acrawl answers`는 저장 검색의 고정 근거를 복사해 사용한다. `acrawl_prepare_answer(search_id, question, ranks?, mask_terms?, masked_overrides?)`는 외부 호출 없이 마스킹·실제 생성 payload·해시·견적을 준비하고 `acrawl_answers(answer_id?)`는 보관 결과를 읽는다. 생성·검증 실행 MCP 도구는 없다. 검색·답변을 열거나 준비하는 것만으로 외부 모델을 실행하지 않는다.
- 질문과 최대10개 근거(각2,000자·전체20,000자)를 전체 원문 문맥에서 마스킹한 뒤 발췌한다. 같은 길이 `█` 추가 치환만 허용한다. 웹·CLI의 첫 해시·요청 상한 승인으로 도구 비활성화 Codex(OpenAI)→Claude(Anthropic) 초안을 만들고, 생성된 주장·인용을 담은 새 검증 payload·해시·요청/USD 상한을 별도로 승인해야 Jev를 실행한다. 생성 최대2회/검증 최대3회이며 1회 상한도 가능하다. USD는 Jev만 포함하고 Codex·Claude 크레딧은 별도다. Jev 실패 때만 CLI 폴백을 허용한다.
- 초안은 검증 전이다. 정확한 인용 문자열·원문 위치를 검사하고, 모든 인용의 Jev 지원 확률·신뢰도>=0.8일 때만 supported로 표시한다. 대체 모델·낮은 신뢰도·모순·근거 부족은 검토가 필요하며 판정 완료도 사실 보장이 아니다. 고정 원문·payload·설정·오류·누락·실사용량을 보존하고 검색/자료 삭제·재시작 뒤에도 내보낸다. 내보내기에 로컬 원문이 포함된다. 실패·중단은 자동 재시도하지 않고 새 준비가 필요하다. 답변 CLI도 같은 실행 중 웹 서버를 사용한다.

```bash
uv run acrawl discovery search DATASET_A DATASET_B --query "디지털 웰빙" --mode lsa
uv run acrawl discovery search DATASET_ID --version 1 --query "시간 관리" --mode tfidf -o search.json
uv run acrawl discovery history
uv run acrawl discovery show SEARCH_ID
uv run acrawl discovery export SEARCH_ID search.json
uv run acrawl discovery subtitles captions.vtt --preview-only
uv run acrawl discovery subtitles captions.srt --name "강의 자막" --media-url "https://example.org/lecture"
```
