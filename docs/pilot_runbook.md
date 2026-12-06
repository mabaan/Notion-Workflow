# SOMA MATER supervised pilot: merge and operation

This runbook follows the review of `57d55db` plus the focused evidence-authority
fix on the same feature branch. Commands below are **instructions for later
approved actions**; preparing this document does not authorize a merge, paid
requests, Notion writes or production configuration changes.

## Evidence precedence and preserved properties

Drafting uses a fresh publisher body when supplied, otherwise verified external
source statements or the current factual Research Notes. Stored summaries, angles,
hooks and research/reviewer commentary are excluded from model factual context,
including optional review/correction. A model-generated limitation cannot supply
a signing date missing from the source. Correction findings identify affected
blocks; their narrative reasons are not fed back as evidence. The existing
mandatory correction recheck and human approval remain.

Stored publisher Notes take precedence even when no full body was persisted in
Notion. Such derived Notes still require human source review; their presence is
not independent verification of every claim. Missing usable evidence calls for
research or a hold rather than summary-based reporting. Human-edited properties
are preserved in Notion and in loaded objects, while being omitted from factual
prompt context. Human reviewer reports retain limitations, labeled non-authoritative.

## Publication window: editorial decision still needed

The existing ingestion gate enforces a rolling `ARTICLE_FRESHNESS_DAYS` lower
bound (seven days in the evaluated configuration), using UTC timestamps. That
gate does not enforce a Monday-to-Friday upper bound, or independently reject
future timestamps. Dataset assignment uses `current_workweek()`: Monday-Friday
calculated from the host's local date. The label is a grouping, not a publication
cutoff. Source date parsing does not replace the feed/Notion publication date.

Draft loading filters by Dataset Meeting relation and human selection status,
without an additional publication-date predicate. Consequently both Saturday
December 5 records could enter a dataset labeled November 30-December 4:

| Record | Stored publication timestamp (UTC) | Additional source timing |
| --- | --- | --- |
| Ecosystem carbon mapping | December 5, 10:12 | Explicit publisher online date December 5 |
| NetZero | December 5, 13:31 | Conference commenced December 2; alternative publication/signing day unknown |

SOMA must choose either a strict issue publication cutoff (hold/reassign these
items), or an issue that includes weekend arrivals with an accurate coverage
label. Agree the timezone, cutoff instant and which date governs secondary
coverage versus earlier announcements. A conference start does not replace the
publication date. No date policy was changed by the pre-merge fix. Do not mark
these records approved merely to bypass this decision.

## Merge, only after approval

Use a clean checkout. Compare the fetched feature SHA with the reviewed commit
in the merge-readiness report; stop if it has changed. Retain the merge commit
and previous main SHA for rollback. These commands create a merge commit so its
first-parent revert is explicit.

```powershell
if (git status --porcelain) { throw "Working tree must be clean" }
git fetch origin
if ($LASTEXITCODE -ne 0) { throw "Fetch failed" }
$pilotFeature = (git rev-parse origin/feature/editorial-factual-fidelity).Trim()
git log -1 --oneline $pilotFeature
# Verify the displayed SHA against the reviewed pushed fix before continuing.
git switch main
if ($LASTEXITCODE -ne 0) { throw "Switch failed" }
git pull --ff-only origin main
if ($LASTEXITCODE -ne 0) { throw "Main cannot fast-forward" }
$pilotBefore = (git rev-parse HEAD).Trim()
git merge --no-ff $pilotFeature -m "Merge supervised SOMA MATER editorial pilot improvements"
if ($LASTEXITCODE -ne 0) { throw "Resolve/review merge conflicts before continuing" }
.\.venv\Scripts\python.exe -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Post-merge tests failed; do not push" }
New-Item -ItemType Directory -Force .preview\pilot_handoff | Out-Null
$pilotMerge = (git rev-parse HEAD).Trim()
Set-Content -LiteralPath .preview\pilot_handoff\before_main_sha.txt -Value $pilotBefore
Set-Content -LiteralPath .preview\pilot_handoff\merge_sha.txt -Value $pilotMerge
git push origin main
if ($LASTEXITCODE -ne 0) { throw "Push failed; inspect remote before retrying" }
```

If main has advanced since the reviewed base (`8f5d17f`), inspect the integration
diff and test results before pushing. Do not delete the feature branch during the
pilot. The code changes take effect on import; metadata presentation/precedence
have no extra enable switch. Search and semantic review remain opt-in.

## Enable a small read-only pilot, only after paid-call approval

In a fresh PowerShell session, retain the configured provider/model and credentials.
Do not copy `.env.example` over `.env`. Have the editor select at most three
suitable existing rows as `Use in Newsletter`; SNS may additionally select `SNS
Only` rows, so review that selection too. Resolve the date-window issue first.
All eight rows were `New` in acceptance; no automated approval was applied.

```powershell
$env:EXTERNAL_RESEARCH_ENABLED = "true"
$env:EXTERNAL_RESEARCH_SEARCH_BUDGET = "4"
$env:EXTERNAL_RESEARCH_QUERIES_PER_ARTICLE = "2"
$env:EXTERNAL_RESEARCH_RESULTS_PER_QUERY = "5"
$env:EXTERNAL_RESEARCH_SOURCES_PER_ARTICLE = "2"
$env:NEWSLETTER_SEMANTIC_VERIFICATION_ENABLED = "true"
$env:NEWSLETTER_REVIEW_MAX_REQUESTS = "1"
$env:NEWSLETTER_AUTO_CORRECTION_ENABLED = "false"
$pilotPreview = ".preview\pilot_handoff\refresh_$(Get-Date -Format yyyyMMdd_HHmmss)"
.\.venv\Scripts\python.exe -X utf8 scripts\run_weekly_drafts_local.py --preview --refresh-evidence --output-dir $pilotPreview
```

This refreshes the **current workweek's approved records in memory**, shares
evidence across newsletter/SNS, and writes local drafts/reports. It does not
update Article Queue Notes, statuses, summaries, images or ingestion state. It
does not accept an arbitrary historical dataset ID; do not change the system
clock or production settings to reach an older issue. A stored-notes preview
omits `--refresh-evidence`; generation itself still uses the paid model.

These are normal CLI controls, not the acceptance harness's global physical
OpenAI request/spend guard. The search allowance applies per process, not per
week. Agree the pilot's cost budget and selection first; avoid repeated runs.
One verification request and automatic correction off are sufficient for initial
assistant feedback. Do not run another internal benchmark or historical backfill.

Read the raw draft and separate reviewer report before editing. Keep the original
output, record factual corrections and ask the research assistant about source
checking and editing effort. A positive model verdict is not human acceptance.

## Existing-record refresh and the eight-record migration

The reviewed local eight-record proposal is under
`.preview/final_acceptance_2026-12-06/proposed_in_place_updates.json`; its associated
HTML shows the proposed presentation. It is **a review artifact, not an executable
or idempotent migration**. It must not be bulk-replayed. It also predates this
prompt-context fix; regenerate/review its local draft context before application.

| Risk | Required handling after separate write approval |
| --- | --- |
| Concurrent human edits | Agree a quiet edit window for each page, and pause drafting while its Notes are being changed. Re-read page properties, all affected blocks and technical children immediately before writing. Compare property/content hashes and last-edit time with a fresh approved snapshot; stop on any mismatch. Notion offers no transaction here, so a read check cannot eliminate the remaining race. If a quiet window cannot be arranged, use in-memory refresh and defer migration. |
| Page identity and approval | Update the original page only. Use no create-page operation and no property patch. Preserve status, human summaries/angles, relations, title, URLs and unrelated block IDs. Review any human edits within the proposed Notes content instead of assuming a recognized heading proves ownership. |
| Partial append/failure | First copy the exact old Notes into review history and append the approved replacement. Read back nested metadata, facts and URLs before archiving anything. Record returned block IDs and a per-page checkpoint. An HTTP timeout may follow a successful append; inspect the page before retrying. |
| Publisher notes during interruption | Until cleanup finishes, old and new publisher bullets can both be active. The parser does not version publisher refreshes. Keep drafting paused until exactly the intended active Notes remain and their round trip has been checked. |
| Duplicate blocks | Reconcile by recorded IDs and exact approved payload hashes. Do not append again blindly, choose by position, or delete a block that a human changed. The existing external refresh marker helps identify that specific metadata, but does not make the entire eight-page plan idempotent. |
| Archive and unrelated content | Archive only the approved unchanged automation blocks after verifying history and replacement. Preserve unknown headings, unrelated toggles, comments and sibling blocks. A title/prefix match alone is insufficient deletion authority. |
| Restoration | Retain original IDs and full snapshots locally. If rollback is approved, archive only the migration-created IDs, unarchive the original IDs and verify properties/approvals and active parsed Notes. Reconcile any intervening human edits first; never replace the whole page from an old snapshot. |

Apply one page, verify its visible Notes and parser output, then proceed. Stop on
an unexpected state and reconcile the current page. There is no approved batch
executor in this repository. The pilot can proceed without this migration by
using `--preview --refresh-evidence`.

The existing external-only command below supports one record. It is appropriate
for NetZero after separate paid-call and write approval, and changes only the
marked nested external refresh metadata. It preserves properties and original
Notes as history; old visible bullets are not rewritten. It requires verified
alternative evidence and refuses publisher-only or failed results, so it is not
a Nature/all-eight migration tool. Apply the same quiet-window/concurrency
precautions; run only one writer per page. Do not include ADB in this pilot refresh.

```powershell
# Paid research preview only; no Notion write.
.\.venv\Scripts\python.exe -X utf8 scripts\backfill_article_evidence.py 42dc995b-3347-8192-8828-dd56e73a61f6
# After separate approval: re-researches and writes verified external metadata.
# This is a second paid run; it does not apply the preceding output from a file.
.\.venv\Scripts\python.exe -X utf8 scripts\backfill_article_evidence.py 42dc995b-3347-8192-8828-dd56e73a61f6 --apply
```

For successfully retrieved publisher articles, use the in-memory preview above
for the pilot. A persistent Notes rewrite requires the reviewed one-page process;
there is no general publisher-Notes `--apply` command. Do not overwrite the
human-edited Summary/Why It Matters/Angle properties to simulate one.

## Stop the pilot and revert, only after approval

Close the pilot PowerShell session to remove its runtime overrides. To disable
search/review immediately in that session:

```powershell
$env:EXTERNAL_RESEARCH_ENABLED = "false"
$env:NEWSLETTER_SEMANTIC_VERIFICATION_ENABLED = "false"
$env:NEWSLETTER_AUTO_CORRECTION_ENABLED = "false"
```

This changes no `.env` file. Feature flags do not undo code or Notes. If a code
rollback is approved after the documented merge, make a normal revert commit:

```powershell
if (git status --porcelain) { throw "Working tree must be clean" }
git switch main
git pull --ff-only origin main
if ($LASTEXITCODE -ne 0) { throw "Inspect main before reverting" }
$pilotMerge = (Get-Content -LiteralPath .preview\pilot_handoff\merge_sha.txt).Trim()
git show --no-patch --format="%H %P %s" $pilotMerge
# Verify this is the pilot merge and its first parent is the recorded prior main.
git revert -m 1 $pilotMerge
if ($LASTEXITCODE -ne 0) { throw "Review revert conflicts before continuing" }
.\.venv\Scripts\python.exe -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Revert checks failed; do not push" }
git push origin main
```

A Git revert does not undo Notion edits. If migration was applied, restore the
page blocks through the approved per-page restoration process first, then verify
the reader before using older code. Older revisions may not read nested metadata;
do not make evidence inaccessible by treating Git rollback as a data rollback.
Do not reset shared history or restore whole pages indiscriminately.

## Future discovery consideration, not implemented

ADB's current failure is understood: the bounded generated-query results did
not contain `adb.org`; all returned alternatives were the original publisher or
outside the conservative source policy. No source reached date verification.
Even the existing ten-result sensitivity check failed. This does not establish
whether the official page is unindexed or simply ranked outside those windows.

Institution-targeted fallback queries, derived generally from article entities
and the existing official-domain policy, are a possible later improvement. Any
such change should retain request limits, exact source support and event/date
checks. Do not inject a remembered article URL, broaden the allowlist or add a
provider to force this case through. No further ADB search was performed in the
pre-merge review. Research-assistant feedback comes before any new development.
