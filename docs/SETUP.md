# 로컬 설치 가이드

academic-crawler(`acrawl`)를 처음 받은 사람이 자기 컴퓨터에서 웹 화면을 띄우기까지의 순서다.
명령은 macOS·Linux 기준이고, Windows 에서 다른 명령은 따로 적었다.

## 1. 준비물

- **Git**: `git --version` 이 나오면 된다. 없으면 https://git-scm.com 에서 설치한다.
- **uv**: Python 과 패키지를 한 번에 맞춰 주는 도구다. Python(3.11 이상)은 uv 가 알아서 받으므로 따로 설치하지 않아도 된다.
  - macOS·Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
  - Windows (PowerShell): `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
  - 설치한 뒤 터미널을 새로 열고 `uv --version` 으로 확인한다.

## 2. 코드 받기

```bash
git clone https://github.com/daechanlife81/academic-crawler.git
cd academic-crawler
```

이 저장소는 공유를 위해 잠시만 공개된다. 비공개로 돌아가면 clone 과 `git pull` 이 안 되므로, 받은 폴더를 지우지 않는다.
Git 이 없으면 GitHub 페이지의 **Code → Download ZIP** 으로 받아 압축을 풀어도 된다.

## 3. 패키지 설치

```bash
uv sync
```

처음 한 번은 몇 분 걸린다. 폴더 안에 `.venv` 가 생기고, 형태소 분석기(kiwipiepy)·네트워크 분석(python-igraph) 등이 함께 설치된다.

## 4. 설정 파일 만들기

```bash
cp .env.example .env        # Windows: copy .env.example .env
```

**키를 하나도 넣지 않아도 웹 화면은 켜진다.** 키 없이 되는 것:

- 보유데이터 업로드(txt·xlsx·csv)로 내 자료 넣기
- 구글 뉴스 수집(RSS), OpenAlex 학술 검색(익명)
- 전처리, 분석 18종(빈도·TF-IDF·N-gram·매트릭스·네트워크·토픽·QAP 등), 커스터마이징, xlsx 내보내기

포털 수집을 쓰려면 `.env` 에 필요한 키만 채운다. 발급 방법은 [README 의 local 트랙](../README.md#local-트랙)에 있다.

| `.env` 항목 | 쓰는 곳 | 비용 |
|---|---|---|
| `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET` | 네이버 웹문서·뉴스·블로그·카페·지식IN | 무료 한도 |
| `KAKAO_REST_KEY` | 다음 웹문서·티스토리·카페·동영상 | 무료 한도 |
| `YOUTUBE_API_KEY` | YouTube | 무료 한도 |
| `KCI_API_KEY` | 학술(KCI) 논문 | 무료 |
| `SERPER_API_KEY` | 구글 웹문서·구글페이스북 | **유료** (가입 때 무료 크레딧 2,500개) |
| `TYPESAFE_API_KEY` (직접 한 줄 추가) | 감성분석 Jev·감성어휘 | **유료** |

`.env` 에는 내 키가 들어가므로 다른 사람에게 보내거나 커밋하지 않는다(`.gitignore` 에 들어 있다).
키를 바꾸면 서버를 껐다가 다시 켜야 적용된다.

## 5. 실행

```bash
uv run acrawl web
```

브라우저에 http://127.0.0.1:3001 이 열린다. 끌 때는 터미널에서 `Ctrl+C` 를 누른다.

- 브라우저가 안 열리면 주소를 직접 입력한다.
- 3001 포트를 이미 다른 프로그램이 쓰면 `uv run acrawl web --port 3002` 처럼 바꾼다.
- 수집·정제·분석한 데이터는 프로젝트 폴더의 `out/web/` 에 쌓인다. 백업하려면 이 폴더를 복사한다.
- 화면 사용법은 [README 의 웹 화면](../README.md#웹-화면)에 메뉴 순서대로 정리되어 있다.

명령줄로 쓰려면 `uv run acrawl --help` 로 명령 목록을 본다.

## 6. 설치 확인 (선택)

```bash
uv run pytest -q
```

테스트는 키를 지우고 바깥 네트워크를 막은 채 돌므로 키·비용 없이 실행된다.

## 7. 선택 기능

- **KoELECTRA 감성분석**: `uv sync --extra electra` (torch 설치, 약 2GB).
- **Claude Code·Codex 에서 쓰기 (MCP)**: [README 의 MCP 절](../README.md#claude-codecodex-에서-쓰기-mcp).
- **TEXTOM 계정 연동**: 기본으로 숨겨져 있다. TEXTOM 계정이 있을 때만 [README](../README.md#textom-계정-연동-숨김)를 본다.

## 문제 해결

| 증상 | 해결 |
|---|---|
| `uv: command not found` | uv 설치 뒤 터미널을 새로 연다. |
| 수집 화면에서 채널이 꺼져 있다 | 그 채널의 키가 `.env` 에 없다. 키를 넣고 서버를 다시 켠다. |
| `address already in use` | 이미 켜 둔 서버가 있다. 그 터미널을 닫거나 `--port` 로 다른 포트를 쓴다. |
