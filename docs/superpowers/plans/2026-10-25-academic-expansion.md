# Academic expansion implementation plan

Approved roadmap: research expansion phase 2; user requested continuation on 2026-10-25.
Base: cf5f9bb, branch feat/research-evidence.
Goal: retain KCI collection and add bounded OpenAlex discovery, DOI duplicate inspection, citation/coauthor/institution relationships and source comparison.

## Global constraints
- Never inspect .env or expose credentials. Development uses mocked HTTP; no live collections, paid calls or model calls.
- Preserve legacy KCI defaults, CLI calls, APIs, tables and analysis behavior. Add optional fields and routes only.
- Default OpenAlex calls are anonymous. Existing OPENALEX_API_KEY is used only with explicit use_api_key=true and approved_usage=true; UI/CLI/MCP disclose request and USD upper bounds first. Never create accounts or buy credits.
- Compare KCI and OpenAlex as source coverage, not domestic versus foreign populations. OpenAlex includes Korean publications. Missing metadata is unknown, not zero.
- Relationship analysis is local, read-only, deterministic and bounded; never fetch references/fulltext recursively or silently delete duplicates.
- No LLM needed: identity matching and counts are deterministic.

## Task 1: OpenAlex collection and local scholarly analysis

Ownership: local/openalex.py, local/scholarly.py, local/metadata.py, local/academic.py (optional KCI DOI/author metadata only), local/limits.py, tests/test_openalex.py and tests/test_scholarly.py. Do not modify other files. You are not alone in the checkout; preserve others' changes. Do not spawn subagents.

Implement OpenAlex collection against https://api.openalex.org/works using supported basic paging (per_page <=100); per-keyword limit default1000/max1000, max5 nonempty unique keywords, years1900..2100 ordered. Query search (title/abstract/fulltext/keywords) and publication-year filter; do not download fulltext. Anonymous default; use_api_key=True reads existing key only and fails safely if absent. Bearer header, no key in query/logs. Bounded requests ceil(limit/100) per keyword, no automatic retries; 429/401/403/5xx/timeout/malformed payload stop with safe reason preserving earlier pages. Return {docs, keywords:[{keyword,total,returned,requests,complete,reason}], requests, complete}; complete means entire matching set returned, false for limit/error/invalid records. Stable ID/DOI dedup within each keyword; retain keyword. Record original match count, retrieval timestamp and scope outside docs through result metadata.

Expose OpenAlexError, collect(keywords,start_year,end_year,limit=1000,*,use_api_key=False,progress=None), estimate(keyword_count,limit=1000,*,use_api_key=False). Estimate returns requests (upper bound), usd (search requests *0.001), auth (anonymous/account), prepaid_possible bool, page_size100, limit; validate inputs. limits.OPENALEX contains page100,max1000,search_usd0.001,basic_max10000,checked2026-10-25; include in payload. Official docs verified: help.openalex.org/api/authentication, api/paging, api/searching, access/example-costs, data/works/attributes. No remote cursor or arbitrary URLs.

Parse id/doi/title/abstract_inverted_index/publication_date/primary_location.source/authorships/referenced_works/cited_by_count/language/type/authors_count/is_retracted/open_access. Reconstruct abstract from valid word positions with bounded positions (no massive allocations). Missing abstracts stay empty. Preserve names as existing authors/institutions string lists; add openalex_id, authorships (author:{id,display_name}; institutions:[{id,display_name,country_code}]), referenced_works, cited_by_count, language, work_type, authors_count, is_retracted, is_oa as validated optional metadata through Store/refine/merge. Retain unknown versus zero for counts/bools. KCI: add optional DOI and author names only where XML supplies them; keep old keys and values unchanged.

Implement scholarly.normalize_doi(value) accepting DOI prefixes/doi.org resolver URLs, case-insensitive and URI-decoded, rejecting unrelated URL/invalid DOI. Local analyze(docs,*,max_nodes=100,max_edges=500) accepts documents with original provenance. Return works, duplicates, summary, comparison, graphs (citations,coauthors,institutions), coverage and limitations. Match works by normalized DOI or stable OpenAlex ID (including transitive aliases), never title/name alone; preserve all original dataset/no/source references. Show duplicate groups without deleting rows. Citation graph uses collected works only, source=citing target=cited, count unmatched references separately. Coauthor/institution graphs use stable IDs, count each pair once per unique work; no name-only person merging. Bound graph nodes/edges deterministically; mark truncation and expose total counts; weights reflect all local works even when graph display truncated. Comparison groups by source (kci:article,openalex:work,other), year and language with DOI/abstract/author/citation metadata completeness; same work may appear in both source groups. Missing metadata is unknown, not no citations. Summary distinguishes input rows, unique works, duplicate rows and DOI coverage. Returned works retain enough original metadata for evidence links and JSON export. Add behavior-focused mocked tests for paging bounds, partial/error metadata, key opt-in/secrecy, abstract reconstruction, metadata persistence, DOI aliases/transitive dedup, citations direction, coauthor identity, caps and unknown values.

## Task 2: Web, CLI and MCP integration

Controller ownership: web/app.py, new web/scholarly.py router, CLI/MCP integration, frontend files, API/integration tests, test key isolation and docs.
AcademicCollect gains provider kci(default)|openalex, limit default1000/max1000, use_api_key false, approved_usage false. KCI old three-argument collect call remains. OpenAlex partial results are saved with complete/reason/request metadata; zero docs returns result with status and no empty dataset. New /api/collect/academic/estimate validates without network. Source status adds openalex:work has_key and anonymous availability. Key use without approval fails before jobs.
Local analysis POST /api/academic/analyze accepts dataset_ids (1..5, distinct); load raw docs with provenance. GET export via same dataset_ids query returns JSON/XLSX with source records, duplicate groups, relationship tables, comparison and methodology; prevent spreadsheet formulas. No mutation of selected datasets. CLI local academic gains --provider/--limit/--use-api-key (requires confirmation), existing KCI invocations unchanged. Add research academic comparison/export commands using same HTTP paths. MCP acrawl_collect_academic gains optional fields preserving old calls; add acrawl_academic_estimate and read-only acrawl_academic_analysis.
UI: academic tab provider choice with source-specific key notice/limit/scope, OpenAlex usage preview and explicit account checkbox/confirmation. Add academic relationships page from academic dataset actions, multi-dataset selection, source/year/language/completeness tables, duplicate evidence and bounded relationship tables/visual with original document links and JSON/XLSX downloads. Do not describe OpenAlex as foreign-only or imply complete bibliography/fulltext collection. Existing KCI source labels fixed where hardcoded. No new dependencies.

## Task 3: Verification and documentation

Run targeted tests after each layer, one full regression once integration stabilizes, changed Python Ruff and changed JS syntax. Browser QA with synthetic datasets and mocked APIs; no user data mutation. Independent task review for Task1 and final phase diff review, fix covering findings and scoped re-review. Document official API conditions, usage opt-in, source/identity/coverage limits and remaining later roadmap.

## Ledger
- Preflight: clean checkout at cf5f9bb; phase1 completed (242 tests passed).
- Assumption: continue means implement approved phase2. Monitoring and semantic/media work stay later phases.
- Assumption: source comparisons avoid geographic inference; stable IDs only for relationship identities; DOI duplicates remain reviewable without deleting originals.
- Ruling: pair enumeration must be bounded before allocation. Coauthor/institution graphs select stable visible IDs first; total_edges counts pairs among selected nodes (total_edges_scope=selected_nodes). Counts and weights cover all selected works; omitted-node pairs are not enumerated. Cost if wrong: fewer visible connections, explicitly documented.
- Task1 implementation: 88adbf8; 117 targeted tests passed in 2.03s; independent review pending.
- Task2 integration: existing MCP regression plus new academic API/CLI/export checks, 19 passed in 32.35s. Changed JS syntax checks pass; new Python/test Ruff clean.
- Task1 review: PASS, no Important/Critical findings (task-1-review.md).
- Regression before final review fixes: 309 passed in 35.38s. New/core Python Ruff and changed JS syntax pass; existing app/CLI broad lint debt left unchanged.
- Browser QA (synthetic temporary server, external connections blocked): provider-specific KCI notice, OpenAlex anonymous default, exact 2-request/$0.002 preview, approved mock collection, partial dataset label, source comparison, coauthor view, duplicate original records, metadata evidence and URL scheme safety pass. No console errors. Screenshot .playwright-mcp/academic-qa.png (ignored artifact).
- Final review: Important jobs-list producer/consumer mismatch plus minor analyze-button width issue. Assigned one fix wave to original implementer; final verification pending. No real collections or account usage.
- [x] Task1 core implemented and reviewed.
- Final fix wave: b14620c; academic-only safe job summary and full-size analyze button, 21 API/MCP tests passed in 23.54s. Scoped re-review: both findings ADDRESSED, no new material breakage.
- Final regression: 311 passed in 28.38s. New/core modules and tests Ruff clean; five changed JS modules pass node --check; git diff --check clean. Existing whole-file app/CLI lint debt was not changed.
- Browser re-verification after server restart: completed partial collection appears once as its dataset, false zero-result row absent; analyze button width116px and labelFits=true; no console errors. Anonymous preview/cancel and explicit account/prepaid notice/cancel tested with mock collector and external Python connections blocked. No actual collections, model calls or account usage.
- Local implementation preserved on feat/research-evidence; no remote publishing or user-data changes. Temporary QA datasets/server are separate from the user's store.
- [x] Task2 integration complete.
- [x] Task3 verification/docs complete.
