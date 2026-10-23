# academic-crawler

TEXTOM(빅데이터 텍스트 분석 플랫폼)을 개인 용도로 재현하는 Python CLI `acrawl`. 두 트랙이 있다.

| 트랙 | 하는 일 | 필요한 것 |
|---|---|---|
| `acrawl textom` | 내 TEXTOM 계정으로 수집 등록 → 전처리 → 분석 결과 조회·xlsx 다운로드 | Chrome 에서 TEXTOM 로그인 + DevTools 포트 |
| `acrawl local` | TEXTOM 없이 공식 검색 API로 수집 → kiwipiepy 형태소 분석 → 빈도·TF-IDF·N-gram·동시출현 매트릭스 → xlsx/csv | 네이버·카카오·YouTube API 키 (있는 것만) |

TEXTOM 내부 API 정리는 [docs/textom-api.md](docs/textom-api.md) 참고 (REA로 분석).

## 웹 화면

```bash
uv run acrawl web            # http://127.0.0.1:8000 이 브라우저로 열린다 (--port, --no-open)
```

- **TEXTOM 탭**: 수집 등록, 수집리스트(상세·전처리), 정제리스트(결과 보기·매트릭스·xlsx 다운로드). 계산은 TEXTOM 서버가 한다.
- **독립 수집 탭**: TEXTOM 없이 공식 API로 수집 → 형태소 분석 → 분석. `.env` 에 키가 없는 소스는 꺼져 있다.
- **파일 분석 탭**: TEXTOM 정제 데이터 xlsx(제목/본문 자동 인식)나 내 xlsx·csv를 올려 이 컴퓨터에서 분석한다. API 키가 필요 없다.
- 결과: 빈도·TF-IDF·N-gram·매트릭스·문서 표, 워드클라우드·빈도 막대·동시출현 네트워크, xlsx 다운로드.

서버는 `127.0.0.1` 에만 열린다 (TEXTOM 로그인 세션을 빌려 쓰므로 다른 기기에 열지 않는다).
수집 등록·전처리·매트릭스는 확인창을 거친다. 결과 파일은 `out/web/` 에 남는다.

## 설치

```bash
uv sync
cp .env.example .env   # 키 채우기
uv run acrawl --help
```

## textom 트랙

비밀번호를 다루지 않는다. 브라우저에서 로그인된 세션(쿠키)을 Chrome DevTools 로 빌려 쓴다.

1. Chrome 을 DevTools 포트와 함께 띄우고 TEXTOM 에 로그인한다. 기본 포트는 `9223`, 바꾸려면 `.env` 의 `TEXTOM_CDP`.
   ```bash
   open -na "Google Chrome" --args --remote-debugging-port=9223 --user-data-dir="$HOME/.chrome-textom"
   ```
2. 명령:
   ```bash
   acrawl textom list                       # 수집리스트 (idx, 상태)
   acrawl textom list clean                 # 정제리스트 (sv_no)
   acrawl textom collect -k 사과 -k 배 --start 2026-07-01 --end 2026-10-01 \
       --channels naver_blog,naver_news,daum_blog,google_web
   acrawl textom status <idx>               # 채널별 수집량
   acrawl textom refine <idx> --pos noun,verb,adjective
   acrawl textom analyze <sv_no> --kind freq,tfidf,ngram -o out/result.xlsx
   acrawl textom analyze <sv_no> --kind matrix --top 50      # 1-mode 매트릭스 등록 후 결과 대기
   acrawl textom download <sv_no> --what content,word_freq,tfidf,bigram
   ```
   `collect`·`refine`·`matrix` 는 계정 수집 용량이나 분석을 사용하므로 실행 전에 확인을 묻는다 (`-y` 로 생략).

채널: `naver_{blog,news,cafe,kin,web}`, `daum_{blog,news,cafe,web}`, `google_{web,news,facebook}`.

## local 트랙

키 발급 (모두 무료 한도 있음):
- 네이버 검색 API: 네이버 클라우드 콘솔 → NAVER API HUB 이용 신청 → Application 등록(검색) → Client ID/Secret 을 `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET` 에.
  개발자센터(developers.naver.com) 키는 쓸 수 없다 (2026-07 신규 신청 중단, API HUB 로 이관).
- 카카오(다음) 검색 API: https://developers.kakao.com → REST API 키 → `KAKAO_REST_KEY`
- YouTube Data API v3: Google Cloud Console → API 키 → `YOUTUBE_API_KEY`

키가 없는 소스는 경고만 내고 건너뛴다.

```bash
# 한 번에
acrawl local run -k 사과 --source naver:blog,naver:news,daum:blog,youtube --limit 300 \
    --start 2026-07-01 --end 2026-10-01 -o out/사과.xlsx

# 단계별
acrawl local collect -k 사과 --source naver:blog --limit 300 --full-text -o data/raw.jsonl
acrawl local refine data/raw.jsonl --pos noun,verb --stopwords stop.txt --synonyms syn.txt -o data/tokens.jsonl
acrawl local analyze data/tokens.jsonl --kind freq,tfidf,ngram,matrix --top 50 -o out/results.xlsx
```

- 소스: `naver:{blog,news,cafe,kin,web}`, `daum:{blog,cafe,web,video}`, `youtube`
- 검색 API 는 제목+요약만 준다. `--full-text` 를 주면 원문 페이지 본문을 따로 받아온다 (느림).
- 네이버·카카오 API 는 기간 지정을 지원하지 않아 받은 결과를 날짜로 거른다. 네이버는 검색어당 최대 1,000건.
- 불용어 파일: 한 줄에 한 단어. 유의어 파일: `대표어,유의어1,유의어2`. 사용자 사전(`--user-words`): 한 줄에 한 단어.
- 기본 최소 단어 길이는 2 (`앱` 같은 한 글자 명사까지 보려면 `--min-len 1`).

## 개발

```bash
uv run pytest
```

TEXTOM 내부 API 는 비공개라 예고 없이 바뀔 수 있다. 엔드포인트는 `src/academic_crawler/textom/client.py` 한 곳에 있다.
개인 계정·저빈도 사용을 전제로 한다.
