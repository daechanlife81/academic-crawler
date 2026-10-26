# Remaining Roadmap Completion Plan

> **For agentic workers:** Use superpowers:subagent-driven-development, with sequential stage gates. User explicitly requests no further questions. Resolve routine choices, record material rulings and continue.

**Goal:** Complete every remaining roadmap item listed in docs/roadmap-status.md, including formerly optional media/answer extensions.
**Architecture:** Additive local cores and routers, existing Store/job/CLI/MCP conventions, derived caches and immutable evidence.
**Spec:** docs/superpowers/specs/2026-10-25-roadmap-completion-design.md
**Baseline:**014615c; feature branch feat/research-evidence is clean and synchronized. Last full regression503 passed.

## Global constraints
- No .env/key inspection, user dataset mutation, TEXTOM writes, paid collection or paid sentiment calls during development/validation.
- Preserve existing defaults/APIs/numerical behavior. New local-model dependencies are optional; no silent inference-time downloads or unsafe serialization.
- Use only owned temporary/public validation data. Mask/hash/budget previews remain required for external model execution in the product.
- Jev first for typed judgments; existing tool-free Copilot→Codex adapter for generation/fallback. Deterministic math/parsing stays deterministic.
- Sequential implementation stages and independent task reviews; parallelize independent research/checks within a stage. No worker-spawned agents or commits; controller handles commits/push.

## Task 1: Discovery performance and boundary regression

Ownership: local/semantic.py, web/discovery.py, static/js/discovery.js; tests/test_semantic.py, tests/test_discovery_api.py; new scripts/benchmark_discovery.py. Do not edit dependencies, other cores/routers/frontend files or docs. You are not alone; preserve others' edits. No agents/commits/live calls/user datasets/.env.

Interfaces/requirements:
- Discovery history stores derived summary sidecars under OUT/searches/summaries/<id>.json. Schema version plus source size/mtime_ns identify compatibility/currentness; body contains the existing bare history summary. Snapshot JSON/export bytes never change. Search creation attempts summary persistence after immutable snapshot commit; a missing/failed summary is recoverable from original JSON. History validates IDs/non-symlink paths, reads valid summaries without decoding original snapshot bodies, rebuilds missing/outdated/invalid sidecars atomically, returns newest50 in the same precise order. A corrupt record must not hide healthy records or leak content; sanitized log only. No deletion/retention/index migration required.
- Semantic fitted cache: bounded process-local LRU of2 corpora keyed by ordered tuple of actual searchable texts + mode + fixed configuration/library identity. Cache numeric fit/vectorizer only, never doc identities/results/provenance. Identical corpus/different query reuses fitting; source text/order/mode changes invalidate; result evidence always comes from current input. Same rankings/notices/settings/scores as uncached behavior. No disk executable serialization. Respect existing5000-document/5000000-character limits before cache use and avoid duplicate fits for concurrent identical requests.
- Expose only minimal cache helpers needed by tests/benchmarks; do not add cache-hit telemetry to input_hash/parameters or alter reproducibility. Add a concise notice that repeated searches may reuse a process-local fitted index, without changing method claims.
- Dataset loading and history loading are independent frontend promises: datasets enable search as soon as ready, history can finish later; maintain page-token/request guards and history errors. No automatic search on prefill/history.
- Add direct zero-projected-query regression: a nonempty query vocabulary with controlled zero SVD projection returns empty results + correct notice and does not call cosine; retain actual rank-deficient API case.
- Benchmark script uses a TemporaryDirectory/synthetic Store only, no user OUT or network. Default5000 docs bounded below5M chars; compare cold/warm query fit counts and wall time, and cold/warm history for100 records. Emit JSON with input sizes/times/body-read counts; no machine-dependent pass/fail latency threshold.

- [x] Implement summary/cache/lifecycle changes and targeted tests: legacy/corrupt/modified sidecars, no full body reads warm, immutable export, ordering, cache reuse/invalidation/current evidence/concurrency/limits/zero projection.
- [x] Run `PYTHON_DOTENV_DISABLED=1 uv run pytest -q tests/test_semantic.py tests/test_discovery_api.py tests/test_transcripts.py tests/test_mcp.py` and offline Ruff on changed Python/new script; changed JS syntax. Run benchmark once. 148 passed; final JS lifecycle regression1 passed. Warm fit0/history bodyreads0.
- [x] Write task1 report with exact outputs, controller commit/review/fix gate. f0cb9fe, independent spec/quality PASS.

## Task 2: Local models and pretrained embedding search

Two sequential substeps, each with a fresh implementer and scoped review:

2a owns new `local/models.py`, `local/embeddings.py`, `tests/test_models.py`, `tests/test_embeddings.py`, plus `pyproject.toml`/`uv.lock`. Closed model registry pins E5 `intfloat/multilingual-e5-small@614241f622f53c4eeff9890bdc4f31cfecc418b3` and Whisper `mobiuslabsgmbh/faster-whisper-large-v3-turbo@0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf`. Runtime/model status is local-only; explicit setup downloads only known artifacts with `token=False`. E5 inference uses safe weights, local files only, no remote code, query/passage prefixes, masked mean pooling and L2 normalization. Token windows cover every nonempty searchable character without silent truncation; return exact best-passage offsets and model/settings/library identity. Numeric vector cache is per actual text/settings hash, stores no document identities, validates bounded metadata/raw float32 bytes, rebuilds corruption and uses atomic files/locking. Existing 5,000 searchable documents/5M characters and max20,000 passages are checked before inference. Optional `research-ai` extra leaves base installs intact. Detailed contract in task-2a-brief.md.

2b owns new `web/models.py`, discovery/router/CLI/MCP/frontend integration and their tests. `GET /api/models` and explicit `POST /api/models/{key}/setup` jobs; new `POST /api/discovery/embedding-search` job captures selections at submission, saves through the same immutable search writer, and reuses detail/history/export. Existing `/search` defaults and modes remain unchanged. UI adds E5 mode, model readiness/setup, progress, passage/model evidence. CLI adds embedding mode and setup/status; long CLI jobs use a persistent running web server (defaultlocalhost3001, explicit --server), same-owner status/export and a job lookup command so timeout actually exits and jobs remain queryable. Legacy synchronous CLI stays standalone. MCP adds separate embedding job/status/setup tools, HTTP never reads server paths. Verify actual Korean/synonym/cross-language retrieval and cold/warm performance after integration; no external document inference.

## Task 3: Media, ASR, downloads and frame OCR

Two sequential reviewed substeps: 3a owns local media/download cores, OCR model registry extension and focused tests; 3b owns owned artifact/run storage, router, CLI/MCP/UI and integration tests. Whisper fixed cached revision runs faster-whisper CPU int8/4threads, VAD, local files only. Upload/direct public HTTP(S) media download<=250MiB, probe duration<=30min, bounded dimensions/streams, ffmpeg protocol/demuxer restrictions, timeouts and sanitized errors. Download validates every redirect/public resolved IP and pins connection addresses, no proxy/auth/cookies/server paths. ASR creates timed transcript docs. OCR samples<=30 frames (default10), scales<=1280px, preserves frame hashes/times and word boxes/text without object/person inference; empty OCR still preserves frames but creates no empty dataset. OCR setup pins official tessdata_fast revision87416418657359cb625c412a48b6e1d6d41c29bd, kor+eng hashes, owned model cache. Detailed subbriefs finalized from Task2 contracts. Real check fixtures: Google FLEURS CC-BY4.0 Korean test row0 and English validation row0; generated CC0 Korean/English text video. No account media/site extraction support is claimed.

## Task 4: Grounded answers

Add immutable masked answer preparation/execution over frozen search sources, validated citations, Jev support judgments and explicit insufficient/review results, usage bounds, CLI/UI and read/prepare MCP. Two product approvals: generation payload is known at preparation; generated claims become a second exact masked verification payload, shown/hashed before Jev or its failure fallback. Drafts are visibly unverified. This avoids claiming a pre-generation hash covers unknown future claim bytes. Reuse generation/masking helpers; preserve existing research. Mock all paid paths by default; actual public-fixture execution only within concrete free/subscription/paid usage constraints. Detailed brief follows media stage.

## Task 5: Evaluation, live checks, docs and completion

Add reproducible small relevance/load harness and opt-in bounded free-source integration check. Run normal full regression, actual installed model/ASR/OCR checks, synthetic browser flows, final whole-range review and one fix wave. Update README/skill/roadmap with actual delivered features, measured evidence and true unavailable external checks. Commit/push current feature branch as authorized; no merge/deploy.

## Ledger
- User authorizes all listed remaining work including former extension candidates, sequentially, no further questions.
- Ruling: keep heavy model dependencies optional and provision models separately from inference — preserves existing installations and prevents unnoticed network transfer during analysis — local features need one-time runtime/model preparation.
- Ruling: visual analysis means sampled frame evidence and OCR in this release, not inferred object identities — existing local tools provide auditable visual text without sending private frames away — non-text visual meaning remains limited and must be labeled.
- Ruling: answer generation and support verification use separate exact-payload approvals — verification includes generated claims that do not exist during first preparation — users review one additional draft/payload before external verification.
- Ruling: new long CLI jobs require a persistent running web server — an in-process ThreadPoolExecutor joins at exit, defeating a real timeout and recoverable job lookup — standalone legacy commands remain, new embedding/setup/media/answer execution needs the server running.
- [x] Task1 performance/review complete.
- [x] Task2 embeddings/review complete. Core3e6bad8 + tokenizer773721e; integrationd5273ad + persistent-owner fix4cf7031, all scoped reviews PASS. Core119tests, identity80tests, integration85tests, fix85tests; actual offline E5 smoke passed, final relevance/browser checks remain Task5.
- [x] Task3 media/review complete. Core0027567 + PCM/error fix01d91b7; integrationd0904a1 + metadata privacy fix61c7db8; native TSV/HTTP EOF compatibility fix2810b07, independent scoped reviews PASS. Native follow-up269tests; integration271tests and privacy31tests. Actual public Korean/English ASR, synthetic two-frame OCR, direct MDN media download, frozen restart/export, CLI and HTTP MCP passed in an isolated store; recognition errors retained honestly, no paid calls.
- [x] Task4 answers/review complete. Coreab8d1a5 + boundarymaskfix41d1c0a; durableintegration350a368 + terminalfailurefixf12af3d, independent scoped reviews PASS. Focused206tests, final API25tests, fault-injection/core140tests. Synthetic browser two-stage approvals/exact masked payloads, CLI byte-exact export, HTTP MCP read/prepare passed; actual Copilot attempt failed closed and paid Jev was not called.
- [x] Task5 validation/final review/push complete. Evaluationa339de8 + honest partial-status fix5634138; final whole-range review014615c..2c23374, one F1-F4 fixwavef954ded, scoped independent review approved/no induced breakage. Final full regression1,042 passed74.22s. Actual public candidate relevance/synthetic cross-language E5/FLEURS ASR/OCR and bounded free-source results recorded in docs/validation-2026-10-25.md; RSS no_evidence, Copilot failed, paid Jev not_run remain honest. Authorized feature-branch commit/push only, no merge/deploy. All rulings/costs preserved in docs/completion-decisions-2026-10-25.md.
