# AGENTS.md

acrawl 은 TEXTOM 을 재현한 한국어 텍스트마이닝 도구다 (Python, uv, FastAPI 웹 화면, typer CLI `acrawl`).

- 작업 방법은 `.agents/skills/acrawl/SKILL.md` 에 있다. Claude Code 는 같은 파일을 `.claude/skills/acrawl` 로 읽는다.
- MCP 서버는 `uv run acrawl mcp` (stdio) 다. Claude Code 는 `.mcp.json` 으로 켜고, Codex 는 `codex mcp add acrawl -- uv --directory <저장소 경로> run acrawl mcp` 로 등록한다.
- 다른 컴퓨터에서는 켜 둔 `acrawl web` 의 `http://<서버 IP>:<포트>/mcp/` (Streamable HTTP)로 등록한다. 방법과 stdio 와 다른 점은 README 의 MCP 절에 있다.
- 테스트는 `uv run pytest -q` 다. `tests/conftest.py` 가 테스트마다 유료 키를 지우고 바깥 네트워크를 막는다.

지켜야 할 규칙:

- `.env` 를 읽거나 키 값을 출력·기록·커밋하지 않는다. 키가 있는지는 `acrawl_status` 의 `has_key` 로 본다.
- TEXTOM 계정 연동은 기본으로 숨겨져 있다(`ACRAWL_TEXTOM=1` 일 때만 보임). 켜져 있어도 TEXTOM 계정에 쓰는 일(`acrawl textom collect`, `acrawl textom refine`, `acrawl textom analyze --kind matrix`)은 계정의 유료 용량을 쓴다. 사용자가 명시적으로 승인한 뒤에만 실행한다.
- Serper 채널(google:web, google:facebook)과 Jev 감성분석은 유료다. 실행 전에 예상 사용량을 사용자에게 알린다.
