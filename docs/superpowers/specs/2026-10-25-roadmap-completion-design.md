# Remaining roadmap completion

User instruction: implement all remaining items sequentially without further questions. This supersedes the earlier phase4a exclusion of embeddings/ASR/media/answers. Continue the existing feature branch and preserve all existing workflows/defaults. Implement, verify, commit and push the branch; do not merge main or deploy.

## Stages and chosen architecture

1. Improve discovery history and repeated-query performance; add the missing zero-projection regression. History uses derived atomic summary sidecars with a legacy rebuild path. LSA/TF-IDF retain the same numerical method and immutable evidence, with a bounded process-local fitted-index cache. Dataset controls must not wait for slow history.
2. Add local pretrained multilingual embeddings. Use a fixed public E5-small model, safe weights, masked-attention mean pooling, query/passage prefixes and normalized cosine. Explicit model provisioning is separate from inference; document text is never sent for remote inference. Model/revision and token-window coverage are recorded. Long documents use bounded overlapping token windows and document score is the best passage score; preserve exact original evidence. Persist only numeric arrays and JSON with safe loading, never pickle/joblib/remote Python. Reuse document vectors keyed by text/model/settings hashes, invalidate on any material input change.
3. Add media ingestion, ASR and frame OCR. Reuse installed ffmpeg/ffprobe/Tesseract and existing Whisper cache where feasible. Files and supported public downloads become owned media artifacts, then local ASR produces timed transcript documents; sampled video frames produce OCR text with time evidence. No speaker identity or visual object understanding is inferred. Existing subtitle import/refinement/research remain available. Bound bytes/duration/frames, timeout subprocesses, sanitize errors, prevent HTTP local-path reads and private-network download targets. No cookies, account login, DRM bypass or automatic crawling.
4. Add grounded answers over saved search evidence. Existing Copilot→Codex generation adapter is reused with tools disabled. Typed support judgments use Jev first, with the established structured CLI fallback on Jev failure. Preparation stores masked question/source text, original evidence, precise outbound payload hash and bounded usage estimate; execution requires the same concrete hash/budget approval pattern as existing research. All generated claims have validated citations and support/review state; insufficient evidence produces an explicit insufficient result. Do not present similarity or a support model's confidence as truth.
5. Complete browser/CLI/MCP integration, actual local-model/public-data validation, bounded free-source live checks and load/relevance reports. All normal tests block external calls. Real validations are separate explicit scripts, save sanitized results and never touch user datasets. Do not run TEXTOM writes, Serper collection or paid sentiment as part of validation. Record external unavailability honestly; do not claim successful tests for unavailable integrations.

## Constraints

- Never inspect .env or print/commit keys. Existing has_key/status helpers only. New credentials remain server-side and are never model input.
- No real user datasets are used for development. Synthetic/public fixtures and owned temporary stores only.
- Model provisioning and package installation may use free public downloads under this instruction. Inference is local, network-free after provisioning, and must never silently download while processing a document.
- New optional runtime dependencies stay optional for existing users. Installed tools/caches and existing helpers take priority; choose the smallest complete implementation.
- New judgment/classification uses Jev, generation uses Copilot→Codex. Numeric retrieval, parsers, bounds and file identity use deterministic code.
- No actual paid external validation without a concrete usage allowance. Build and mock such paths; public/free checks and local model checks may run autonomously.
- All operations have explicit limits and durable outputs where jobs produce datasets/evidence. No silent truncation, unseen failures or automatic retries/catch-up.

## Verification

Task-scoped tests/reviews, full regression at integration milestones, synthetic browser QA, actual pretrained embedding/ASR/OCR runs, measured cold/warm and history behavior, small labeled relevance set and bounded public/free source checks. Report exact sizes, samples and timings; these do not establish a general SLA or universal model quality.
