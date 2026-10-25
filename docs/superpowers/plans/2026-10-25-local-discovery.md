# Local Discovery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add local corpus similarity search with frozen evidence and timed subtitle import while preserving existing workflows.
**Architecture:** Pure local cores, additive FastAPI router with JSON snapshots, existing Store, shared API CLI/MCP and plain JS page.
**Tech Stack:** Python/uv/FastAPI, installed scikit-learn, stdlib, existing JS/CSS.
**Spec:** docs/superpowers/specs/2026-10-25-local-discovery-design.md

## Global Constraints
- Never inspect .env, reveal keys, call live collectors/models, touch real user datasets or enable monitoring during development.
- No new dependencies, model downloads, paid calls, automatic speech recognition, media fetching or generated answers.
- Preserve existing APIs/defaults; optional transcript fields must survive Store/refinement and reject bool/nonfinite timing values.
- Search is selected-corpus LSA/TF-IDF similarity, not pretrained semantic understanding; finite scores are not confidence.
- Only synthetic stores and mocked/blocked external responses for verification. Shared feature branch; no merge/push/deploy.

## Review Focus
- Empty/excluded/tiny corpus, unseen query vocabulary, and SVD numerical degeneracy: no invented matches or NaN.
- Version changes/deletion after search: saved evidence/export stays intact, stale is true.
- Cross-dataset duplicate document numbers and inherited provenance: retain owner references, no accidental merge.
- Subtitle repeated/overlapping cues and zero timestamps: preserve all as distinct rows; malformed cue must fail.
- Fresh CLI outside cwd and HTTP MCP path isolation: use existing shared bootstrap, never let HTTP read arbitrary local paths.

## Task 1: Local search and transcript cores

Ownership: new local/semantic.py, local/transcripts.py; optional fields in local/metadata.py; tests/test_semantic.py, tests/test_transcripts.py. You are not alone in the codebase; do not revert others' edits. No subagents/commits/live calls.

Interfaces:
- Exact core limits: included documents<=5000; searchable characters<=5000000; stripped query1..500 chars; limit integer1..100 default20. TF-IDF char_wb, ngram_range=(2,4), max_features=20000, sublinear_tf=True. LSA n_components=min(64,max(2,n_documents//5),n_documents-1,n_features-1), random_state=0; fall back to TF-IDF if fewer than2 components. Cosine positive above numerical-zero only, stable input-order ties, finite numbers. Transcript bytes<=2*1024*1024; cues<=5000; UTF-8/BOM, SRT and WebVTT only. See spec for supported blocks/cue syntax and notices.
- semantic.search(documents:list[dict], query:str, *, mode:str='lsa', limit:int=20)->dict. Inputs already have dataset, dataset_name, version plus standard document fields; raw uses title/content/abstract_en, refined uses joined tokens (skip empty). Output {query,mode,method,parameters,coverage:{included,excluded,characters},notice:list[str],results:[{rank,score,document:full_input_row}]}. Include sklearn version and effective components in parameters. Follow spec's exact bounds/vectorizer/components/zero rules; stable ordering. Raise ValueError on invalid inputs/oversize; all-text-empty returns zero results with notice. Keep corpus originals unchanged.
- transcripts.parse(data:bytes, filename:str, *, name:str='', media_url:str='')->dict. Validate SRT/VTT extension, UTF-8,2MiB/5000 bounds, supported syntax and HTTP(S) reference. Return {documents:list[dict],info:{kind:'transcript',filename,file_sha256,format,cue_count,media_url,media_title},notice:list[str]}. Name falls back to filename stem. Do not open paths or network. Input cue errors include safe cue/line numbers only, not arbitrary text. Keep file order/repeats/overlaps/zero and stable IDs; strip markup/entities safely. Add kind transcript and cue_id/start_ms/end_ms to metadata allowlist; validate paired times and end>start.

- [ ] Add tests for every core requirement, including numerical finite results and no mutations, deterministic ranking, unknown query, selected-version token exclusions, duplicate numbers in different datasets, limits, safe metadata roundtrip and subtitle malformed/overlapping/repeated/header/settings/blocks/BOM/Unicode/URL cases.
- [ ] Implement cores with installed libraries/stdlib and existing cleaning helpers.
- [ ] Run `uv run pytest -q tests/test_semantic.py tests/test_transcripts.py tests/test_store.py tests/test_local.py`; new-file Ruff. Record output in task1 report.
- [ ] Controller commit/review gate before dependency task2.

## Task 2: Durable search API, subtitle API, CLI/MCP

Ownership: new web/discovery.py, discovery_cli.py; app.py router only; cli.py group; additive mcp_server.py tools; tests/test_discovery_api.py and test_mcp.py additions. Do not edit frontend, README or core files. You are not alone; no revert/subagents/commits/live calls.

Interfaces:
- POST /api/discovery/search body {selections:[{dataset:12hex,version:int>=1|null}]1..5 distinct dataset, query:str, mode:'lsa'|'tfidf',limit1..100 default20}. Capture Store raw with provenance or version rows under dataset locks; pass enriched rows to semantic.search. Save immutable flat result {id12hex,createdUTC,selections:captured metadata,documents,input_hash,corpus_hash,**core_result}. corpus_hash=digest(selected metadata+documents); input_hash=digest(captured metadata+documents+query+params). Capture only selected version metadata, not all unrelated versions. Atomic JSON files OUT/searches/<id>.json. No model serialization. Reject too large before save. HTTP responses omit the top-level documents snapshot (ranked results retain their full document evidence) to avoid transferring the whole corpus on every read.
- Captured selection entries: {dataset,version,metadata:{id,name,origin,created,info,...},version_metadata:dict|null}; exclude unrelated versions and dynamic size. GET /api/discovery/searches returns a bare array of newest50 summaries {id,created,query,method,selections,result_count}; GET /api/discovery/searches/{id} returns saved flat result except top-level documents plus computed stale (corpus_hash comparison; source missing true); GET /api/discovery/searches/{id}/export returns the full frozen JSON file including documents, no recompute/current edits.
- POST /api/discovery/subtitles/preview multipart file only: bounded read2MiB+1, validate parse, save upload under OUT/uploads/<12hex>.<srt|vtt>; response {upload_id,info,notice,documents:first20}. No dataset created. POST /api/discovery/subtitles/import {upload_id:12hex,name<=200,media_url<=2000} parses saved file again, Store.create(...,'local',...), returns meta. HTML-escape the parser's already-plain title/content immediately before Store.create, so its existing cleaning pass preserves decoded literal angle text; regression asserts saved evidence equals parsed plain content. Match only safe allowed suffix. No endpoint accepts local paths or retrieves media URLs.
- acrawl discovery search DATASET... --query TEXT --mode lsa|tfidf --version N(optional, only one dataset) [-o result.json]; history/show/export; subtitles FILE [--name][--media-url][--preview-only]. Same existing mcp_server._api bootstrap. Validate extension before output, use JSON only. Import preview printed; import creates separate dataset, no external approval prompt.
- MCP acrawl_search(selections:list[dict],query,mode='lsa',limit=20) returns API saved search (write annotations). acrawl_searches(search_id?=None) read-only history/detail. acrawl_import_subtitles(path,name?,media_url?,preview_only=False) stdio local-path upload; HTTP path mode blocked just like existing import_file. Do not change existing schemas/defaults.

- [ ] API tests with temporary stores/mocked models/network: snapshot/current stale/missing sources/exports/restart, invalid IDs/versions/query/duplicate selections/bounds, no hidden sampling, path safety and subtitle preview->import metadata retention.
- [ ] CLI/MCP tests for shared storage/bootstrap, annotations and HTTP import guard; update tool count expectations. Run targeted core/API/MCP tests and Ruff new files. Record exact results.
- [ ] Controller commit and task-scoped review.

## Task 3: Web UI and documentation

Ownership: new web/static/js/discovery.js; app.js route, index.html nav, datasets.js actions, refine.js transcript-only default, minimal style.css additions; README and .agents/skills/acrawl/SKILL.md. You are not alone; do not revert others' edits. No subagents/commits/live calls.

- [ ] Route #/discovery?ds=... at **문서·자막 탐색**, nav in collection. Dataset action opens prefilled dataset. Choose1..5 datasets and raw/version, query, LSA/TF-IDF, limit; show explicit local-only/corpus-dependent notice. Submit API, disable while pending, render effective method/coverage/scores/escaped original evidence/current owner refs/provenance/transcript ranges and safe HTTP(S) reference links. Explain scores not confidence; unknown vocab/empty results not error. History selection and JSON download use frozen saved results; stale notice on old evidence. Guard late responses and leaving page using request sequence/token.
- [ ] Subtitle panel upload .srt/.vtt, preview first20 cue times and text; name/media URL then create separate dataset, link ordinary dataset/refine page. Show no audio recognition/media downloading. Preserve zero times, do not embed arbitrary URLs or autoplay. Repeated cue refinement defaults dedup off for transcript kind only; retain prior review/comment behavior.
- [ ] README/skill explain modes, fixed bounds, vocabulary/corpus limitations, timestamp metadata, frozen searches and growth, CLI/MCP examples, and remaining ASR/pretrained/media work. Change previous future-phase wording accurately.
- [ ] Changed JS syntax checks; backend regressions for any exposed defaults if needed. Controller synthetic browser QA then full regression and final whole-phase review.

## Ledger
- Preflight8b96f25, clean feature branch feat/research-evidence; prior384 tests pass.
- Ruling: split the remaining broad phase4 into local discovery/transcript ingestion now, ASR/pretrained embeddings/media fetching later — existing dependencies support a useful local workflow without new services — synonym/multilingual recall and automatic audio transcription remain limited.
- Ruling: recompute each bounded query and freeze JSON evidence, with no persistent executable index — avoids stale embeddings and unsafe serialization — repeated large searches cost CPU and snapshots grow disk usage.
- Execution: core and UI have disjoint file ownership and frozen API shapes. Run these independent tasks in parallel under the developer's parallel-execution instruction; backend integration follows the core review gate.
- Task1 complete (591d929..0b01f91): 106 covering tests in17.00s and offline Ruff pass; independent spec PASS, quality PASS WITH NIT, no blockers. Plain-text escaping requirement carried into Task2.
- Task1 minor (deferred): direct zero-projected-query LSA branch lacks dedicated test; static review found handling sound. Task2 will additionally exercise rank-deficient repeated-cue LSA through API. Final whole-phase review must triage this coverage note.
- Task3 UI5ea6eaf: changed JS syntax and synthetic lifecycle/escaping/default assertions pass; independent spec PASS, quality PASS WITH NIT. Minor (deferred): existing label selector overrides intended checkbox/name row layout (style.css1061); verify visually and triage in final review.
- Task2 backendf3445b6: 154 combined covering tests in32.67s and offline Ruff pass. Independent review found P2 same-second history sorted by random IDs instead of creation order; assigned original worker fix round1. Minor (deferred): history reads full snapshot JSON archives; existing recomputation/disk-growth limitation must remain visible, no speculative index added.
- Integrated pre-fix full regression: 503 passed in66.63s. Browser confirms raw/refined scope/exclusions, saved GET-only retrieval and complete JSON download, transcript repeated/overlapping/zero-time evidence, and unchanged ordinary-document duplicate default.
- Task2 fix round1/5 (1 addressed,0 open; f3445b6..30e8165): UTC microsecond creation times replace discovery-only second precision, with 55 same-second searches and reversed IDs proving newest50 order. API/MCP48 pass in35.69s; offline Ruff/diff check pass. Scoped independent re-review: spec and quality PASS. Task2 complete.
- Task3 complete at5ea6eaf with spec PASS/quality PASS WITH NIT; browser native controls/import/defaults verified. Remaining CSS nit goes to final triage.
- Browser additional checks pass: effective TF-IDF fallback for one-document corpus, OOV query produces zero results, invalid subtitle end/start disables import, renamed source marks saved result stale while original evidence remains intact. Expected TEXTOM-disconnected409 and invalid-input400 only; no new JS exceptions. Only synthetic temporary datasets used.
- Final regression after timestamp fix: `PYTHON_DOTENV_DISABLED=1 uv run pytest -q` -> **503 passed in66.67s**. Whole-phase8b96f25..6f5d533 independent review: spec PASS, quality PASS with three nonblocking notes; no correctness/security/evidence/compatibility blockers.
- Final polish998ab04: scoped discovery label specificity fixed; archive history I/O/initial loading cost documented in README/skill. Browser computed row/gap8px and screenshot confirm the layout. One scoped independent re-review PASS; no new issues. No Python/JS behavior changed after final regression.
- Final minor triage: direct zero-projected-query branch coverage remains deferred (OOV and real rank-deficient LSA covered, static handling sound). Full archive JSON scanning remains a disclosed performance follow-up; summaries only are accumulated, not all snapshot bodies at once. No index/cache/retention added.
- Final declined-to-judge items reviewed: real-world synonym/multilingual relevance, worst-case benchmark/SLA and broad device certification were not established by synthetic correctness checks; no such claims made. Full WebVTT rendering, ASR/pretrained models/media fetching and deployment/security changes remain outside this phase's explicit scope. Earlier phases retain whole-project regression coverage; live/paid behavior was not exercised.
- Synthetic QA server stopped; temporary Store and fixtures removed; screenshots/report retained under ignored .playwright-mcp/. Shared feature branch preserved, no push/merge/deploy. Phase4a complete.
- [x] Task1 core implemented/reviewed.
- [x] Task2 backend integrated/reviewed.
- [x] Task3 UI/docs complete/reviewed.
- [x] Browser/full regression/final review complete.
