# Pre-merge readiness: supervised SOMA MATER pilot

Review base: `57d55db`, branch `feature/editorial-factual-fidelity`.

**Recommendation:** merge the focused fix after approval and proceed to research
assistant feedback through a small supervised preview. Keep the eight-record
batch migration on hold for fresh snapshots and a separately approved one-page
application procedure. Publication dates require an editorial decision before
approving the affected inputs. This review does not authorize rollout or certify
model-generated prose.

| Concern | Finding and action |
| --- | --- |
| Commentary promoted to facts | Fixed. Generated limitations are excluded from enrichment, later source verification and draft/review evidence. Correction receives issue locations/verdicts, not reviewer narrative reasons. Human reports retain clearly labeled commentary. The NetZero event-start/signing-day error is covered by regressions. |
| Stale stored enrichment | Fixed. Fresh publisher text takes priority; without it, current factual Notes override summaries, angles and hooks for publisher-backed records as well as external research. Summary-only/blocked records cannot fill missing facts. Refresh/backfill no longer pass a stored summary as an original RSS excerpt. No human property is rewritten. |
| Numerical and date checks | Fixed. Summaries cannot corroborate numeric claims; signature checks use the same source/Notes evidence basis. Missing/unverified evidence still requires human source review. |
| Weekly dates | Existing rolling seven-day freshness is separate from Monday-Friday dataset labels. Draft loading uses dataset relation plus human approval, not a publication-date filter. NetZero and carbon mapping are dated December 5 in a dataset ending December 4. No date policy was changed. The editor must choose strict cutoff/reassignment or accurately labeled weekend coverage, including timezone and governing source date. |
| Eight-record migration | Reviewed offline against cached snapshots and parser output. Page identities, empty property patches and claim URLs are preserved in the intended final state. The raw operation list is not safe for blind bulk replay: concurrent edits, ambiguous append success, publisher fact mixing and duplicate cleanup require the documented quiet window, snapshots, per-page checkpoints and read-back before archive. No migration was applied. |
| ADB search | No further requests. The known failure is candidate discovery within bounded result windows plus source-policy exclusion, before date verification. Institution-targeted queries are documented as a possible future change only. |
| Merge, pilot and rollback | [Exact PowerShell commands and configuration](pilot_runbook.md). Code needs no additional enable flag; search/review remain opt-in, correction stays off for the pilot. Read-only evidence refresh and the external-only write command are distinguished. Git rollback and Notion restoration are separate. |

Validation: **914 tests passed, 1 optional Scrapling benchmark skipped**, with real
network connections disabled. New regressions cover the NetZero limitation,
commentary-free review/correction, publisher Notes loaded from Notion without a
persisted body, stale numeric claims, human property preservation and unverified
metadata. Cached replay of all eight proposed final states passed; five actual
NetZero source statements and their URLs survived. No paid APIs or Notion access
were used in this review. Production `.env` and ingestion-state hashes match the
prior acceptance snapshot. Local evidence is under
`.preview/premerge_review_2026-12-06/`.

No new agents, models, providers, verification stages or date-selection policy
were added. Input isolation reduces the identified contamination paths; it does
not make model prose infallible. Retain human input and final-copy approval.
The next milestone is the research assistant's feedback on source checking,
editing and usefulness, rather than another internal evaluation run.
