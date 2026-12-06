# academic-crawler

TEXTOM(빅데이터 텍스트 분석 플랫폼)을 개인 용도로 재현하는 Python CLI `acrawl`. 두 트랙이 있다.

| 트랙 | 하는 일 | 필요한 것 |
|---|---|---|
| `acrawl textom` (기본 숨김) | 내 TEXTOM 계정으로 수집 등록 → 전처리 → 분석 결과 조회·xlsx 다운로드 | Chrome 에서 TEXTOM 로그인 + DevTools 포트 |
| `acrawl local` | TEXTOM 없이 공식 검색 API로 수집 → kiwipiepy 형태소 분석 → 빈도·TF-IDF·N-gram·동시출현 매트릭스 → xlsx/csv | 네이버·카카오·YouTube·Serper API 키 (있는 것만) |

TEXTOM 계정 연동(textom 트랙, 웹의 TEXTOM 계정 화면, MCP 의 TEXTOM 도구)은 기본으로 숨겨 둔다. `.env` 에 `ACRAWL_TEXTOM=1` 을 넣고 서버를 다시 켜면 모두 다시 보인다. 숨긴 이유와 남는 차이는 아래 [TEXTOM 계정 연동 숨김](#textom-계정-연동-숨김)에 있다.

TEXTOM 내부 API 정리는 [docs/textom-api.md](docs/textom-api.md) 참고 (REA로 분석).

처음 받아 설치한다면 [docs/SETUP.md](docs/SETUP.md) 의 순서를 따른다 (준비물 → clone → `uv sync` → `.env` → `uv run acrawl web`).

## 웹 화면

```bash
uv run acrawl web            # http://127.0.0.1:3001 이 브라우저로 열린다 (--port, --no-open)
uv run acrawl web --allow 192.168.1.0/24   # 같은 대역의 다른 컴퓨터도 접속 (.env 의 ACRAWL_WEB_ALLOW 와 같음)
```

TEXTOM과 같은 흐름·메뉴·화면 구성으로 만들었다(결제·멤버십·로그인 같은 상용 요소는 뺐다).
- 왼쪽 메뉴: 대시보드 · 수집(데이터 수집, 수집리스트) · 정제(데이터 전처리, 정제리스트) · 분석 · 커스터마이징.
- 왼쪽 위 ≡ 버튼으로 메뉴를 아이콘만 보이게 접는다. 오른쪽 패널은 › 버튼으로 접는다. 두 상태 모두 기억된다.
- 오른쪽 위 "acrawl ▾" 메뉴(TEXTOM 계정 메뉴 자리)에서 사용자사전으로 간다. `ACRAWL_TEXTOM=1` 이면 TEXTOM 계정도 나온다.
- 대시보드에는 최근 1개월 수집·정제 현황과 최근 수집리스트·정제리스트 5개가 나온다.

왼쪽 메뉴 순서대로 쓴다.

1. **데이터 수집**: 탭은 포털/채널 · 학술(KCI) · 보유데이터. [수집리스트생성 »]을 누르면 수집이 뒤에서 돌고, 바로 수집리스트로 간다.
   - 포털/채널: 공식 검색 API로 수집한다. 채널별 최대 건수는 정하지 않고 API가 주는 만큼 받는다 (TEXTOM과 같음).
     유료인 구글 웹문서·구글페이스북(Serper)만 키워드·기간마다 100건까지 받는다.
     채널 안내마다 받는 건수와 호출 한도가 나온다 (아래 [API 한도](#api-한도) 표와 같은 값).
     - 채널: 네이버(웹문서·뉴스·블로그·카페·지식IN), 다음(웹문서·티스토리·카페), 구글(웹문서·뉴스·구글페이스북), YouTube·다음 동영상(acrawl 추가).
       `.env` 에 키가 없는 채널은 꺼져 있다.
     - 구글 웹문서·구글페이스북은 Serper 검색 API 로 받는다 (유료 크레딧, 가입 때 무료 2,500개). 구글 줄에 남은 크레딧이 나온다.
       [수집리스트생성]을 누르면 확인창에 Serper 크레딧 최대 사용량과 YouTube 최대 검색 횟수가 나온다.
       크레딧을 다 쓰면 웹문서·구글페이스북 체크박스가 꺼지고 구글 줄에 빨간 경고가 나온다 (구글 뉴스는 RSS 라 그대로 쓴다).
       수집 중에 크레딧이 떨어지거나 YouTube 하루 검색 한도를 넘으면 그 채널만 멈추고, 그때까지 받은 문서와 다른 채널은 저장한다.
     - 다음 뉴스는 카카오 검색 API 에 없어 "API 없음"으로 꺼져 있다. 빅카인즈(bigkinds.or.kr)에서 뉴스 검색 결과를 엑셀로 받아 보유데이터로 올리면 된다.
     - 단어 검색량: 채널별 검색 결과 수를 보여 준다 (쉼표로 5개까지). TEXTOM의 네이버 검색량 자리다.
     - 수집 단어: [+]로 5개까지 넣으면 같은 수집조건으로 단어마다 수집리스트를 따로 만든다 (TEXTOM 단어추가와 같음).
     - 연산자 `""` `+` `-` `|` 는 네이버·구글에만 적용한다. 네이버 검색 API는 `|` 만 알아들어서 `-단어`와 `"구절"`은 받은 문서(제목 + 요약)에서 거른다.
     - 수집단위(일·주·월·년): 날짜를 지정할 수 있는 구글(뉴스·웹문서·구글페이스북)·YouTube만 기간을 나눠 요청한다. 최대 기간은 TEXTOM과 같다 (일 60일, 주 6개월, 월 36개월, 년 10년, 사용안함 3년).
   - 학술(KCI): KCI 논문을 논문명·키워드·초록에서 찾는다 (단어마다 최대 1,000건, 연도 기간). `KCI_API_KEY` 가 있어야 한다.
   - 보유데이터: txt·xlsx·csv를 5개까지 올린다. 파일마다 수집리스트가 하나씩 생긴다.
     - 스프레드시트는 TEXTOM 규칙대로 A열 제목, B열 본문, C열 채널, D열 날짜로 읽는다. 열이 하나면 A열이 본문이다. txt는 한 줄이 문서 하나다.
     - TEXTOM 정제 데이터 xlsx를 올리면 제목/본문을 머리글로 찾고, `정제데이터` 열은 정제 버전 1이 된다.
     - 빅카인즈 뉴스 검색 결과 엑셀은 그대로 올리면 제목·본문·일자·URL 을 읽고, 채널은 빅카인즈(뉴스) (`bigkinds:news`)가 된다.
       `뉴스 식별자`·`언론사` 열로 알아본다. 언론사·키워드 열은 넣지 않는다.
2. **수집리스트**: 탭은 포털 · 학술(KCI) · 보유데이터. 행을 누르면 선택되고, 오른쪽 "데이터 선택"에 채널(섹션)별 수집량·용량이 나온다.
   [미리보기]는 원문을 새 창으로 연다. 여러 개를 골라 [데이터 전처리하기 »]를 누르면 전처리 화면으로 함께 넘어간다.
3. **데이터 전처리**: 화면 구성은 TEXTOM과 같다. 탭마다 [적용 »]으로 전처리 이력에 넣고, 오른쪽 [데이터 전처리하기 »]로 등록한다.
   - 형태소 분석 탭: 컬럼선택(학술은 제목·국문 초록·다국어 초록), 형태소 분석 옵션선택/선택안함, 한국어(Kiwi)/ENG(영문 토큰), 분석품사, 사용자 사전(사전 지정).
   - 데이터 정제 탭: 옵션선택/선택안함, 완전일치 중복제거(컬럼 선택), 스팸 필터링(포함·제외 키워드 5개까지, AND/OR을 왼쪽부터 잇는다).
   - 전처리 이력: 이력을 체크해 삭제하면 그 설정만 처음 상태로 돌아간다. 검증 알림은 TEXTOM과 같은 순서·문구다.
   - 데이터 통합하기: 여러 데이터를 골라 왔으면 기본으로 하나("A 외 N개의 데이터")로 합쳐 정제한다. 끄면 데이터마다 따로 정제한다.
   - 결과 기준 (TEXTOM과 같다)
     - 한 글자 단어도 남긴다. 명사에 의존명사·수사·대명사를 넣는다. 동사·형용사는 어간만 남긴다 ('좋', '듣').
     - 중복제거는 고른 컬럼마다 따로 본다. 제목이나 본문 중 하나라도 앞 문서와 같으면 중복이다.
     - 중복·스팸으로 빠진 문서는 지우지 않고 빈 행으로 둔다. 번호는 그대로이고 분석에서만 빠진다.
     - 불용어·유의어·사용자 단어는 사용자사전으로 통일했다. CLI에는 `--stopwords` `--synonyms` `--user-words` 가 남아 있다.
4. **정제리스트**: 전처리 한 번이 목록 한 줄이고, 그 안에서 키워드 정제·정제 업로드로 버전이 1, 2, …로 쌓인다.
   - 제목 카드의 ✎ 로 이름을 바꾼다. 버전마다 바로편집 · 다운로드 · 변경단어 · 사용자사전(정제 때 쓴 사전 내용) · 메모가 있다.
   - 다운로드 xlsx는 TEXTOM 열(번호·제목·본문·채널·세부채널·시작 날짜·종료 날짜·url·정제데이터)에 문서 날짜를 더한다.
   - 정제 업로드: 내려받은 xlsx의 정제데이터를 고쳐 올리면 고른 버전으로 새 버전이 된다. 번호(A열)는 바꾸지 않는다.
   - 전처리 정보(수집정보·형태소 분석·데이터 정제)를 복사하거나 CSV로 받는다. 정제 중인 줄은 새로고침(30초)으로 바뀐다.
   - **바로편집(키워드 정제)** 은 새 창으로 열린다. 원문/정제 데이터와 TF·N-gram(AI 자동정제 = 빈도 × PMI 추천, Bigram~Tetragram)을 보면서 단어를 바꾸거나 지운다.
     '변경할 단어를 포함한 데이터 제거'를 켜면 그 단어가 들어간 문서를 데이터에서 뺀다. 결과는 신규버전 생성 또는 기존버전 적용으로 저장한다.
5. **사용자사전** (오른쪽 위 메뉴): 그룹마다 '변경할단어 → 수정단어'를 둔다. 수정단어가 비면 그 단어를 지운다. 띄어 쓴 변경할단어(예: '디지털 웰빙')는 한 단어로 묶는다.
   단어검색, 엑셀 일괄적용, 사용/미사용, 다른 그룹으로 이동, 그룹 이름 수정을 할 수 있다.
6. **데이터 분석**: 정제 데이터마다 분석 정보(정제버전 · 형태소분석기 · 품사별 단어 수)와 분석 내역 18개가 나온다.
   [분석하기]나 오른쪽 [데이터 분석하기 »]를 누르면 **분석 콘솔**이 새 창으로 열린다.
   - 품사별 단어 수는 TEXTOM처럼 원문 기준이다 (중복·스팸으로 비운 문서의 단어도 센다). 예전 버전은 처음 열 때 한 번 계산해 둔다.
   - 콘솔 화면은 TEXTOM과 같다: 메뉴 6개와 하위 탭, 왼쪽 옵션 · 오른쪽 결과. 오른쪽 끝 ‹ 버튼은 데이터 정보(용량 · 수집일 · 형태소분석 · 분석품사 · 정제일 · 정제버전, 원문/정제 미리보기)다.
   - 메뉴마다 마지막 선택·설정을 정제 버전별로 저장해 다시 열면 그대로 보인다. 토픽·QAP·감성은 결과까지 저장한다.
   - 표는 화면 그대로 xlsx로, 그림은 PNG로 받는다. 실행 전 확인·알림 문구는 TEXTOM 원문이다.
   - 단어분석: 단어 빈도 · N-gram(2~4) · TF-IDF · 시계열. 왼쪽 단어표에서 고른 단어로 워드클라우드·버블·막대·N-gram 네트워크를 그린다.
     TF-IDF 는 TEXTOM 과 같은 식이다: IDF = ln(N / DF) (N = 단어가 있는 문서 수), TF-IDF = 전체 빈도 × IDF. 평활하지 않으므로 모든 문서에 나온 단어는 0 이다.
     시계열은 일·주·월·년 단위로 수집량(채널별 열, 예: 네이버(블로그)·구글(뉴스))이나 고른 단어의 빈도를 센다. 문서가 없는 기간도 0 으로 넣는다.
     선형 추세선은 계열마다 최소제곱 직선 y = ax + b (x = 1, 2, … 기간 순번)의 수식과 R² 를 준다. 날짜가 있는 포털/채널 수집 데이터에서만 된다.
   - 매트릭스 1-mode: 단어 2~200개를 고르거나 단어 파일을 올려 만든다 (파일 단어 중 데이터에 있는 단어를 번호 · 단어 · 빈도(건)로 보여 준다).
     결과 탭은 매트릭스 · 엣지리스트(Word1 · Word2 · Weight(TF)) · 상관 · 유클리디언 · 코사인 · 자카드 계수다 (TEXTOM처럼 표만, 계수 표의 대각선은 0).
     계수는 문서 출현(0/1) 기준이다. TEXTOM의 계수 식은 공개되어 있지 않아 숫자가 다를 수 있다. [다운로드]는 지금 고른 탭의 표를 xlsx로 받는다.
   - 매트릭스 2-mode: 열단어와 행단어를 따로 고르고 [선택 완료]로 저장한다 (한쪽에서 고른 단어는 다른 쪽에서 못 고른다). 결과 탭은 1-mode와 같고, 계수 표는 행단어 × 열단어다.
   - 네트워크 분석: [매트릭스] 1-Mode 선택 단어를 중심으로 계산한다(python-igraph). 표의 숫자는 TEXTOM처럼 소수 5자리에서 자른다.
     노드 배치는 서버가 계산하고(Fruchterman-Reingold), 그림·시각화 설정은 TEXTOM 화면과 같다. 노드 크기는 빈도 또는 매개중심성 기준이다.
     - 전체 네트워크: Network Measures 10행 (Nodes · Total Edges · Diameter · Average Degree · Average Path Length · Degree/Closeness/Betweenness Centralization · Connected Components · Graph Density).
       연결정도 중앙집중도는 TEXTOM처럼 가중 연결정도(공출현 합)로 구한다. 옵션이 없어 [적용] 없이 바로 계산한다.
     - 중심성: 연결 중심성(가중 연결정도 ÷ (n−1)) · 근접 · 매개 · 아이겐벡터 · 페이지 랭크 · 클러스터링 계수. 단어는 빈도 순이다.
     - 에고네트워크: 에고(Ego) 노드 단어를 입력한다. 속성은 Size · Ties(에고 연결 포함) · Pairs · Ego-Density · Broker · Ego Between,
       Ego-Density 는 TEXTOM 매뉴얼 예시(알터가 모두 이어지면 0)에 맞춰 이어지지 않은 알터 쌍의 비율(Broker ÷ Pairs)로 낸다.
     - 최단경로: 시작단어·도착단어를 입력한다. 표는 최단경로 길이 · 최단경로 수 · 경로("GS25,후기")이고, 네트워크·생키로 본다.
     - CONCOR: 2·4·8·16 군집.
     - 클러스터링: Louvain·Leiden·Girvan-Newman·Clauset-Newman-Moore.
   - 토픽 분석: TEXTOM과 같은 기본값·범위를 쓴다 (alpha 0.5 (0.01~1) · beta 0.01 (0.01~1) · iterations 50 (50~2000) · 토픽 수 10 (2~30) · 토픽 단어 수 30 (1~100)).
     랜덤 값을 쓰지 않으면 seed 를 고정해 결과가 같게 나온다.
     - 최적 토픽 성능: 토픽 수 2 부터 정한 토픽 수까지 Perplexity Score·Coherence Score 를 계산한다.
       Perplexity Score 는 TEXTOM 처럼 로그 척도다: -log(perplexity) = 단어당 로그 우도 (음수). Coherence Score 는 토픽 단어 수만큼의 상위 단어로 구한 UMass 다.
     - LDA 토픽모델링: 토픽 단어(토픽 구분 · 토픽 포함단어 · 토픽 포함확률) · 토픽 문서(원문 = 정제 단어 전체 · 토픽 구분 · 토픽 포함확률) · LDAVis.
       LDAVis 는 pyLDAvis 3.4 화면(ldavis.v3.0.0.js)을 새 창으로 연다. 데이터는 학습한 모델로 pyLDAvis 와 같은 계산(토픽 간 Jensen-Shannon divergence + 고전 MDS, λ 관련도)을 해서 만든다.
       토픽 번호는 LDAVis 처럼 토큰 비중이 큰 토픽부터 1, 2, … 이다.
   - QAP 가설검정: 같은 단어로 만든 1-Mode 매트릭스 xlsx·xls 를 올린다. Permutation 은 5000 까지.
     - 상관분석: 피어슨·자카드·유클리디안. P-Value 는 순열(permutation) p 다: 한 매트릭스의 행·열을 같은 순서로 섞어 계산한 값이 실제 값 이상(유클리디안은 이하)인 비율.
       TEXTOM 의 상관 P-Value 와 계산 방식이 달라 숫자가 다를 수 있다. 결과 xlsx 의 qap_info 시트에도 적는다.
     - 회귀분석: MRQAP. 첫 파일이 종속 매트릭스다. Parameters 는 단어 개수(N) · R-Square · P-Value(R² 순열 p),
       계수표는 독립 매트릭스마다 비표준화 계수 · 표준화 계수 · P-Value(순열 p) · 표준오차(OLS)다.
   - 감성분석:
     - 문서분류 (긍정·중립·부정):
       - Jev (TypeSafe, TEXTOM GPT-4o-mini 자리). 라벨이 필요 없다. 실행 전에 예상 비용을 보여 준다. TEXTOM GPT 처럼 분류 성능 표는 없다.
       - Bayesian Classifier: 라벨 100~1,000건, 80/20 평가.
       - KoELECTRA (TEXTOM ELECTRA 자리): 라벨 20~1,000건으로 미세조정한다 (30건 이상이면 80/20 평가).
       - 분류 성능은 평가 데이터의 전체 정확도와 감성별 정확도(재현율)를 % 로 보인다.
       - 원문파일을 받아 B열(감성)을 채운 뒤 학습데이터로 올린다. 학습데이터는 TEXTOM 예시파일처럼 머리글 없이 A열 문장·B열 감성이다 ('원문'·'감성' 머리글이 있는 표도 된다).
     - 감성어휘: 빈도 상위 단어의 9감성(호감·흥미·기쁨·거부감·두려움·슬픔·놀람·분노·통증, 놀람은 TEXTOM 처럼 부정)과 감성강도(1~5)를 Jev로 판정한다.
       판정 결과는 `out/cache` 에 남아 다음에는 비용이 들지 않는다. TEXTOM 자체 감성사전은 쓸 수 없어 판정 방식이 다르다.
7. **커스터마이징**: TEXTOM 화면과 같다. 위 탭 10종(워드클라우드·바차트·에고네트워크·파이차트·라인차트·N-gram 네트워크·1-way 워드트리·트리맵·매트릭스·네트워크),
   왼쪽 시각화 결과, 오른쪽 시각화 파일 업로드와 시각화 설정(↻ 재설정)이다. 탭을 처음 열거나 바꾸면 예시 데이터로 그린다.
   - 파일 형식은 TEXTOM 예시파일과 같다. 단어·빈도(워드클라우드·바차트·파이차트), 트리맵(단어·빈도·그룹), 라인차트(계열·x축·값)는 머리글 없이 A열부터,
     엣지리스트(에고네트워크·1-way 워드트리·매트릭스·네트워크)와 N-gram 은 첫 행이 word1 · word2 · weight 다. 네트워크류는 최대 50개 단어를 쓴다.
   - 시각화 설정의 항목·선택지·기본값과 그림은 TEXTOM 화면 코드를 옮겼다. [키워드 선정]에서 그릴 단어(행)를 고르고 정렬한다.
   - 에고네트워크 · 매트릭스 · 네트워크의 노드 배치와 군집은 서버가 계산한다 (Fruchterman-Reingold · 루베인).
   - 파이차트는 TEXTOM처럼 amCharts 4(2D · 2D 변형 · 3D · 3D 변형)로 그린다. 무료 라이선스라 amCharts 로고가 보인다.
   - [다운로드]는 지금 그림을 PNG(customized_날짜.png, 투명 배경)로 받는다.
8. **TEXTOM 계정** (기본 숨김, `ACRAWL_TEXTOM=1` 일 때만): TEXTOM 서버에 수집 등록·전처리를 하고, 수집리스트와 정제리스트를 본다. [로컬로 가져오기]는 정제 데이터 xlsx를 받아(GET) 로컬 수집리스트에 넣는다. TEXTOM 용량은 쓰지 않는다.

서버는 기본으로 `127.0.0.1` 에만 열린다. `.env` 에 `ACRAWL_WEB_ALLOW=192.168.1.0/24` 처럼 대역을 적으면(또는 `--allow`)
그 대역의 컴퓨터도 `http://<이 컴퓨터 주소>:<포트>` 로 접속하고, 다른 주소는 403 으로 막는다. 웹 화면에는 로그인이 없다.
허용한 컴퓨터는 이 컴퓨터의 TEXTOM 로그인 세션, API 키(수집·Serper 크레딧·Jev 과금), 데이터 삭제를 모두 쓸 수 있으니 믿을 수 있는 네트워크만 적는다.
macOS 는 처음 열 때 들어오는 연결을 허용할지 묻는다.
TEXTOM 수집 등록·전처리는 확인창을 거친다. 데이터는 `out/web/datasets/` 에 원문과 정제 버전별 파일로 남는다.

## TEXTOM 계정 연동 숨김

2026-10-30 에 TEXTOM 계정 연동을 기본으로 숨겼다. 코드는 지우지 않았고, 테스트도 그대로 돈다.
- 다시 켜기: `.env` 에 `ACRAWL_TEXTOM=1` 을 넣고 `launchctl kickstart -k gui/$(id -u)/com.acrawl.web` 으로 서버를 다시 켠다. stdio MCP 는 클라이언트를 다시 연결한다.
- 꺼져 있을 때: `/api/textom/*` 는 404, `acrawl textom` 은 안내 후 종료, MCP 에는 TEXTOM 도구 3개가 없다. 헤더 메뉴와 대시보드의 TEXTOM 계정 카드도 숨는다.
- 그대로 남는 것: TEXTOM 에서 받은 정제데이터 xlsx 업로드, 이미 가져온 TEXTOM 데이터셋의 표시.

전처리, 분석 18종, 커스터마이징, 내보내기는 acrawl 만으로 된다. 수집에는 TEXTOM 계정이 있어야 메워지는 차이가 남는다.
- 네이버·다음 API 는 채널·단어마다 최신 1,000건까지만 준다. 인기 단어를 긴 기간으로 모으면 앞부분이 빠진다.
- 다음 뉴스는 API 가 없다.
- 단어 검색량은 실제 검색량이 아니라 채널별 검색 결과 수다.
- 감성어휘는 Jev(유료) 키가 있어야 한다.
이 차이가 필요한 연구면 연동을 다시 켠다.

## 설치

처음 설치하는 사람용 단계별 안내와 문제 해결은 [docs/SETUP.md](docs/SETUP.md) 에 있다.

```bash
uv sync
cp .env.example .env   # 키 채우기
uv run acrawl --help
uv sync --extra electra   # (선택) 감성분석 KoELECTRA 를 쓸 때만. torch 설치, 약 2GB
```

감성분석의 Jev 는 `TYPESAFE_API_KEY` 를 쓴다. 환경변수에 없으면 `~/.config/jev/typesafe.env` 에서 읽는다. 키는 서버에서만 쓰고 화면이나 로그에 내보내지 않는다.

## textom 트랙

기본으로 숨겨 둔다. `.env` 에 `ACRAWL_TEXTOM=1` 을 넣어야 `acrawl textom` 명령이 동작한다.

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

키 발급 (Serper 말고는 모두 무료 한도 안에서 쓴다):
- 네이버 검색 API: 네이버 클라우드 콘솔 → NAVER API HUB 이용 신청 → Application 등록(검색) → Client ID/Secret 을 `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET` 에.
  개발자센터(developers.naver.com) 키는 쓸 수 없다 (2026-07 신규 신청 중단, API HUB 로 이관).
- 카카오(다음) 검색 API: https://developers.kakao.com → REST API 키 → `KAKAO_REST_KEY`
- YouTube Data API v3: Google Cloud Console → API 키 → `YOUTUBE_API_KEY`
- KCI Open API (학술): KCI 포털(https://www.kci.go.kr) 회원가입·로그인 → HOME > KCI 데이터 제공 > OPEN API → [OPEN API 키신청] → 발급 키를 `KCI_API_KEY` 에.
  웹 서버는 시작할 때 `.env` 를 읽으므로 키를 넣은 뒤 서버를 다시 켠다. (문의: kciadmin@nrf.re.kr, 042-869-6674)
  발급을 기다리는 동안 `KCI_KEY_REQUESTED=신청일` 을 적어 두면 수집 화면의 학술(KCI) 탭에 '신청 중'으로 보인다.
  RISS 검색 API는 대학 같은 기관만 신청할 수 있어 TEXTOM의 학술(RISS) 자리에 KCI를 쓴다.
- Serper 검색 API (구글 웹문서·구글페이스북): https://serper.dev 가입 → Dashboard 의 API Key 복사 → `.env` 의 `SERPER_API_KEY` 에 넣고 서버를 다시 켠다.
  가입하면 무료 크레딧 2,500개를 한 번 준다. 요청 1회(결과 10건)에 크레딧 1개가 든다. 키는 요청 헤더로만 보내고 화면에는 남은 크레딧만 보인다.
- 구글 뉴스는 키가 필요 없다 (Google News RSS, 요청마다 약 100건).

키가 없는 소스는 경고만 내고 건너뛴다. `--limit` 을 안 주면 API 최대치까지 받는다.
구글 웹문서·구글페이스북을 고르면 수집 전에 쓸 Serper 크레딧 최대치를, 끝나면 남은 크레딧을 출력한다 (`--limit` 은 10건 단위로 올려 요청한다).

### API 한도

`src/academic_crawler/local/limits.py` 한 곳에 있는 값이다. 웹 화면 안내와 CLI 도움말도 이 값을 쓴다. 호출 한도는 각 서비스가 바꿀 수 있다.

| 채널 | 받는 건수 | 호출 한도 |
|---|---|---|
| 네이버 (웹문서·뉴스·블로그·카페·지식IN) | 채널마다 최근 1,000건 (요청 1회 100건) | NAVER API HUB 검색 API 를 합쳐 월 775,000회, 초당 50회 |
| 다음 (웹문서·티스토리·카페) | 검색어마다 다르고 보통 1,000건 미만 (요청 1회 50건) | API마다 하루 30,000회, 다음 검색 전체 하루 50,000회 |
| 다음 동영상 | 검색어마다 최대 450건 (요청 1회 30건) | 하루 30,000회 |
| YouTube | 검색 1회 50건, 수집단위가 없으면 최대 500건 (검색 10회) | 하루 검색 100회 |
| 구글 뉴스 (Google News RSS) | 요청마다 약 100건 (수집단위를 쓰면 기간마다) | 밝힌 한도 없음 |
| 구글 웹문서·구글페이스북 (Serper) | 키워드·기간마다 최대 100건 (요청 1회 10건 = 크레딧 1개) | 크레딧: 가입 때 무료 2,500개 |
| 학술 (KCI) | 단어마다 최대 1,000건 (요청 1회 100건) | 밝힌 하루 한도 없음 |

```bash
# 한 번에
acrawl local run -k 사과 --source naver:blog,naver:news,daum:blog,youtube --limit 300 \
    --start 2026-07-01 --end 2026-10-01 -o out/사과.xlsx

# 단계별
acrawl local collect -k 사과 --source naver:blog --limit 300 --full-text -o data/raw.jsonl
# 여러 단어를 한 번에, 연산자, 수집단위(월마다 따로 요청)
acrawl local collect -k "디지털 웰빙" -k '"디지털 디톡스" -광고' --source naver:news,google:news \
    --start 2026-01-01 --end 2026-06-30 --unit M -o data/raw.jsonl
# 학술(KCI) 논문
acrawl local academic -k 디지털웰빙 --start-year 2020 --end-year 2026 -o data/academic.jsonl
acrawl local refine data/raw.jsonl --pos noun,verb --stopwords stop.txt --synonyms syn.txt -o data/tokens.jsonl
acrawl local analyze data/tokens.jsonl --kind freq,tfidf,ngram,matrix --top 50 -o out/results.xlsx

# 매트릭스·시계열
acrawl local analyze data/tokens.jsonl --kind matrix,edgelist,similarity --words 디지털,웰빙,스마트폰 --coef jaccard -o out/m.xlsx
acrawl local analyze data/tokens.jsonl --kind matrix2 --rows 디지털,웰빙 --cols 스마트폰,시간,건강 -o out/m2.xlsx
acrawl local analyze data/tokens.jsonl --kind series --unit M --words 디지털,웰빙 --trend -o out/series.xlsx

# 네트워크 분석 (단어를 안 주면 빈도 상위 --top 30)
acrawl local network data/tokens.jsonl --kind attr,centrality,concor,cluster --blocks 4 --method leiden -o out/net.xlsx
acrawl local network data/tokens.jsonl --kind ego,shortest --ego 디지털 --source 스마트폰 --target 건강 -o out/net2.xlsx

# 토픽 분석 · QAP
acrawl local topic data/tokens.jsonl --k 8 -o out/topic.xlsx          # LDA (--alpha --beta --iterations --words --random), LDAvis 는 out/topic_ldavis.html
acrawl local topic data/tokens.jsonl --perf 2-15 -o out/perf.xlsx     # 최적 토픽 성능 (토픽 수 범위, --words = 토픽 단어 수)
acrawl local qap corr out/m_2025.xlsx out/m_2026.xlsx --kind pearson --permutations 3000 -o out/qap.xlsx
acrawl local qap reg out/y.xlsx out/x1.xlsx out/x2.xlsx -o out/mrqap.xlsx   # 첫 파일 = 종속

# 감성분석 (Jev 는 실행 전에 예상 비용을 묻는다. -y 로 생략)
acrawl local senti doc data/tokens.jsonl --method jev -o out/senti.xlsx
acrawl local senti doc data/tokens.jsonl --method bayes --train labels.xlsx -o out/senti_nb.xlsx   # A열 문장·B열 감성 (머리글 없음) 또는 원문·감성 열
acrawl local senti doc data/tokens.jsonl --method electra --train labels.xlsx                     # uv sync --extra electra
acrawl local senti word data/tokens.jsonl --top 300 -o out/senti_words.xlsx

# 커스터마이징 시각화 → 단독 HTML (파일 형식은 웹의 예시파일과 같다. 설정은 웹 화면과 같은 키의 JSON)
acrawl local viz wordcloud words.xlsx -o out/cloud.html                                    # A열 단어, B열 빈도 (머리글 없음)
acrawl local viz bar words.xlsx --settings '{"dir": "horizontal", "sort": "asc"}' -o out/bar.html
acrawl local viz ego edges.xlsx --ego 디지털웰빙 -o out/ego.html                            # word1 · word2 · weight
```

데이터 전처리 옵션 (TEXTOM과 같은 항목):

```bash
acrawl dict add 웰빙 "디지털 웰빙" 디지털웰빙     # 사용자사전 그룹 '웰빙'에 추가 (그룹이 없으면 만든다)
acrawl dict add 웰빙 핸드폰 스마트폰
acrawl dict import 웰빙 사전.xlsx                 # A열 변경할단어, B열 수정단어
acrawl dict list | show 웰빙 | use 웰빙 핸드폰 --off | rm 웰빙 핸드폰 | export 웰빙 out.xlsx | delete 웰빙

acrawl local refine data/raw.jsonl --dict 웰빙 --columns title,content --dedup-col title \
    --spam-exclude 광고,대출 --spam-mode and -o data/tokens.jsonl
acrawl local refine data/raw.jsonl --no-morph       # 형태소 분석 선택안함 (띄어쓰기 단위)
acrawl local refine data/raw_en.jsonl --lang en     # 영문

# 키워드 정제 (바로편집)
acrawl local suggest data/tokens.jsonl --n 2        # 붙여 쓸 연속어 추천
acrawl local edit data/tokens.jsonl --change "스크린 타임=스크린타임" --remove 것 -o data/tokens_v2.jsonl
```

사용자사전은 `data/dict/<그룹>.tsv` 에 저장된다 (`ACRAWL_DICT_DIR` 로 바꿀 수 있음). 웹과 CLI가 같은 사전을 쓴다.

- 소스: `naver:{blog,news,cafe,kin,web}`, `daum:{blog,cafe,web,video}`, `google:{news,web,facebook}`, `youtube`
- `-k` 를 여러 번 주면 jsonl 하나에 모으고 문서마다 `keyword` 를 남긴다 (웹은 단어마다 수집리스트를 따로 만든다).
- 검색 API 는 제목+요약만 준다. `--full-text` 를 주면 원문 페이지 본문을 따로 받아온다 (느림).
- 네이버·카카오 API 는 기간 지정을 지원하지 않아 받은 결과를 날짜로 거른다. 네이버는 검색어당 최대 1,000건.
- 불용어 파일: 한 줄에 한 단어. 유의어 파일: `대표어,유의어1,유의어2`. 사용자 사전(`--user-words`): 한 줄에 한 단어.
- 결과 기준은 TEXTOM과 같다: 최소 단어 길이 1, 명사에 의존명사·수사·대명사 포함, 동사·형용사는 어간만.
  중복·스팸으로 빠진 문서는 빈 행(tokens [])으로 남고 분석에서만 빠진다. 예전처럼 두 글자부터 보려면 `--min-len 2`.

## Claude Code·Codex 에서 쓰기 (MCP)

`acrawl mcp` 는 stdio MCP 서버다. 에이전트가 acrawl 을 도구로 불러 수집·정제·분석한다.
도구는 웹 API 를 같은 프로세스 안에서 부른다. 그래서 검사 규칙과 결과가 웹 화면과 같고, 에이전트가 만든 데이터셋은 웹 화면 수집리스트·정제리스트에 바로 보인다.
웹 서버를 켜 둘 필요는 없다.

- Claude Code: 저장소의 `.mcp.json` 에 등록돼 있다. 저장소에서 처음 열 때 서버 사용을 승인한다.
- Codex: `codex mcp add acrawl -- uv --directory /path/to/academic-crawler run acrawl mcp`
- 작업 방법(도구 순서, 비용·한도 규칙, 승인 규칙)은 스킬 `.agents/skills/acrawl/SKILL.md` 에 있다.
  Codex 는 `.agents/skills/` 에서, Claude Code 는 같은 폴더를 가리키는 링크 `.claude/skills/acrawl` 에서 읽는다.
- `acrawl_status` 가 알려 주는 웹 화면 주소는 `http://127.0.0.1:3001` 이다 (`acrawl web` 의 기본 포트).

| 도구 | 하는 일 |
|---|---|
| `acrawl_status` | 채널별 키 유무, API 한도, Serper 남은 크레딧, 웹 화면 주소 |
| `acrawl_estimate` | 수집 전에 Serper 크레딧·YouTube 검색 횟수 계산 |
| `acrawl_collect` | 포털/채널 수집 → 작업 id (단어마다 데이터셋 하나) |
| `acrawl_collect_academic` | KCI(기본·키 필요) 또는 OpenAlex 학술 수집 → 작업 id |
| `acrawl_import_file` | 내 파일(txt·xlsx·csv, 빅카인즈 뉴스 엑셀, TEXTOM 정제데이터)을 데이터셋으로 |
| `acrawl_jobs` | 작업 상태와 결과 |
| `acrawl_datasets` | 수집리스트, 데이터셋 정보와 정제 버전 |
| `acrawl_docs` | 원문·정제 행을 쪽으로 나눠 보기 |
| `acrawl_refine` | 데이터 전처리 → 작업 id |
| `acrawl_tables` | 빈도·TF-IDF·N-gram·매트릭스·계수·시계열 표 |
| `acrawl_network` | 전체 속성·중심성·에고·최단경로·CONCOR·클러스터링 |
| `acrawl_topic` | LDA 토픽모델링·최적 토픽 수 → 작업 id |
| `acrawl_export` | 분석 표를 xlsx 로 저장하고 경로를 돌려준다 (기본 `out/exports/`) |
| `acrawl_search`, `acrawl_searches`, `acrawl_import_subtitles` | 로컬 LSA·TF-IDF 탐색, 고정 검색 이력, 자막 미리보기·가져오기 |
| `acrawl_models`, `acrawl_setup_model`, `acrawl_embedding_search` | 모델 상태·명시적 준비, 고정 E5 로컬 검색 작업 |
| `acrawl_media`, `acrawl_import_media`, `acrawl_download_media` | 미디어 조회·로컬 업로드·공개 직접 파일 다운로드 |
| `acrawl_transcribe_media`, `acrawl_media_frames` | 로컬 Whisper 전사·프레임 OCR 작업 |
| `acrawl_answers`, `acrawl_prepare_answer` | 고정 답변 조회·외부 호출 없는 준비; 생성·검증은 웹·CLI 별도 승인 |
| `acrawl_textom_list`, `acrawl_textom_results` | (`ACRAWL_TEXTOM=1` 일 때만) TEXTOM 계정의 수집·정제리스트와 분석 결과 읽기 |
| `acrawl_textom_import` | (`ACRAWL_TEXTOM=1` 일 때만) TEXTOM 정제 데이터를 로컬 수집리스트로 가져오기 (TEXTOM 용량을 쓰지 않음) |

결과는 짧게 돌려준다. 표는 앞 `top` 행과 전체 행 수(`total`)만, 문서는 쪽 단위로 온다.
수집·정제·토픽은 오래 걸리므로 작업 id 를 바로 돌려주고, 에이전트는 `acrawl_jobs` 로 결과를 기다린다.
stdio 서버(`acrawl mcp`)의 작업은 그 프로세스 안에서 돈다. 웹 화면의 '수집중' 행에는 보이지 않고, 끝난 데이터셋만 보인다.

도구 범위:
- TEXTOM 계정에 쓰는 일(수집 등록·전처리·매트릭스)은 계정 용량을 쓰므로 도구로 두지 않았다. 사용자가 확인하고 CLI(`acrawl textom ...`)로 실행한다.
- Jev 감성분석(유료)과 삭제는 도구로 두지 않았다. 웹 화면이나 CLI 에서 한다.
- 읽기 도구에는 MCP read-only 표시를, 바깥 서비스(검색 API, Serper, TEXTOM)를 부르는 도구에는 open-world 표시를 붙였다.
- `ACRAWL_WEB_OUT` 이 없으면 어느 폴더에서 켜도 저장소의 `out/web` 과 `data/dict` 를 쓴다 (저장소 루트에서 켠 `acrawl web` 과 같은 데이터).

### 다른 컴퓨터에서 쓰기 (HTTP)

`acrawl web` 이 켜져 있으면 같은 도구를 `/mcp/` 주소(Streamable HTTP)로도 쓴다. 웹 서버가 꺼져 있으면 연결되지 않는다.
접속 허용은 웹 화면과 같다(`--allow`, `ACRAWL_WEB_ALLOW`). `acrawl web` 은 켤 때 주소마다 `MCP:` 줄을 보여 준다. 주소는 `/mcp/` 로 적는다 (`/mcp` 는 `/mcp/` 로 넘긴다).
웹 화면과 MCP 는 IP 주소, `localhost`, `<컴퓨터 이름>.local` 로만 접속한다. 다른 이름(도메인)으로 오는 요청은 DNS 리바인딩을 막으려고 403 으로 거절한다.

```bash
uv run acrawl web --allow 192.168.1.0/24                              # 서버 컴퓨터 (예: 192.168.1.28, 포트 3001)
claude mcp add --transport http acrawl http://192.168.1.28:3001/mcp/  # 다른 컴퓨터의 Claude Code
codex mcp add acrawl --url http://192.168.1.28:3001/mcp/              # 다른 컴퓨터의 Codex
```

HTTP 로 연결하면 stdio 와 이렇게 다르다.
- `acrawl_status` 의 `web_ui` 와 토픽 결과의 LDAvis 주소는 접속한 서버 주소(`http://192.168.1.28:3001`)다.
- `acrawl_import_file` 은 오류를 돌려준다. 경로는 내 컴퓨터가 아니라 서버 컴퓨터의 파일을 가리키기 때문이다. 내 파일은 웹 화면 데이터 수집의 보유데이터 탭에서 올린다.
- `acrawl_export` 는 서버에 파일을 쓰지 않고 내려받는 주소(`url`)를 돌려준다. `path` 를 주면 오류다.
- 작업은 웹 서버 안에서 돈다. 그래서 웹 화면 수집리스트에 '수집중' 행으로 보인다.
- 세션 없이(stateless) 돌아서 오래 쉬어도, 웹 서버를 다시 켜도 다시 연결할 필요가 없다. 웹 서버가 꺼져 있는 동안만 쓸 수 없다.

## 웹 서버 상시 실행 (macOS launchd)

다른 컴퓨터에서 웹 화면과 MCP(`/mcp/`)를 계속 쓰려면 `acrawl web` 을 launchd 에 등록한다. 로그인하면 켜지고, 꺼지면 10초 뒤 다시 켜진다.

저장소가 외장 볼륨(`/Volumes/...`)에 있으면 launchd 로 띄운 프로세스는 그 볼륨을 읽지 못한다. 두 가지를 맞춘다.
- 서버를 돌리는 Python 에 전체 디스크 접근 권한을 준다: 시스템 설정 → 개인정보 보호 및 보안 → 전체 디스크 접근 권한 → `+` →
  `.venv/bin/python3` 가 가리키는 실제 파일 (`readlink -f .venv/bin/python3`, 예 `~/.local/share/uv/python/cpython-3.14.3-macos-aarch64-none/bin/python3.14`).
  이 Python 으로 도는 다른 프로그램도 같은 권한을 갖는다.
- launchd 자신은 그 볼륨의 폴더로 이동하거나 로그 파일을 열지 못한다. 그래서 작업 폴더 이동은 Python 안에서 하고 로그는 홈 폴더에 쓴다.

`~/Library/LaunchAgents/com.acrawl.web.plist` (`<저장소>` 는 저장소 절대 경로, `<홈>` 은 홈 폴더):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.acrawl.web</string>
  <key>ProgramArguments</key>
  <array>
    <string><저장소>/.venv/bin/python3</string>
    <string>-c</string>
    <string>import os, sys; os.chdir("<저장소>"); sys.argv = ["acrawl", "web", "--port", "3001", "--no-open"]; from academic_crawler.cli import app; app()</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PYTHONUNBUFFERED</key><string>1</string>
    <key>PATH</key><string>/opt/homebrew/bin:<홈>/.local/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>10</integer>
  <key>StandardOutPath</key><string><홈>/Library/Logs/acrawl-web.log</string>
  <key>StandardErrorPath</key><string><홈>/Library/Logs/acrawl-web.log</string>
</dict>
</plist>
```

```bash
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.acrawl.web.plist   # 등록하고 켜기
launchctl kickstart -k gui/$(id -u)/com.acrawl.web                           # 다시 켜기 (코드를 고친 뒤)
launchctl bootout gui/$(id -u)/com.acrawl.web                                # 끄기 (plist 를 지우면 다음 로그인에도 안 켜진다)
tail -f ~/Library/Logs/acrawl-web.log                                        # 로그 (켜질 때 접속 주소가 찍힌다)
```

- 외장 볼륨에서 처음 켤 때는 파일을 읽는 데 1~2분 걸린다 (그 뒤 다시 켜기는 20초 안팎).
- launchd는 셸의 `PATH`를 읽지 않는다. 위 실행 경로에 Homebrew·사용자 CLI 경로를 넣어 FFmpeg·Tesseract·Codex·Claude를 찾게 한다. 실제 설치 위치가 다르면 그 경로를 사용한다. plist를 바꾸면 `bootout`으로 내린 뒤 `bootstrap`으로 다시 등록한다. 이전 서비스 종료 직후 `bootstrap`이 코드 5로 실패하면 종료를 확인하고 다시 등록한다.
- launchd 로 켜 둔 동안에는 같은 포트로 `acrawl web` 을 하나 더 켜지 않는다.
- Mac 이 잠자기에 들어가면 그동안은 접속되지 않는다.

## 개발

```bash
PYTHON_DOTENV_DISABLED=1 uv run pytest -q
```

외부 요청·사전 학습 모델 실행 없이 기본 평가 명령을 실행할 수 있다. 관련성 평가는 작은 합성 자료의 TF-IDF·LSA 기준선이며 나머지 명령은 실행 옵션이 없으면 `not_run`을 반환한다.

```bash
PYTHON_DOTENV_DISABLED=1 uv run python scripts/evaluate_discovery.py
PYTHON_DOTENV_DISABLED=1 uv run python scripts/check_public_sources.py
PYTHON_DOTENV_DISABLED=1 uv run python scripts/validate_local_ai.py
```

아래 옵션은 실제 작업을 수행한다. 공개 관련성 자료는 고정 리비전·해시의 Parquet 네 파일, 합계 7,690,688바이트만 받는다. 한국어 첫 3질의의 공개 후보 100개씩을 비교하며 전체 코퍼스 검색 품질은 아니다. E5·Whisper·OCR 모델은 앞서 명시적으로 준비해야 하고 검증 중 자동 다운로드하지 않는다. 음성·영상 검증은 공개 파일의 해시·라이선스·정답이 기록된 별도 `manifest.json`과 파일이 필요하다.

```bash
# 공개 후보 관련성 + 이미 준비한 E5; pyarrow는 이 실행에만 추가
PYTHON_DOTENV_DISABLED=1 uv run --extra research-ai --with pyarrow python scripts/evaluate_discovery.py --download-public --run-local > relevance.json
# Google News RSS 1회 + 키 없는 OpenAlex 1회, 결과 최대 3건씩
PYTHON_DOTENV_DISABLED=1 uv run python scripts/check_public_sources.py --run-live > public-sources.json
# 준비한 공개·합성 검증 파일로 로컬 E5·ASR·OCR 실행
PYTHON_DOTENV_DISABLED=1 uv run --extra research-ai python scripts/validate_local_ai.py --run-local --assets PATH/manifest.json > local-ai.json
```

관련성·부하·실제 브라우저·공개 예제의 측정 범위와 한계는 [검증 기록](docs/validation-2026-10-25.md), 기능별 상태는 [로드맵](docs/roadmap-status.md)에 있다. 평가 결과의 `not_run`·오류·빈 수집은 성공과 구별한다.

TEXTOM 내부 API 는 비공개라 예고 없이 바뀔 수 있다. 엔드포인트는 `src/academic_crawler/textom/client.py` 한 곳에 있다.
개인 계정·저빈도 사용을 전제로 한다.

## 연구 확장: 댓글·리뷰·속성별 감성과 근거

기존 분석 흐름에 다음 기능을 추가했다. 새 분석도 기존 수집리스트와 정제 버전을 사용한다.

- **YouTube 댓글**: 수집리스트에서 기존 YouTube 영상을 선택해 댓글을 별도 데이터셋으로 모은다. 기본 10개 영상·영상당 100개 댓글·API 요청 100회, 답글은 선택 사항이다. 댓글·답글을 합친 상한과 호출 예산을 지키고, 댓글 비활성화·할당량 소진·상한 도달은 영상별 상태로 남긴다. API가 끝난 경우와 상한 때문에 멈춘 경우를 구분한다.
- **열 매핑 가져오기**: 리뷰·커뮤니티 CSV/XLSX에서 본문·날짜·URL·원본 ID·부모 ID·평점·평점 척도를 지정한다. 전체 행을 검증한 미리보기에 오류가 없을 때 가져온다. 평점 척도는 자동 추정하지 않는다. 기존 TEXTOM·빅카인즈·위치 기반 업로드는 그대로 쓴다.
- **속성별 감성**: 이름·설명으로 기준을 최대 10개 정의하거나, 마스킹된 표본에서 자동 제안을 받는다. 제안은 확정 전까지 분석 기준으로 사용하지 않는다. 원문 문장마다 여러 속성의 긍정·중립·부정·혼합·언급 없음을 판정한다. 속성별 비율의 분모는 그 속성을 언급한 고유 문서 수이며, 같은 속성의 긍정·부정이 함께 있으면 혼합이다.
- **외부 전송 확인**: 이메일·전화번호·명백한 비밀값을 가린 문장과 기준을 먼저 확인한다. 자동 마스킹에는 누락이 있을 수 있어 추가 가림이 가능하다. 비용과 전송 내용의 해시를 승인해야 실제 호출한다. 자동 제안은 Codex(OpenAI) CLI 크레딧, Codex 실패 때는 Claude(Anthropic) CLI의 별도 유료 크레딧이 들고, Jev는 입력 토큰 과금이다. 개발·자동 테스트에서는 실제 호출하지 않는다.
- **근거와 실행 기록**: 단어·토픽·속성 결과에서 원문과 출처로 이동한다. 실행에는 원문·정제 설정·사전·분류 기준·자동 결과·사용자 수정 이력이 남는다. 정제 버전을 바꿔도 당시 스냅샷으로 조회하며 현재 버전과 다르면 표시한다. 데이터셋 삭제 시 연구 기록도 삭제된다.
- **연구 패키지**: JSON/XLSX/ZIP으로 내려받는다. ZIP에는 원문 스냅샷과 결과, 설정, 해시 목록이 포함된다. 외부 모델의 재실행 결과가 동일하다고 보장하지 않으며, 과거에 미기록된 정보는 복원하지 않는다.

댓글·리뷰는 같은 내용을 쓴 서로 다른 응답을 구분해야 한다. 이 자료들의 첫 정제 화면에서는 중복제거를 꺼두며, 필요하면 연구자가 직접 켠다.

CLI는 웹과 같은 저장소/API를 쓴다.

```bash
uv run acrawl research comments DATASET_ID --estimate-only
uv run acrawl research comments DATASET_ID --per-video 100 --request-budget 100
uv run acrawl research import reviews.csv mapping.json --preset review
uv run acrawl research prepare DATASET_ID --version 1 --taxonomy taxonomy.json
uv run acrawl research suggest DATASET_ID --version 1
uv run acrawl research run DATASET_ID RUN_ID
uv run acrawl research list DATASET_ID
uv run acrawl research show DATASET_ID RUN_ID
uv run acrawl research export DATASET_ID RUN_ID research.zip
```

`taxonomy.json` 예: `[{"name":"가격","description":"가격 수준·부담·가성비에 대한 평가"}]`.
`mapping.json` 예: `{"content":"리뷰본문","rating":"별점","rating_scale":"평점척도","platform_id":"리뷰ID"}`.
`prepare`와 `suggest`는 전송 미리보기를 저장할 뿐 외부 모델을 호출하지 않는다. `run`이 마스킹 문장·기준·견적을 보여주고 실행을 확인한다. 검토한 해시를 명시할 때만 `--approve-hash HASH`로 확인을 대신할 수 있다.

MCP에는 `acrawl_comment_estimate`, `acrawl_collect_comments`, `acrawl_research`, `acrawl_evidence`, `acrawl_research_export`를 추가했다. 기존 도구와 기본 인자는 유지한다. 유료 속성분석 실행은 MCP에 노출하지 않는다. HTTP MCP에서는 연구 패키지를 URL로 받으며 서버가 실행 중이어야 한다.

로컬 LSA·TF-IDF·E5 임베딩 탐색과 자막 파일 가져오기는 아래 **문서·자막 탐색**에서 제공한다. OpenAlex·학술 관계와 자동 모니터링도 아래 기능으로 추가했다.

생성 백엔드는 Codex(OpenAI) → Claude(Anthropic) 순서다(GitHub Copilot·xAI Grok은 쓰지 않는다). Codex가 실패할 때만 같은 원문이 Claude로 간다. 외부 전송용 subprocess에는 저장소·도구 사용 권한을 주지 않으며, 인증 파일을 복사하지 않는다. 작업은 stdin으로 전달한다. 서버를 돌리는 계정에서 Codex 로그인이 되어 있어야 하며, 로그인이 없으면 `authentication` 오류로 기록된다. Claude는 빈 임시 HOME에서 실행되어 키체인 로그인을 보지 못하므로, 서버 환경에 `CLAUDE_CODE_OAUTH_TOKEN`(`claude setup-token`으로 발급) 또는 `ANTHROPIC_API_KEY`가 있어야 한다. 각 CLI에는 자기 회사의 인증 변수만 넘긴다. Claude는 `--tools "" --setting-sources "" --strict-mcp-config`로 실행하고, 인증 없이 먼저 띄워 도구 목록(`StructuredOutput`만 허용)·MCP·스킬·명령이 비어 있음을 확인한 뒤 `claude auth status`로 로그인을 확인하고 나서야 원문을 보낸다. 두 CLI 모두 빈 도구 목록을 증명하지 못하면 실행하지 않고 `tools_not_disabled`로 표시한다. 이 경우 속성 기준은 직접 입력할 수 있다.

## 문서·자막 탐색: 로컬 유사도와 시간 구간

수집 메뉴의 **문서·자막 탐색**에서 저장한 데이터셋 1~5개와 각각의 수집 원문 또는 정제 버전을 고른다. 수집리스트의 같은 이름 버튼은 데이터셋만 미리 선택하며, **선택 자료 탐색**을 누를 때 계산한다. 검색은 로컬에서 실행한다. E5는 선택적 실행 환경과 모델을 먼저 준비해야 하며, 검색 중 모델을 자동 다운로드하지 않는다. 기존 LSA·TF-IDF에는 모델 준비가 필요 없다.

- **방식과 해석**: LSA는 선택 자료의 문자 표현에서 연관성을 배우고, TF-IDF는 표현 유사도를 비교한다. 사전 학습한 언어 모델이 아니므로 일반적인 동의어·다국어 검색을 보장하지 않는다. 코사인 점수는 선택 자료 안의 상대적 유사도이며 신뢰도·사실 판정이 아니다. 자료나 검색어가 다르면 점수를 직접 비교하지 않는다. 작은 자료에서 LSA 성분을 2개 이상 만들 수 없으면 TF-IDF로 전환하고 이유를 표시한다. 어휘에 없는 검색어 또는 양의 유사도가 없는 경우 빈 결과를 반환한다.
- **입력과 고정 한도**: 검색어는 앞뒤 공백을 뺀 1~500자, 결과는 1~100건(기본 20건)이다. 검색에 포함되는 문서 최대 5,000개·검색 문자열 최대 5,000,000자이며, 초과하면 일부만 뽑지 않고 오류를 돌려준다. 원문은 제목·본문·영문 초록을 사용한다. 정제 버전은 저장한 토큰 문자열로 검색하고 빈 토큰 행은 제외한다. LSA·TF-IDF는 검색어도 같은 문자 벡터화로 비교하며 형태소 분석을 다시 하지 않는다. 문자 TF-IDF 설정은 `char_wb`, 2~4그램, `max_features=20000`, `sublinear_tf=True`다. 선택 어휘 밖의 표현은 찾지 못할 수 있다. LSA 성분 수는 `min(64, max(2, 문서수//5), 문서수-1, 어휘수-1)`, 난수 시드는 0이다.
- **근거와 보존**: 결과마다 당시 제목·원문·원래 URL·현재 소유 데이터셋/문서 번호/정제 버전·상속 원문 참조를 보여준다. 완료한 탐색은 선택 자료와 메타데이터, 계산 설정·라이브러리 버전, 검색어, 입력/자료 해시와 결과를 웹 데이터 경로의 `searches/<id>.json`에 고정 저장한다. 최근 50건 목록·기록 조회·JSON 다운로드는 재검색하지 않는다. 원본 수정·삭제와 서버 재시작 뒤에도 저장된 근거는 남으며, 현재 자료가 달라졌거나 없어지면 `stale`로 표시한다. HTTP 조회에서는 전체 자료 스냅샷을 생략하고 순위 결과의 원문은 제공하며, JSON 내보내기에는 전체 스냅샷이 포함된다. 실행 가능한 pickle/joblib 인덱스는 저장하지 않는다. 새 검색의 근거 원문은 별도로 복사하며 기록은 자동 삭제하지 않는다. 반복 계산·기록 목록의 캐시 동작은 아래 설명을 따른다.
- **자막 가져오기**: UTF-8 SRT·WebVTT(`.srt`·`.vtt`, BOM 허용), 최대 2MiB·5,000개 구간을 전체 검증한 뒤 첫 20개 구간의 시간·원문을 미리 본다. 이름과 선택적인 HTTP(S) 미디어 참조 URL을 입력해 별도 로컬 데이터셋으로 만든다. WebVTT의 헤더·선택적 구간 ID/설정·NOTE/STYLE/REGION 블록을 지원하며 표시용 블록은 검색에서 제외한다. 완전한 자막 재생 엔진은 아니다. 잘못된 시간·본문 누락·종료가 시작 이하인 구간·지원하지 않는 인코딩은 조용히 버리지 않고 거절한다. 반복 문구·겹치는 시간·파일 순서·0초 시작을 유지한다.
- **시간 메타데이터**: 자막 문서는 `kind=transcript`, `source=media:subtitle`, 원래 `cue_id`, `start_ms`/`end_ms`를 가진다. 파일 SHA256과 순번으로 안정적인 ID를 만들고, 파일명·해시는 데이터셋 정보에 남긴다. 지정한 이름/URL은 `parent_title`/`parent_url`과 참조 URL로 보관한다. 날짜·화자는 추정하지 않는다. 정제·내보내기에도 시간과 원문 참조를 유지하고 첫 정제는 중복제거를 꺼 둔다. 가져온 뒤 기존 수집리스트·정제·연구 도구를 쓴다. URL을 재생·삽입하거나 미디어를 내려받지 않는다.

```bash
uv run acrawl discovery search DATASET_A DATASET_B --query "디지털 웰빙" --mode lsa
uv run acrawl discovery search DATASET_ID --version 1 --query "시간 관리" --mode tfidf -o search.json
uv run acrawl discovery history
uv run acrawl discovery show SEARCH_ID
uv run acrawl discovery export SEARCH_ID search.json
uv run acrawl discovery subtitles captions.vtt --preview-only
uv run acrawl discovery subtitles captions.srt --name "강의 자막" --media-url "https://example.org/lecture"
```

MCP는 `acrawl_search(selections=[{"dataset":"DATASET_ID","version":null}], query="디지털 웰빙", mode="lsa", limit=20)`로 로컬 탐색을 실행·저장한다. 기록 저장 작업이므로 쓰기 도구다. `acrawl_searches()`는 최근 기록, `acrawl_searches(search_id="SEARCH_ID")`는 저장된 결과를 읽는 도구다. `acrawl_import_subtitles(path="/absolute/path/captions.vtt", name="강의 자막", media_url="https://example.org/lecture", preview_only=true)`로 미리보고, `preview_only=false`로 별도 데이터셋을 만든다. 로컬 경로 가져오기는 stdio MCP에서만 지원한다. HTTP MCP에서는 웹 자막 패널에 파일을 올린다. 기존 MCP 도구의 인자·기본값은 유지한다.

**E5 다국어 검색**은 `intfloat/multilingual-e5-small`의 고정 리비전 `614241f622f53c4eeff9890bdc4f31cfecc418b3`을 CPU에서 실행한다. 문서 원문은 외부 추론 서비스로 보내지 않는다. `query:`/`passage:` 접두사, 마스킹 평균 풀링과 L2 정규화를 사용한다. 긴 문서는 384토큰·64토큰 겹침으로 나누고 문서별 최상위 구간을 보여준다. 최대 20,000구간이며 전체 비어 있지 않은 검색 문자열의 범위와 정확한 원문 위치를 기록한다. 점수는 유사도이며 신뢰도가 아니다.

모델 파일 준비는 공개 저장소에서 약 493MB를 받는 명시적 작업이다. 선택적 실행 환경은 `uv sync --extra research-ai`로 설치한다. 웹의 모델 준비 버튼, `acrawl discovery setup-model e5`, MCP `acrawl_setup_model(key="e5")`를 사용할 수 있다. 준비한 모델은 이후 오프라인으로 읽는다. `acrawl_models`는 다운로드 없이 로컬 상태를 조회하고, `acrawl_embedding_search`는 작업 ID를 반환하며 `acrawl_jobs`로 결과를 확인한다.

```bash
uv sync --extra research-ai
# 별도 터미널에서 실행 중인 웹 서버가 장시간 작업을 맡는다.
uv run acrawl web
uv run acrawl discovery models e5
uv run acrawl discovery setup-model e5 --server http://127.0.0.1:3001
uv run acrawl discovery search DATASET_ID --query "전기차 충전 기술" --mode embedding -o search.json
uv run acrawl discovery job JOB_ID --server http://127.0.0.1:3001
```

임베딩 검색·모델 준비 CLI는 실행 중인 웹 서버에 작업을 제출한다. `--server` 기본값은 `http://127.0.0.1:3001`이다. 대기가 30분을 넘으면 CLI가 종료되며 같은 서버에서 작업 ID를 조회할 수 있다. 서버 재시작은 진행 중 메모리 작업을 복원하지 않지만 완료한 검색 근거는 보존한다. 기존 LSA·TF-IDF CLI는 서버 없이도 실행한다.

반복 LSA·TF-IDF 검색은 실제 검색 문자열·순서·설정이 같은 최근 두 자료의 프로세스 내 인덱스를 재사용한다. E5 문서 벡터는 실제 텍스트·모델·설정 해시로 구분한 숫자 배열과 JSON으로 `cache/embeddings`에 저장한다. 문서 ID·검색 근거는 벡터 캐시에 넣지 않는다. 기록 목록은 파일 크기·수정 시각을 확인한 요약 사이드카를 읽고, 없거나 손상된 요약은 원본에서 복구한다. 고정 검색 JSON·원문 스냅샷은 변경하지 않는다. 모델·벡터 캐시·검색 기록은 자동 삭제하지 않아 디스크 사용량이 늘어난다.

## 미디어 전사·프레임 OCR

웹 **미디어 전사·프레임 OCR**에서 음성·영상 파일을 올리거나 공개 HTTP(S) 직접 파일 주소를 내려받는다. 최대 250MiB·30분이며 MP4/MOV/MKV/WebM/WAV/FLAC/MP3/OGG/AAC 계열을 지원한다. 업로드는 파일 1개·이름 필드 1개이며, multipart 파싱 전부터 실제 수신 본문을 250MiB+16KiB로 제한하고 파일 자체도 250MiB를 검사한다. 다운로드는 각 리디렉션의 공개 IP를 검증하고 최대 120초로 제한한다. 로그인·쿠키·사이트 전용 추출은 제공하지 않는다. 가져오기와 음성 전사·프레임 OCR은 각각 직접 실행하며 자동 처리하지 않는다.

서버에 FFmpeg·ffprobe·Tesseract 5가 필요하다. macOS에서는 `brew install ffmpeg tesseract`로 설치한다. 음성 인식 실행 환경은 `uv sync --extra research-ai`로 설치하고, 웹 모델 준비 버튼 또는 `acrawl discovery setup-model whisper`/`ocr`로 알려진 파일만 준비한다. Whisper 모델은 약 1.65GB, 한국어·영어 OCR 파일은 합계 5,790,503바이트다. 준비는 네트워크에 따라 오래 걸릴 수 있으며 추론 중에는 모델을 다운로드하지 않는다.

- **음성 전사**: 고정 Whisper large-v3-turbo 리비전을 CPU int8·4스레드·VAD로 실행한다. 언어는 자동·한국어·영어 중 선택한다. 첫 오디오 스트림을 제한된 FFmpeg 변환으로 mono 16kHz PCM으로 만들고 실제 길이·완전성을 검사한다. 변환 길이가 프로브와 1초 넘게 다르거나 변환 파일이 크기 상한에 닿으면 거절하며 자동으로 앞부분만 읽지 않는다. 최대 5,000구간·전체 1,000,000자다. 화자는 추정하지 않고 오인식 가능성을 표시한다.
- **프레임 OCR**: 기본 10개·최대 30개 시점을 균등하게 뽑고 긴 변 1280px 이하로 저장한다. 고정 Tesseract 한국어·영어 fast 모델로 글자와 단어 상자·엔진 점수를 기록한다. 시점은 0초를 포함하고 끝 시점은 제외한다. 엔진 점수는 정확성 확률이 아니며 프레임 사이의 사건이나 인물·사물 정체를 추정하지 않는다.
- **근거와 연결**: 전사문은 시간 구간, OCR은 프레임 번호·시간·이미지 해시와 함께 일반 데이터셋으로 만든다. 첫 정제에서는 중복제거를 꺼 반복 구간·프레임을 유지한다. 빈 인식 결과는 데이터셋을 만들지 않으며, 빈 OCR 프레임도 실행 기록에는 남는다. 원본·실행 설정·모델 리비전·전사문·프레임은 `media/<id>/`에 보존하고 고정 JSON으로 내보낸다. 원래 데이터셋을 삭제해도 실행 근거는 남는다.

```bash
# 실행 중인 acrawl web 서버에 제출한다. --server 기본값: http://127.0.0.1:3001
uv run acrawl media upload lecture.mp4 --name "강의"
uv run acrawl media download https://example.org/public-audio.mp3
uv run acrawl media transcribe MEDIA_ID --language ko
uv run acrawl media frames MEDIA_ID --max-frames 10
uv run acrawl media run MEDIA_ID RUN_ID
uv run acrawl media export MEDIA_ID RUN_ID media-result.json
```

MCP는 `acrawl_media`로 목록·실행을 읽고, `acrawl_import_media`(stdio 로컬 파일만), `acrawl_download_media`, `acrawl_transcribe_media`, `acrawl_media_frames`로 작업을 만든다. 작업 ID는 `acrawl_jobs`로 확인한다. HTTP MCP는 서버 경로를 읽지 않으므로 웹에서 업로드한다. 전체 출처 URL은 해당 문서·실행 근거·내보내기에 보존하며 일반 미디어·데이터셋 목록에는 넣지 않는다. 인식 근거는 데이터셋 공개 전에 보관하고, 뒤의 저장이 실패해도 오류 상태에서 이미 보관한 근거·프레임과 생성된 데이터셋 연결을 조회한다. 오류를 복구하려고 다시 인식하거나 공개된 데이터셋을 삭제하지 않는다. 중단된 작업은 자동 재개·재시도하지 않는다. 원본·모델·프레임·기록은 자동 삭제하지 않아 디스크 사용량이 늘어난다.

## 근거 기반 답변

웹 **근거 기반 답변**은 저장한 검색 결과에서 선택한 근거로 초안을 만든다. 검색 결과의 **이 검색으로 근거 기반 답변 준비** 링크는 검색만 미리 선택하며 외부 호출을 실행하지 않는다. 원문·검색 순위·모델·구간·설정은 답변 기록에 복사되어 원래 검색이나 데이터셋을 지워도 남는다.

질문과 최대 10개 근거를 자동·추가 마스킹하고 실제 전송 내용·SHA-256·요청 상한을 먼저 보여준다. 각 근거는 최대 2,000자, 전체는 20,000자이며 표시한 범위만 사용한다. 마스킹은 전체 검색 문자열에 적용한 뒤 발췌해 경계 밖 개인정보 패턴도 반영한다. 추가 편집은 같은 길이의 `█` 치환만 허용한다. 원문은 로컬 기록에 보관되므로 내보내기에는 원문도 포함된다.

실행은 두 번 나뉜다. 첫 승인으로 도구가 비활성화된 Codex→Claude 경로가 **검증 전 초안**을 만든다. 인용은 알려진 근거의 정확한 문자열인지 검사한다. 이후 생성된 주장·인용으로 만든 **별도 검증 payload와 새 해시**를 보여주고, 두 번째 승인에서 Jev 요청·USD 상한을 확인한다. Jev 실패 때만 남은 요청 안에서 CLI 대체 모델을 사용한다. 초안 생성은 최대 2회, 검증은 최대 3회 요청이며 상한을 1회로 지정해 폴백을 제한할 수 있다. USD 견적은 Jev만 포함하고 Codex 크레딧·Claude 유료 크레딧 사용은 별도다.

각 주장·인용의 지원·모순·근거 부족, 신뢰도, 검토 필요, 누락·부분 실패와 실제 사용량을 저장한다. 모든 인용이 Jev의 지원 확률·신뢰도 0.8 이상일 때만 `supported`이며, 대체 모델 판정은 항상 검토 대상으로 남는다. 판정 완료는 사실 보장이 아니다. 실패·중단을 자동 재시도하지 않으며 다시 실행하려면 새 답변을 준비한다.

```bash
# 실행 중인 acrawl web 서버 사용; --server 기본값 http://127.0.0.1:3001
uv run acrawl answers prepare SEARCH_ID --question "수집한 자료가 뒷받침하는 내용은?" --rank 1 --mask-term "비공개 단어"
uv run acrawl answers show ANSWER_ID
# 각 명령은 정확한 payload를 표시한 뒤 해당 단계의 실행을 확인한다.
uv run acrawl answers generate ANSWER_ID --input-hash GENERATION_SHA256 --request-budget 1
uv run acrawl answers verify ANSWER_ID --input-hash VERIFICATION_SHA256 --request-budget 1 --max-usd PREVIEW_USD
uv run acrawl answers export ANSWER_ID answer.json
```

MCP는 `acrawl_prepare_answer(search_id, question, ranks?, mask_terms?, masked_overrides?)`로 외부 호출 없이 준비하고, `acrawl_answers(answer_id?)`로 보관 기록을 읽는다. 생성·검증 실행 MCP 도구는 제공하지 않으며 웹·CLI에서 각 전송 내용을 승인한다. 완료한 기록은 서버 재시작 뒤에도 조회·내보내기할 수 있고 자동 삭제하지 않는다.

## 학술 확장: OpenAlex·DOI·인용·공저자

웹의 **데이터 수집 → 학술(KCI·OpenAlex)**에서 제공처를 고른다. 기본값은 기존 KCI이며 키·검색 방식은 유지한다. OpenAlex는 제목·초록·전문 색인·키워드를 검색하고, 제목·제공되는 초록·학술 메타데이터를 저장한다. 전문 PDF를 내려받지는 않는다. 초록이 없으면 빈 값으로 남는다.

- **범위와 사용량**: 단어별 최대 1,000건, 요청당 100건, 검색어 최대 5개다. OpenAlex 검색은 호출당 $0.001의 사용량이며, 실행 전에 요청·USD 상한을 보여준다. 기본은 키를 보내지 않는 익명 검색이다. 익명 예산 또는 호출 한도에 걸리면 중단한다. 계정 키는 `OPENALEX_API_KEY`를 설정하고 **계정 키 사용**을 직접 선택했을 때만 사용한다. 계정 무료 일일 예산을 소진하면 보유 선불 잔액이 차감될 수 있어 별도로 확인한다. 가입·충전·자동 결제 설정은 하지 않는다. 한도·가격 확인일: 2026-10-25. [인증·한도](https://help.openalex.org/api/authentication/), [호출별 사용량](https://help.openalex.org/access/example-costs/), [기본 페이지 방식](https://help.openalex.org/api/paging/).
- **부분 수집 기록**: 검색 결과 수, 저장 수, 실제 요청 수, 수집 시점과 범위, 중단 사유를 남긴다. 상한·429·오류로 중단한 자료는 수집리스트에 ‘일부 수집’으로 표시한다. 0건이면 데이터셋을 만들지 않고 작업 결과에 이유를 남긴다. 자동 재시도나 참고문헌 연쇄 수집은 하지 않는다.
- **학술 관계·비교**: 학술 수집리스트에서 열고 데이터셋을 1~5개 선택한다. 정규화한 DOI 또는 OpenAlex ID로 중복 후보를 묶어 원문을 대조한다. 원본 행을 삭제하거나 기존 분석의 중복제거 규칙을 바꾸지 않는다. 같은 제목·저자 이름만으로 동일 자료나 인물로 합치지 않는다.
- **인용과 참여 관계**: 인용 화살표는 인용한 자료에서 인용된 자료로 향하며, 선택한 자료 사이만 연결한다. 미수집 참고문헌 수를 별도로 표시한다. 공저자·기관은 안정적인 OpenAlex ID가 있는 경우에만 연결하고, 가중치는 함께 참여한 고유 자료 수다. 화면은 노드 100개·연결 500개까지 제공한다. 공저자·기관 연결 수는 표시 대상으로 고른 노드 사이의 수이며, 생략한 노드 간 쌍은 계산하지 않는다. 그림은 이 중 노드 24개·연결 60개까지 보여준다.
- **비교 해석**: KCI와 OpenAlex는 수집 출처의 차이다. OpenAlex에는 한국 논문도 있으므로 국내·해외 집단으로 해석하지 않는다. 출처·연도·언어별 자료 수와 DOI·초록·저자·인용정보의 제공 여부를 비교한다. 인용수 미제공은 0회와 구별한다. 같은 논문이 여러 출처에 있으면 각 출처 통계에 포함된다. 출처마다 내용이 다르면 관계는 합집합, 피인용수는 관측 최댓값이다. OpenAlex 목록 응답은 저자가 100명을 넘는 논문에서 일부만 제공할 수 있으므로 전수 공저 관계가 아니다. [학술 메타데이터](https://help.openalex.org/data/works/attributes/), [저자 제공 범위](https://help.openalex.org/data/authorships/).
- **근거·내보내기**: 중복·관계의 근거에서 원문과 원래 데이터셋·문서 번호를 확인한다. JSON/XLSX에는 원문 기록, 관계 표, 비교 결과, 입력 해시와 계산 방법이 포함된다. XLSX의 긴 셀은 표시 표에서 줄일 수 있으며 `snapshot` 시트의 `json` 값에서 `json:` 접두사를 빼고 `part` 순으로 합치면 전체 JSON을 복원할 수 있다. 서버가 실행 중이어야 다운로드할 수 있다.

```bash
# 기존 KCI 명령 유지
uv run acrawl local academic -k 디지털웰빙 --start-year 2020 --end-year 2026 -o data/kci.jsonl
# 외부 요청 없는 견적 → 익명 수집 (같은 이름의 .jsonl.meta.json에 수집 범위·중단 상태 저장)
uv run acrawl local academic --provider openalex -k "digital wellbeing" --start-year 2020 --end-year 2026 --limit 500 --estimate-only
uv run acrawl local academic --provider openalex -k "digital wellbeing" --start-year 2020 --end-year 2026 --limit 500 -o data/openalex.jsonl
# 저장된 웹 데이터셋의 로컬 비교·내보내기
uv run acrawl research academic DATASET_A DATASET_B
uv run acrawl research academic DATASET_A DATASET_B -o academic.xlsx
```

MCP는 기존 `acrawl_collect_academic`에 `provider="openalex"`, `limit`을 선택적으로 받는다. 기존 호출은 KCI 그대로다. `acrawl_academic_estimate`는 외부 요청 없이 견적을 계산하고, `acrawl_academic_analysis(dataset_ids)`는 저장 자료만 비교한다. OpenAlex 계정 키를 사용하려면 견적과 선불 차감 가능성을 사용자에게 알린 뒤 `use_api_key=true`, `approved_usage=true`를 함께 준다. HTTP API도 같은 승인 조건을 검사한다.

## 자동 모니터링: 저장 조건·변화·알림

수집 메뉴의 **자동 모니터링**에서 이름·검색어·출처·실행 주기·최근 검색 일수·출처별 문서 상한을 저장한다. 기존 수집리스트의 **이 조건으로 모니터링**으로 검색 조건과 비교 기준을 가져올 수도 있다. 저장 직후에는 **일시정지** 상태다. 사용량 미리보기를 확인한 뒤 한 번 실행하거나 자동 실행을 활성화한다. 조건을 변경하려면 새 정의를 저장해 과거 조건을 보존한다.

- **실행과 사용량**: 기본 24시간 간격·최근 7일·출처별 100건이다. 1~168시간 간격, 최근 1~30일, 출처별 최대 1,000건을 지정한다. 실행 전 요청·YouTube 검색·USD·하루 실행 횟수의 상한을 표시한다. 자동 실행은 무료 포털 채널과 익명 OpenAlex를 사용하며, Serper·OpenAlex 계정 키·TEXTOM 계정 쓰기·유료 감성분석은 포함하지 않는다. 한도는 다른 수집과 공유하므로 실제 API 한도에 걸릴 수 있다. 개발·자동 테스트에서는 모의 수집기만 사용했다.
- **일정의 수명**: 웹 서버가 실행 중일 때 30초마다 일정을 확인한다. 서버 종료·절전 중에는 확인하지 않는다. 놓친 실행은 한 번으로 합치고, 완료 시점에서 다음 간격을 계산한다. `acrawl monitor tick`으로 이미 활성화한 일정의 실행 시각을 확인할 수도 있다. stdio MCP에는 자동 일정 스레드가 없고 정의·조회·견적만 제공한다.
- **변화와 원문**: 원래 데이터는 유지하고 새로 발견하거나 내용·메타데이터가 바뀐 문서를 별도 데이터셋으로 만든다. 변함없는 문서만 있으면 데이터셋을 추가하지 않는다. 출처와 안정적 ID·DOI·URL·내용으로 구분하며, 원래 ID·출처는 실행 증거에 남긴다. URL이나 내용만으로 구분하는 문서는 값이 바뀌면 새 문서로 잡힐 수 있다. ‘새 발견’은 새 발행과 다르다. 검색에 없는 문서는 삭제로 처리하지 않는다.
- **검색 범위의 해석**: UTC의 당일을 끝으로 하는 이동 기간이다. OpenAlex는 공식 발행일 범위 필터를 사용한다. KCI는 연도 조회 결과를 월·연도 정밀도에 맞춰 보수적으로 거른다. KCI의 1월 1일 표기는 월 미상일 수 있어 연도 전체와 비교하며, 날짜 미제공·해석 불가는 남긴다. 따라서 정확한 일 단위 창 밖의 KCI 논문이 포함될 수 있다. 기존 포털 수집기는 전수 여부를 알려주지 않으므로 `complete:null`로 저장하며, 완료 표시가 전수 수집을 뜻하지 않는다. [OpenAlex 발행일 필터](https://help.openalex.org/api/filtering/).
- **중복 실행·오류**: 스레드·프로세스가 실행 잠금을 공유한다. 실행 도중 일시정지해도 시작한 수집의 결과는 보존한다. HTTP·인증·응답 오류가 있으면 받은 결과까지 기록하고 자동 실행을 일시정지한다. 정상적인 문서 상한 도달은 계속 관측할 수 있다. 비정상 종료 후 미완료 실행이 발견되면 중단 기록을 남기고 일시정지하며, 외부 호출을 자동 재시도하지 않는다.
- **앱 내 알림과 기록**: 기본적으로 새 발견 1건 이상, 변경 문서 또는 부분·오류 실행에 알림을 남긴다. 읽음 처리는 결과와 별도로 보존한다. 대시보드에서 읽지 않은 알림을 보고, 모니터링 화면에서 실행별 새 발견·변경 그래프와 원문 근거를 확인한다. 메일·메신저·웹훅은 전송하지 않는다. 실행 JSON에는 조건·입력 해시·검색 범위·관측 원문 전체·변화·수집 상태가 포함된다.

조건 파일 `monitor.json` 예:

```json
{"name":"디지털 웰빙 추적","keyword":"디지털 웰빙","kind":"portal","sources":["google:news"],"interval_hours":24,"lookback_days":7,"limit":100,"alert_threshold":1}
```

```bash
uv run acrawl monitor create monitor.json
uv run acrawl monitor list
uv run acrawl monitor estimate MONITOR_ID
uv run acrawl monitor run MONITOR_ID
uv run acrawl monitor enable MONITOR_ID
uv run acrawl monitor disable MONITOR_ID
uv run acrawl monitor history MONITOR_ID
uv run acrawl monitor ack MONITOR_ID RUN_ID
uv run acrawl monitor export MONITOR_ID RUN_ID monitor-run.json
uv run acrawl monitor tick
```

`create --baseline DATASET_ID`는 기존 원문을 비교 기준으로 복사한다. 원래 데이터셋을 나중에 지워도 기준 스냅샷은 유지된다. `run`은 현재 검색 기간을 포함한 `input_hash`, `enable`은 저장 조건의 `config_hash`를 검토한 경우에만 `--approve-hash HASH`로 확인을 대신할 수 있다. 과거 실행을 덮어쓰거나 정제·모델 분석을 자동 실행하지 않는다.

MCP의 `acrawl_monitors(monitor_id?, run_id?, page?, size?)`로 조건·이력·변화를 읽고, `acrawl_monitor_estimate(config)`로 견적을 계산한다. `acrawl_monitor_create(config, baseline_dataset?)`는 일시정지 정의만 만든다. 활성화·실행 도구는 MCP에 없으며 웹 또는 CLI에서 승인한다.

저장 위치는 웹 데이터 경로의 `monitors/<id>/`다. `config.json`·`baseline.json`·`meta.json`, 불변 실행 `runs/<run_id>.json`, 별도 `acknowledgements.json`이 남는다. 이력은 자동 삭제하지 않는다. 정의·알림 목록과 다음 관측의 비교에는 저장된 실행을 읽으므로 장기간 많은 원문을 모으면 디스크와 조회 시간이 증가한다.
