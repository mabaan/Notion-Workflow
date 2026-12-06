# SOMA MATER editorial handoff

This is a human-assisted research and drafting workflow. Article approval selects
eligible inputs; it does not approve the generated wording. The team approves the
final newsletter after checking claims, sources and editorial quality.

See [the supervised pilot runbook](pilot_runbook.md) for the pre-merge fixes,
publication-window decision, migration precautions, exact opt-in commands and
rollback instructions. These are future operator instructions, not rollout approval.

## Evidence and house style

Rich sources can supply up to 12 distinct points within 360 words per story;
sparse sources may supply very few or none. External points remain complete
verbatim source statements, at most 55 words and 400 characters each. Source
eligibility, extraction, event checks, conflicts and request limits remain intact.
No extra model pass or provider was added.

Scientific HTML extraction prefers labeled abstracts, results and discussion to
bibliographies. Publisher genre metadata accompanies enrichment and drafting.
An accessible abstract with no supplied body is labeled `abstract_only`, and
optional semantic review still requires human review after a positive verdict.
Review articles, corporate features and routine conference attendance require an
identifiable new substantive development to qualify as news; recent publication
alone does not establish novelty. This guidance uses the existing enrichment
request and needs live editorial acceptance testing.

Final selection applies a small event-diversity preference among comparable
candidates sharing a distinctive named conference, summit, forum or expo. It is
not a duplicate decision or hard cap: substantive distinct announcements retain
their quality advantage, and scarce alternatives may leave event concentration
unchanged. Name detection is heuristic and can miss variant event names.

Queue writes normalize generated topics to the existing options read from the
Article Queue schema. Known spelling/wording variants use an existing label;
unknown labels are omitted with a warning. Existing overlapping options remain
untouched and still need an owner decision before any taxonomy cleanup.

Selection keeps a central point, reserves room for qualifications, history,
implementation, scope, measured outcomes and business/policy detail, then fills
remaining space in source order. Exact duplicates are removed. These heuristics
cannot reliably recognize semantic repetition or select facts the existing model
never returned. Its verification prompt now requests diverse source details in
the same single request. Full publisher bodies are not stored in Notion.

Historical IsDB projects and combined value belong to past cooperation, not the
new up-to target. Metro capacities remain planned increases; delivery starts do
not establish completion. RCRC survey findings need survey attribution. Tags
classify topics without establishing achieved outcomes. Adequate publisher text
already available in a refresh remains authoritative over derived enrichment;
inadequate original text cannot override verified external facts.

The prompt supplies the house welcome, company description, sign-off and hashtag
conventions from NL112–NL116. `NEWSLETTER_CONTACT_URL` defaults to empty: only set
it after the editor confirms a current destination. Historical PDF links are not
automatically reused. The closing promises no future SOMA activities. Actual
model compliance with the template still needs pilot review. Paragraph targets
are unchanged: 65–100 per body paragraph, 210–270 total, 65–100 for the perspective.

## Recommended configuration

Keep production settings unchanged until SOMA accepts a bounded pilot. Defaults
keep fallback, semantic review and automatic correction off. Retain the existing
provider/model configuration; no additional model is needed. See
[external research](external_research.md) and [optional verification](editorial_verification.md).

For the first pilot, use fallback in a read-only evidence preview with a small
search allowance. Keep automatic correction off. Semantic review is optional
assistance; if separately authorized, start with verification only and
`NEWSLETTER_REVIEW_MAX_REQUESTS=1`. A positive verdict is not certification. If
correction is enabled later, keep its one-pass maximum and three-request budget
so a mandatory recheck can finish.

## Read-only preview

These commands are for a **later authorized pilot**. They were not run live in
Phase 4. Read-only means no Notion/status/ingestion-state writes, not free usage:
generation, enrichment and optional research can incur charges.

1. Confirm the intended Dataset Meeting exists and the team has selected records.
   Normal newsletters require `Use in Newsletter`; `Rejected` records stay excluded.
   SNS retains its existing selection rules.
2. Open a fresh PowerShell session in the repository. A stored-notes preview:

   ```powershell
   $env:EXTERNAL_RESEARCH_ENABLED = "false"
   $env:NEWSLETTER_SEMANTIC_VERIFICATION_ENABLED = "false"
   $env:NEWSLETTER_AUTO_CORRECTION_ENABLED = "false"
   .\.venv\Scripts\python.exe -X utf8 scripts\run_weekly_drafts_local.py --preview --output-dir .preview\pilot_week_1_notes
   ```

3. Once refresh costs are authorized, enable bounded fallback in that shell
   without changing `.env`:

   ```powershell
   $env:EXTERNAL_RESEARCH_ENABLED = "true"
   $env:EXTERNAL_RESEARCH_SEARCH_BUDGET = "4"
   $env:EXTERNAL_RESEARCH_QUERIES_PER_ARTICLE = "1"
   $env:EXTERNAL_RESEARCH_SOURCES_PER_ARTICLE = "2"
   .\.venv\Scripts\python.exe -X utf8 scripts\run_weekly_drafts_local.py --preview --refresh-evidence --output-dir .preview\pilot_week_1_refreshed
   ```

4. Read the printed paths. The newsletter file contains only prose.
   `preview_summary.md` or `evidence_report.md` includes the separate reviewer
   summary: original retrieval, basis, source URLs, figures/qualifications, gaps,
   warnings and optional semantic findings. Inspect `newsletter_editorial_review.json`
   when review is enabled. Local source excerpts are aids, not newly verified facts.
5. Resolve gaps or hold the story. Jazan remains on hold until a dated source
   establishes the support total's timeframe and new/cumulative nature. Retrieval
   failure establishes no disclosure, transparency or governance failure.
6. Edit a copy, preserve the original output and record factual corrections. The
   editor approves final text through the existing process. No new database or
   automatic approval step is introduced.

For offline checks run `python -m pytest -q`. Local Phase 4 artifacts under
`.preview/phase4_2026-12-06/` contain rendered contexts and mocked verification
replays, not newly generated newsletters.

## Draft states and failure handling

| State | Meaning | Researcher action |
| --- | --- | --- |
| Generated draft | Model output from approved inputs; review may be disabled | Check sources and edit |
| Requires human review | Source gap, failed/incomplete review or remaining issue | Keep candidate, resolve or hold |
| Automated review completed | No remaining issue identified by that stage | Still inspect and accept editorially |
| Human-approved final | Team has approved actual final wording | Follow the team's existing publishing process |

Optional review failure preserves the saved Notion newsletter and status. Each
normal review run retains its candidate, original/correction audit and summary
under `.preview/weekly_drafts/<week>/<run>/`; the existing latest JSON path remains.
Candidates survive failed reviews and repeated runs. Preview saves the candidate
and optional JSON; use unique output directories for separate attempts. SNS and
image workflows retain their existing paths. Nothing automatically publishes text.

## Human acceptance checklist

- Confirm eligible input status and distinguish publisher evidence from fallback.
- Check material amounts, dates, scope, denominators and status against each
  source, including headline and teaser premises.
- Separate targets from commitments/disbursements, planned capacity from operating
  results and article dates from event/study dates.
- Give three body paragraphs distinct reporting purposes. Remove repetition,
  generic regional claims and unnecessary defensive caveats.
- Make the perspective practical and story-specific, with supported premises.
  Remove promises and criticism inferred from retrieval limitations.
- Check house copy, questions, sign-off, tags, configured contact and image relevance.
- Resolve material warnings or hold the item. Sparse evidence can justify shorter prose.

## Weekly pilot with the research assistant

Use two or three weekly selections with a named assistant and editor. Compare
against ordinary work with similar story counts and evidence difficulty. Record
onboarding time separately, retaining both onboarding and recurring measurements.

For each story record source-checking minutes, editing minutes and total elapsed
work, plus material factual, qualifier/status and attribution corrections,
unsupported-context removals, repeated-fact edits and held items. Record costs,
review failures/false alarms and useful source details the editor had to add.

Compare medians and ranges; include source checking and corrections so drafting
speed cannot conceal extra review work. Ask whether the summary made sources and
gaps easier to inspect and whether the perspective adds a useful observation.
Agree acceptance with SOMA: no unresolved material claims, preserved qualifications
and approvals, acceptable style and demonstrated lower total effort. Offline
tests establish retention and safeguards, not live writing quality or time savings.
