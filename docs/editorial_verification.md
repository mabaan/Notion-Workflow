# Newsletter factual verification

Newsletter verification is optional and disabled by default. It reviews one whole
newsletter in a single request, using story-scoped evidence and including the
welcome, teasers, headlines, body, perspective and closing. It distinguishes direct
facts, faithful paraphrases, grounded analysis, unsupported premises, lost
qualifications, contradictions and unresolved claims. Ordinary connective prose
does not need a source citation.

The feature supports an editor's review. A model's `verified` result is a successful
automated assessment, not proof of entailment or publication approval. Phase 3 live
testing found false negatives even with GPT-4.1. Keep human editorial acceptance.

## Configuration

Set these variables in the shell for a controlled preview. Do not change the
production `.env` to try the feature.

| Variable | Default | Limit / behavior |
| --- | --- | --- |
| `NEWSLETTER_CONTACT_URL` | empty | Optional current editor-confirmed contact URL; no historical link is assumed |
| `NEWSLETTER_SEMANTIC_VERIFICATION_ENABLED` | `false` | Enables the review and newsletter save gate |
| `NEWSLETTER_AUTO_CORRECTION_ENABLED` | `false` | Enables one targeted correction if findings exist |
| `NEWSLETTER_REVIEW_MODEL` | empty | Inherits `LLM_MODEL`; may select a separate reviewer |
| `NEWSLETTER_REVIEW_MAX_REQUESTS` | `3` | 1–3 requests per newsletter, including recheck |
| `NEWSLETTER_REVIEW_MAX_INPUT_BYTES` | `150000` | 1000–200000 UTF-8 bytes of reference JSON per request |
| `NEWSLETTER_REVIEW_MAX_OUTPUT_TOKENS` | `8000` | 500–16384 output tokens per request |
| `NEWSLETTER_REVIEW_TIMEOUT_SECONDS` | `90` | 1–180 seconds per request; SDK retries disabled |
| `NEWSLETTER_REVIEW_MAX_CORRECTIONS` | `1` | 0–1 automatic correction passes |

Verification only costs one request. A correction requires two further requests:
one to patch affected blocks and one to recheck the complete candidate. If the
request limit cannot accommodate both, the original remains available for human
review. There is no second automatic correction. Disabling semantic verification
also disables automatic correction.

```powershell
$env:NEWSLETTER_SEMANTIC_VERIFICATION_ENABLED = "true"
$env:NEWSLETTER_AUTO_CORRECTION_ENABLED = "true"
$env:NEWSLETTER_REVIEW_MODEL = "gpt-4.1"
.\.venv\Scripts\python.exe scripts\run_weekly_drafts_local.py --preview --help
```

Use the documented preview arguments in
[external research](external_research.md). A cached preview needs no additional
source discovery. A preview that refreshes evidence can make paid enrichment and
external research requests under those stages' own settings. Review limits cover
only the new verification/correction stage, not initial drafting, retrieval,
images, ingestion or social generation.

## Evidence and attribution

Verified external facts retain their verbatim source wording and supporting URLs.
Their original publisher retrieval status remains separate. External source facts
take priority over generated summaries and angles. Classification tags do not
establish beneficiaries or regional constraints.

When a read-only evidence refresh has retrieved publisher text, the newsletter
serializer and reviewer receive a bounded 12000-character excerpt. Derived
enrichment is omitted in that case so it cannot override source caveats. The
excerpt is ephemeral and not persisted into Notion Research Notes. Longer source
qualifications outside the excerpt still need human checking.

Existing queue records normally contain derived Research Notes without the full
publisher text. A semantic comparison with those notes cannot detect every error
introduced during enrichment. Such records, and metadata-only records, explicitly
require human source review even if the model clears every claim. This restriction
applies only when the opt-in semantic stage is enabled. Source refresh currently
supplies raw text in local previews; this change does not add automatic retrieval
or historical backfills to the normal write workflow.

Every material draft block must be assessed. Quotes must match the actual draft,
evidence IDs must exist, and story claims cannot borrow another story's evidence.
Missing or reordered source attribution stops review before a paid request.
Deterministic funding and signature-date findings cannot be overridden by a
positive model verdict. These guards are conservative and cannot replace reading
the source: signature-date matching recognizes common English `signed … on DATE`
forms, and the existing financing guard targets verified external up-to amounts.

## Correction and failure behavior

Correction patches can change only flagged blocks. Other paragraphs remain byte
for byte intact. URLs, image URLs, tags, story count, three body paragraphs and one
perspective are protected. Word-count targets remain 65–100 per body paragraph,
210–270 total and 65–100 for the perspective; shorter sparse stories produce
advisory warnings. Length alone cannot establish editorial acceptance.

Incomplete coverage, invalid JSON, provider failure, a limit being reached, an
invalid patch or remaining material findings produce `requires_human_review`.
An unsuccessful recheck can retain a corrected local candidate for inspection,
but cannot replace a saved newsletter. With verification enabled, the normal
workflow leaves existing newsletter content and its status untouched on failure.
The original, candidate, findings, patches, warnings and usage are saved locally
under `.preview/weekly_drafts/`. Preview mode saves
`newsletter_editorial_review.json` alongside the newsletter. These artifacts may
contain private draft/source text and remain ignored by Git.

Each normal review run now also retains an editable candidate and a concise
reviewer summary in `.preview/weekly_drafts/<week>/<run>/`, preserving previous
attempts. The latest JSON location is retained. Preview's existing summary/report
contains the separate reviewer notes, including provenance, qualified figures,
research holds and optional semantic findings. It is never inserted into newsletter
prose. See the [handoff guide and acceptance checklist](editorial_handoff.md).

Human-approved article selection remains mandatory for normal newsletters.
Social drafting and image insertion retain their existing behavior. This stage
does not add a second review or correction loop to those workflows.

## Cost and operational limits

Reports record tokens, request count, model and estimated cost. Standard rates are
estimated for GPT-4.1-mini ($0.40 input / $0.10 cached input / $1.60 output per
million tokens) and GPT-4.1 ($2 / $0.50 / $8). See the official
[GPT-4.1](https://developers.openai.com/api/docs/models/gpt-4.1) and
[GPT-4.1-mini](https://developers.openai.com/api/docs/models/gpt-4.1-mini) model
pages; rates and billing can change. Other models report tokens and unknown cost.
An 8000-token output cap is a ceiling, not a token target. Large newsletters may
return incomplete assessments; these fail closed rather than silently skipping
stories. There is no automatic splitting into unbounded extra calls.

The Phase 3 evaluation additionally used a separate local transport ledger with
15-request and $0.50 hard ceilings, reserving worst-case input/output cost before
each physical request. That evaluation-only spending cap is not a production
billing control. Runtime configuration bounds calls, input size, output and
timeouts; use provider/project spending controls for operational dollar budgets.

Offline regression tests use captured Phase 2 failure cases with mocked verdicts.
They establish routing, correction boundaries, preservation and failure behavior;
they do not measure a live model's semantic accuracy. Read the ignored Phase 3
manual review before recommending a production rollout.
