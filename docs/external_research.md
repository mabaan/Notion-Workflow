# External research and newsletter depth

The external research feature defaults to off. Normal publisher retrieval runs
first at detailed enrichment opportunities. Adequate extracted or feed-provided
text skips fallback. Failed, blocked, insufficient, unsupported or unavailable
publisher evidence can trigger research when enabled. RSS pool classification
receives no additional search calls.

## Configuration and provider access

| Environment setting | Default | Bounds and purpose |
| --- | --- | --- |
| `EXTERNAL_RESEARCH_ENABLED` | `false` | Enables fallback |
| `EXTERNAL_RESEARCH_SEARCH_BUDGET` | `8` | 0–100 Web Search attempts per run |
| `EXTERNAL_RESEARCH_QUERIES_PER_ARTICLE` | `2` | 1–2 searches per selected article |
| `EXTERNAL_RESEARCH_RESULTS_PER_QUERY` | `5` | 1–10 results considered per query |
| `EXTERNAL_RESEARCH_SOURCES_PER_ARTICLE` | `3` | 1–3 source retrieval/verification attempts per article |
| `EXTERNAL_RESEARCH_TIMEOUT_SECONDS` | `15` | 1–60 seconds per search/source HTTP operation |
| `EXTERNAL_RESEARCH_MAX_RESPONSE_BYTES` | `1000000` | 1,000–2,000,000 decoded response bytes |

The feature reuses `BRAVE_SEARCH_API_KEY` and the existing Brave client. Its Web
Search budget is additional to discovery's `BRAVE_MAX_REQUESTS_PER_RUN`. Failed
search attempts consume budget. A quota, entitlement or rate-limit response
disables additional Web Search attempts for that run. Missing credentials,
timeouts, malformed responses and empty results leave an explanatory limitation.
Article, query and source caches live in memory for one run. Nothing is written
to the ingestion deduplication store by preview or research alone.

The client calls `GET /res/v1/web/search` and reads `web.results`. Basic search
uses no optional plan-specific features. An account's entitlement requires an
authorized live check. No new provider subscription is mandatory. Endpoint,
authentication and response shape follow the provider documentation.
[Brave Web Search documentation](https://api-dashboard.search.brave.com/documentation/services/web-search)

## Verification and limits

Queries retain the headline's entities, amounts and event wording, removing the
publisher suffix. The first query requests an official announcement without a
month constraint, so earlier primary coverage is discoverable across a month
boundary. The second includes the coverage month/year when known and runs only
when the initial search has no useful
facts and article/run limits allow it.

Candidates are ordered by recognized official sources, established reporting,
then public academic institutions. The conservative source policy is defined in
`pipeline/external_research.py`. Unknown hosts and the original URL are skipped.
Public HTML retrieval uses the existing extractor, its 300-character adequacy
threshold and a 12,000-character text ceiling. Explicit HTML/JSON-LD publication
metadata accompanies source text during event verification. Paragraph boundaries
are preserved so adjacent HTML blocks cannot fuse factual sentences. Access restrictions produce a
failed source attempt. Search snippets supply discovery clues and establish no
accepted factual points.

Obvious entity and keyword collisions are rejected before model verification.
One bounded model call per retrieved candidate checks event identity, entities,
event type, timeframe, location and distinctive details. It compares previous
accepted facts for discrepancies. Each verification call has a 45-second timeout,
a 2,500-token output ceiling and SDK retries disabled. Existing enrichment and
draft generation retain their existing API settings. External research adds no
correction loop; [optional newsletter verification/correction](editorial_verification.md)
is a separate opt-in stage.

The existing verifier selects IDs from a bounded list of complete source
statements; the application resolves those IDs to exact text. Legacy `facts`
responses remain readable. Honorifics such as `Dr.` do not split a statement,
and an adjacent announcement dateline is retained when it fits the same limits.
Deterministic
checks require exact source support and sentence boundaries so a statement cannot
drop an opening qualifier such as “up to.” Each source and the combined story
contribute at most 360 words, each point at most 55 words and 400 characters, and
a story at most 12 facts. Rich sources can justify 8–12 useful points; sparse
sources have no minimum. Diversity selection reserves room for qualifications,
history, implementation, scope, measured outcomes and business/policy details
before filling remaining space in source order. Exact duplicates are removed;
semantic repetition still needs model/editor judgment. Identical facts can retain
several corroborating URLs. Conflicting sources remain quarantined for human review.
Unknown implementation details remain unknown.

Event verification still depends on a model judgment. Announcement dates and
future implementation dates are evaluated separately, and additional details
absent from the original metadata are distinguished from contradictions. The conservative domain
policy, exact-sentence rule, English matching and date requirements can reject
useful coverage. The extractor currently handles HTML. These limits favor a
cautious metadata draft when research cannot establish adequate evidence.
Advisory numerical and status checks assist human review and cannot prove all
draft claims correct.

## Research Notes and downstream use

Machine-readable JSON is nested under a closed-by-default Notion toggle titled
**Technical metadata (automation only)**. Visible notes retain facts, supporting
URLs and research limitations. Derived implications are labeled as analysis;
missing-evidence statements are separated from factual points. Readers fetch the
toggle's children, join split rich-text items and still accept legacy top-level
JSON. No additional database property is required. Existing live records are not
automatically migrated.

Bounded diagnostics record queries, returned URLs, request count, retrieval
status, publication metadata, extracted-text hash, six event checks and evidence
selection/rejection counts. They survive in the technical metadata and local
candidate audit, including for unselected candidates. They are excluded from
model evidence context. Full source bodies and raw provider exceptions are not
added to Notion or candidate audits. A missing historical trace cannot establish
why an earlier run failed.

Explicit `dcterms.date` and scientific citation publication metadata are parsed;
modified dates are not substituted. A date in an event statement can establish
event timing without establishing source publication timing. All six event
checks must still explicitly pass, with no unresolved conflicts. An earlier
primary announcement alone neither proves nor invalidates an event match.

No database property changes are required. The original URL, source relation and
publisher retrieval status retain their existing meaning. Research Notes show
the publisher, evidence basis, concise facts with source URLs, alternative
sources, known publication dates and research limitations. A bounded JSON code
block preserves structured attribution for the reader. Complete article bodies
are kept out of Research Notes.

The same bounded allowance survives enrichment, Notes and reads rather than being
truncated to eight. Full publisher bodies remain excluded from Notion.

The evidence basis is one of Publisher article extracted, Publisher abstract only,
Publisher feed content, External sources verified, Metadata or snippet only,
and No usable evidence.
An AGBI fetch failure can therefore coexist with External sources verified.

Newsletter and social prompts receive the same verified facts and supporting
URLs. Supporting alternative URLs are required in Sources. An original publisher
link, if included, needs an explicit discovery-origin label. External numerical
validation checks the verified facts instead of relying on a potentially stale
summary. Legacy Research Notes continue to parse.

Generated limitations and diagnostics are retained for human review but excluded
from enrichment, subsequent-source verification and draft factual context.
Stored summaries/angles/hooks cannot supply independent claims; current publisher
Research Notes take precedence even without a persisted full body. Optional
review/correction uses source evidence rather than a reviewer's narrative reason.
See [pilot operation and migration limits](pilot_runbook.md).

## Safe local validation and preview

These commands use fixtures and mocks and make no external requests.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest -q tests\test_external_research.py tests\test_newsletter_editorial_depth.py
.\.venv\Scripts\python.exe -X utf8 scripts\demo_external_research.py
```

The demonstration prints the insufficient AGBI notes, the externally corroborated
notes and illustrative newsletter text. Fixtures are synthetic examples based on
the supplied brief. They establish offline behavior only. The sample's three
body paragraphs measure approximately 74, 80 and 82 words, with a 77-word
perspective. See `tests/fixtures/isdb_ifad_research.json` and
`tests/fixtures/isdb_ifad_newsletter.txt`.

After authorization for paid calls, this preview refreshes the current week's
approved articles in memory, shares research across newsletter and social
selections, and saves local drafts and an evidence report under `.preview/`.
It reads Notion and leaves records, approval statuses and image state intact.

```powershell
$env:EXTERNAL_RESEARCH_ENABLED = "true"
$env:EXTERNAL_RESEARCH_SEARCH_BUDGET = "4"
.\.venv\Scripts\python.exe -X utf8 scripts\run_weekly_drafts_local.py --preview --refresh-evidence
```

Read-only preview and ingestion dry-run modes can incur search/model charges.
No live preview or backfill was performed during this implementation.

## Individual existing records

The individual-record command validates membership in the configured Article
Queue, retrieves the original publisher and researches fallback evidence. By
default it prints results. It can incur provider charges even without `--apply`.

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts\backfill_article_evidence.py EXISTING_PAGE_ID
```

After reviewing the result and authorizing writes, add `--apply` to upsert one
automation-marked JSON research block inside the technical toggle. It requires verified alternative evidence.
Existing properties, approval, URL, source relation and all other page content
are preserved. The original Research Notes remain as history, and the reader
uses the managed refresh for current evidence. Editors can inspect its original
status, source list, facts and qualifications together.

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts\backfill_article_evidence.py EXISTING_PAGE_ID --apply
```

Retries read the managed block ID before appending and update its nested code in
place. An authorized refresh of legacy marked metadata appends the replacement
toggle before removing the old code, preserving evidence across an interrupted
migration. Only explicitly marked refresh blocks are cleaned up; human siblings
are preserved. A
retry also removes duplicate blocks carrying the exact automation marker. The
Notion API has no cross-client transaction for concurrent appends, so run one
backfill command per page at a time.

## Editorial targets and human references

The prompt keeps the introduction, teaser questions, sign-off, headline, tag line,
three body paragraphs, perspective, sources and automatic image placement.
Body paragraphs develop the event, concrete details and wider supported
significance. Perspectives examine practical decisions and uncertainty.

Targets are 65–100 words per body paragraph, ideally 75–85, and 210–270 words for
the complete body. One perspective generally uses 65–100 words. Sparse evidence
justifies shorter writing. The validator reports paragraph, total-body and
perspective counts per story, along with missing labels or extra tag lines.
Headings, hashtags, image markdown, source links and perspective text are excluded
from body counts. Blank lines separate prose paragraphs, and wrapped lines stay
in the same paragraph. Social scripts receive their existing checks.

Five supplied PDFs, NL112–NL116, were reviewed locally. NL112's appended AI draft,
beginning “Welcome to this week's SOMA MATER,” was excluded. Approximate counts
use whitespace words with PDF line-wrap hyphenation joined. Perspective counts
combine any layout-separated prose belonging to that story.

| Reference | Three story body totals | Mean body paragraph words | Perspective words per story |
| --- | --- | --- | --- |
| NL112 | 219, 204, 224 | 71.9 | 71, 66, 92 |
| NL113 | 229, 218, 203 | 72.2 | 125, 64, 93 |
| NL114 | 205, 200, 219 | 69.3 | 74, 77, 79 |
| NL115 | 175, 268, 195 | 70.9 | 89, 116, 83 |
| NL116 regular news stories | 229, 260 | 81.5 | 77, 67 |

Across 42 regular-news body paragraphs, the approximate mean is 72.6 words with
a 49–102-word range. Fourteen perspectives average 83.8 words, ranging from 64 to 125. The
requested targets preserve the reference depth while allowing shorter articles.
The references repeatedly connect costs, implementation, policy and regional
business exposure across several attributed sources. Their factual claims were
used only to assess editorial style. NL116's first item promotes a SOMA report
using two substantive paragraphs and a report link, so its format is excluded
from regular-news paragraph calibration. The existing targets remain appropriate.
Local PDFs and extracted full text are excluded from
the implementation files.
