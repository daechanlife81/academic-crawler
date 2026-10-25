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

2b owns new `web/models.py`, discovery/router/CLI/MCP/frontend integration and their tests. `GET /api/models` and explicit `POST /api/models/{key}/setup` jobs; new `POST /api/discovery/embedding-search` job captures selections at submission, saves through the same immutable search writer, and reuses detail/history/export. Existing `/search` defaults and modes remain unchanged. UI adds E5 mode, model readiness/setup, progress, passage/model evidence. CLI adds embedding mode and setup/status; MCP adds separate embedding job/status/setup tools, HTTP never reads server paths. Wait for 2a exact helper contracts before dispatch. Verify actual Korean/synonym/cross-language retrieval and cold/warm performance after integration; no external document inference.

## Task 3: Media, ASR, downloads and frame OCR

Reuse existing Whisper cached revision where runtime is feasible; otherwise choose a documented compatible local fallback. Add safe upload/probe/download jobs, local timed ASR and bounded frame OCR, source metadata/artifacts, ordinary datasets, HTTP/CLI/MCP and UI flows. Verify actual short licensed public audio and generated public-domain test video/text frames. No media account cookies or arbitrary server paths. Detailed brief follows model stage.

## Task 4: Grounded answers

Add immutable masked answer preparation/execution over frozen search sources, validated citations, Jev support judgments and explicit insufficient/review results, usage bounds, CLI/UI and read/prepare MCP. Reuse existing generation/masking helpers and preserve existing research. Mock all paid paths by default; actual public-fixture execution only within concrete free/subscription/paid usage constraints. Detailed brief follows media stage.

## Task 5: Evaluation, live checks, docs and completion

Add reproducible small relevance/load harness and opt-in bounded free-source integration check. Run normal full regression, actual installed model/ASR/OCR checks, synthetic browser flows, final whole-range review and one fix wave. Update README/skill/roadmap with actual delivered features, measured evidence and true unavailable external checks. Commit/push current feature branch as authorized; no merge/deploy.

## Ledger
- User authorizes all listed remaining work including former extension candidates, sequentially, no further questions.
- Ruling: keep heavy model dependencies optional and provision models separately from inference — preserves existing installations and prevents unnoticed network transfer during analysis — local features need one-time runtime/model preparation.
- Ruling: visual analysis means sampled frame evidence and OCR in this release, not inferred object identities — existing local tools provide auditable visual text without sending private frames away — non-text visual meaning remains limited and must be labeled.
- [x] Task1 performance/review complete.
- [ ] Task2 embeddings/review complete.
- [ ] Task3 media/review complete.
- [ ] Task4 answers/review complete.
- [ ] Task5 validation/final review/push complete.
