# TEXTOM 내부 API 메모

2026-10-23 REA 정찰 결과. 출처: 로그인된 Chrome(CDP `127.0.0.1:9223`)의 `inspect_web_page` 캡처, 공개 JS
(`/home/layouts/static/js/{collect,collect_table,common,settings}.js`, `pretreatment/pretreat.js`), 페이지 인라인 스크립트,
그리고 읽기 전용 요청으로 확인한 실제 응답. TEXTOM 비공개 API라서 예고 없이 바뀔 수 있다.

## 공통

- 서버: CodeIgniter. 인증은 `ci_session` 쿠키. `user_id`는 브라우저 localStorage에 있고 대부분 요청 body에 들어간다.
- 요청: `POST`, `application/x-www-form-urlencoded` (jQuery `$.ajax`). 배열은 `name[]=` 형태.
- 응답: `{"success": bool, "message": str, "data": {...}, "error": str}`. 목록류는 `data.viewData` 아래에 있다.
- 페이지 인라인 스크립트가 외부 JS보다 최신이다. 예를 들어 수집리스트는 `offset`이 페이지 번호(1부터)이고 `totalCount`는 보내지 않는다.

## 흐름

```
수집 등록 ─▶ 수집리스트(state: finish) ─▶ set_version ─▶ 전처리(init_pretreat ─▶ pretreat_submit)
      ─▶ 정제리스트(version no = sv_no, state: finish) ─▶ 결과 조회 / xlsx 다운로드
```
전처리가 끝나면 단어빈도·TF-IDF·N-gram은 바로 조회된다. 1-mode 매트릭스는 따로 등록해야 한다.

## 수집

| 동작 | 요청 | body | 확인 |
|---|---|---|---|
| 수집 등록 | `POST /collect/collect_portal_sns` | `user_id`, `keywords[]`(여러 개), `start_date`, `end_date` (`YYYY-MM-DD`), `unit=N`, `channels` = JSON `{"target":["naver","google"],"category":{"naver":["blog","news"],"google":["web"]}}` | JS |
| 수집리스트 | `POST /collect_list/get_collect_list` | `user_id`, `keyword`(검색어), `collect_type=list`, `offset`(페이지, 1부터) | 실측 |
| 채널별 수집량 | `POST /collect_list/get_collect_data_table` | `data_no`(idx), `collect_type=list`, `parent=Y` | 실측 |
| 수집 상태 | `POST /collect_list/get_collect_order_list` | (페이지 참고) | JS |
| 삭제 | `POST /collect_list/remove_collect_item` | `indexes`(쉼표), `data_type` | JS (쓰지 않음) |

채널 카테고리: naver `blog news cafe kin web` · daum `blog news cafe web` · google `web news facebook`.

수집리스트 응답 `data`: `success`, `total_count`, `search_count`, `data_list[]`, `order_res[]`, `pagination`(HTML).
`data_list[]` 항목: `idx`, `no`, `state`(`calc` 등), `title`, `date_start`, `date_end`, `channel_kind`, `regdate`, `total_size`(KB), `group_idx`, `group_count`.
`order_res[]` 항목: `idx`, `wait_no`, `state`(`finish`면 수집 완료).

## 전처리 (정제)

| 동작 | 요청 | body |
|---|---|---|
| 전처리 버전 만들기 | `POST /collect_list/set_version` | `head_collect_index`(수집 idx), `user_id`, `data_type=list`, `data_count=1` |
| 전처리 대상 | `POST /preprocess/get_pretreat_list` | `user_id` → `pretreat_list: {keyword_type, merge_idx, sv_no, total_size, keyword_info}` (실측). `error_code` 402면 init 필요, 403이면 선택된 데이터 없음 |
| 초기화 | `POST /preprocess/init_pretreat` | `user_id`, `data_type`, `merge_idx`(수집 idx), `sv_no`(목록 응답 값) |
| 전처리 실행 | `POST /preprocess/pretreat_submit` | `user_id`, `data_type`=`keyword_type`, `merge_idx`, `size`=`total_size` — **셋 다 전처리 대상 응답 값**. `merge_idx`는 수집 idx가 아니다 (수집 idx를 넣으면 `is_success: true`를 주지만 아무 것도 만들어지지 않음, 실측) |
| 사용자 사전 | `POST /preprocess/get_user_dict_list` | `user_id` → `{is_success, user_dict:[{idx,file_name,title}]}` (실측) |

`preprocess_history`:
```json
{
  "select_data": {"column": ["title", "contents"]},
  "pos_analysis": {"apply": "True", "language": "ko", "pos_tagger": "mecab",
                   "pos_select": ["noun", "verb", "adjective", "foreign", "number"],
                   "user_dictionary": {"apply": "False", "dictionary_no": "-", "dictionary_file_path": "-"}},
  "preprocess": {"apply": "True",
                 "duplicate": {"apply": "True", "duplicate_type": "perfect_match", "column": ["title", "contents"], "threshold": "-"},
                 "spam_filtering": {"apply": "False", "column": [], "keyword_list": []}},
  "is_integration": false
}
```
영어는 `language=en`, `pos_tagger=CoreNLP`. `noun`은 항상 포함된다.

## 정제리스트 / 분석

| 동작 | 요청 | body | 확인 |
|---|---|---|---|
| 정제 버전 목록 | `POST /clean_list/get_version_group_list` | `user_id`, `search_keyword`, `offset`(페이지, 1부터) | 실측 |
| 분석 가능 목록 | `POST /analyze_list/get_version_group_list` | `user_id`, `keyword`, `page` | 실측 |
| 버전 상세 | `POST /analyze_list/get_data_info` | `sv_no`, `user_id` | 실측 |
| 단어 결과 | `POST /analyze/get_analyzed_word_list` | `sv_no`, `offset`, `anal_type`(`word`/`tfidf`), `search_keyword`, `unit_count=100`, `match_correct`, `match_upper` | 실측 |
| 정제 데이터 다운로드 | `GET /clean_list/download_content/{sv_no}` | | 실측 (xlsx) |
| 결과 다운로드 | `GET /analyze_/download_result/{sv_no}/{method}` | method: `word_freq`, `tfidf`, `bigram`, `trigram` | 실측 (xlsx) |
| 1-mode 매트릭스 등록 | `POST /analyze/set_matrix_mode_1` | `sv_no`, `words` = JSON 배열 `["단어\t빈도\t비율\t누적", ...]` (2~200개) | JS |
| 매트릭스 진행 상태 | `POST /analyze/monit_matrix_mode_1` | `sv_no` → `data.working` | 실측 |
| 매트릭스 결과 | `POST /analyze/get_matrix_data` | `sv_no`, `offset`, `mode_type=1mode`, `matrix_type`(`''`, `edge`, `euclidean`, `cosine`, `jaccard`, `peason`) | 실측 (없으면 `error_code` 200) |

단어 결과 응답: `data.data_list[]`.
- `word`: `{"no", "detail": [단어, 빈도, 백분율, 누적백분율]}`
- `tfidf`: `{"no", "word", "value"(TF-IDF), "value1"(DF), "value2"(IDF)}`

버전 목록 항목: `no`(=`sv_no`, 분석 목록에서는 `final_no`), `state`, `version_no`, `raw_no`, `raw_type`, `data_name`, `created_at`.
