# Research expansion implementation plan

Approved specification: conversation plan, 2026-10-25.
Goal: preserve all existing workflows while adding comments/import mapping, aspect sentiment, evidence and reproducible research runs.
Architecture: keep existing JSONL Store and FastAPI jobs; additive modules and router for research; existing APIs unchanged by default.

## Global constraints
- Never read .env or expose keys. No live paid/API/model calls during development.
- Preserve old calculations, filenames, workbook shapes, tools and defaults.
- New model input requires masking preview, approval tied to content hash, and cost budget.
- Jev decisions; Copilot then Codex only for generation or failed Jev. No tool access for model subprocesses.
- Phase 2 OpenAlex/citations, phase 3 monitoring and phase 4 embeddings/media remain roadmap.

## Tasks
- [x] 1. Metadata + mapped import + YouTube comments core and tests.
- [x] 2. Research run snapshots/history/evidence/export and HTTP integration.
- [x] 3. Masked sentence preparation, taxonomy suggestions, aspect classification/cache/fallback and tests.
- [x] 4. Web UI, CLI and additive read-only MCP integration, documentation.
- [x] 5. Regression, targeted code review and browser QA.

## Defaults
Comments: selected existing videos, default first 10/max50; per video total100/max500; replies off; request budget100/max500; chronological newest first; local UTC date filter; partial results include video status.
Aspects: max10 name/description entries; max50 deterministic sampled docs at500 chars for suggestions; exact original sentence offsets; split >2000 chars; labels positive/neutral/negative/mixed/notmentioned; review threshold0.7; per-aspect unique-document denominator excludes notmentioned.
Run records: immutable input and predictions; append-only annotations; dataset/research/<id>; survive version update/delete, removed with dataset. Store exact input hash and mark stale compared to current version. JSON/XLSX/ZIP export. Server completes result persistence independent of browser.

## Integration contract
New router `/api/datasets/{ds}/research` with prepare/suggest/estimate/run/list/detail/evidence/annotation/export operations. Existing `/api/upload/import` accepts optional preset and mapping. Comments estimate/start at `/api/datasets/{ds}/youtube-comments`. New frontend route `research?ds=...&v=...`; `research-import`; `youtube-comments?ds=...`. Existing sentiment subtab links to research aspect view. Root controller owns HTTP router, run storage, CLI/MCP and integration tests.

## Ledger
- Baseline started: uv run pytest -q.
- Ruling: use feature branch in the supplied shared checkout; avoids moving the shared working directory while keeping main unchanged.
- Ruling: implementations use exclusive ownership; one delegated implementation task at a time, controller handles independent integration.
- Interface scan: Store/import -> research snapshots: optional metadata preserved, old rows accepted. Analysis -> API/UI: common prepared-sentence payload and persistent run ID. Comments -> API/UI: result docs plus per-video status, no arbitrary remote URLs. No conflicting ownership.

### Execution progress
- Baseline: 137 passed in 38.13s.
- Task 1 complete: commit 7ce821f; 51 targeted tests passed; malformed API error/overflow review fix verified with 11 covering tests, scoped re-review clean.
- Task 2 in progress: independent research snapshots/annotations/evidence/export and API router implemented; persistence tests4 passed, console+persistence tests6 passed.
- Ruling: UI and model worker ownership is disjoint and API contracts are frozen; parallel work follows developer instruction to parallelize independent tasks.
- Ruling: no unsafe Codex fallback. A backend must prove its tool inventory is empty before processing research input; otherwise return explicit unavailable reason and preserve partial results.

### Final verification
- Full regression: 242 passed in 56.63s.
- Ruff: new research/ingest modules and their tests pass. Existing repository-wide non-default lint debt was not reformatted.
- Browser QA: masked preparation and approval gating, mock execution, corrections and summary refresh, original evidence highlighting, mapped CSV import preserving 001 IDs, bounded comment collection with partial status, existing word console and new aspect subtab verified. No console errors.
- Screenshot: .playwright-mcp/research-qa.png (ignored QA artifact). Synthetic temporary dataset; external/model responses mocked; no real paid calls or user datasets modified.
- Final review: evidence filter composition and Jev credential loading findings fixed; scoped re-review clean. Codex inventory explicitly empty only; unavailable fallback is exposed as tools_not_disabled.
- Phase 1 complete. OpenAlex, scheduled monitoring, embeddings/media remain the approved later roadmap.
