"""Human review notes kept separate from newsletter prose and approval state."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from research_automation.models.draft import DraftArticle
from research_automation.pipeline.editorial_review import (
    MATERIAL_ISSUES,
    EditorialReviewResult,
)
from research_automation.utils.evidence import (
    ABSTRACT_CONTENT_LIMITATION,
    authoritative_publisher_text,
    evidence_basis,
    has_article_evidence,
    is_abstract_content,
    supporting_urls,
)
from research_automation.utils.evidence_selection import (
    select_factual_points,
    source_review_excerpts,
)


def newsletter_review_report(
    articles: list[DraftArticle],
    warnings: list[str],
    editorial: EditorialReviewResult | None = None,
    *,
    include_warnings: bool = True,
) -> str:
    lines = [
        "## Newsletter editorial review",
        "",
        "Generated draft: human editorial approval is still required.",
        "Research limitations and automatic review comments are non-authoritative reviewer notes. Check their assertions against the sources; they cannot establish new facts.",
    ]
    status = editorial.status if editorial else "disabled"
    lines.append(
        f"Automatic semantic status: {status}. A successful review is not proof that every claim is correct."
    )
    if status == "requires_human_review":
        lines.append(
            "Do not replace a saved newsletter with this unresolved candidate. The local draft remains available to edit."
        )
    for index, article in enumerate(articles, 1):
        research = article.external_research
        verified = bool(research and research.verified)
        publisher_text = authoritative_publisher_text(article)
        lines.extend(
            [
                "",
                f"### Story {index}: {article.title}",
                f"- Original publisher retrieval: {article.evidence_retrieval_status or 'unknown (legacy entry)'}",
                f"- Evidence basis: {evidence_basis(article)}",
                "- Supporting sources:",
            ]
        )
        lines.extend(f"  - {url}" for url in supporting_urls(article) if url)
        if verified:
            points = [fact.text for fact in research.facts]
            label = "Verified external source statements (retain their qualifications)"
        elif publisher_text:
            points = source_review_excerpts(publisher_text)
            label = "Publisher text excerpts for checking; the complete supplied text takes priority"
        else:
            points = select_factual_points(article.factual_points)
            label = "Derived Research Notes / metadata leads; check against the original source"
        lines.append(f"- {label}:")
        lines.extend(
            [f"  - {point}" for point in points] or ["  - No factual points available."]
        )
        gaps = list(article.research_limitations) + (list(research.limitations) if research else [])
        if is_abstract_content(article.evidence_retrieval_status):
            gaps.append(ABSTRACT_CONTENT_LIMITATION)
        if not has_article_evidence(article.evidence_retrieval_status, research):
            gaps.append(
                "Research hold: obtain a dated, usable source before editorial inclusion. No approval or rejection status has been changed."
            )
        elif not verified and not publisher_text:
            gaps.append(
                "Only derived notes or feed evidence are available; human source checking remains necessary."
            )
        lines.append("- Research gaps:")
        lines.extend(
            [f"  - {gap}" for gap in gaps]
            or ["  - No additional gap recorded; still inspect the cited source."]
        )
    if editorial:
        lines.extend(
            [
                "",
                "### Semantic findings",
                f"- Requests attempted: {editorial.requests}; corrected blocks: {len(editorial.corrections)}.",
            ]
        )
        for index, review in enumerate(editorial.reviews, 1):
            issues = [
                claim
                for claim in review["claims"]
                if claim["verdict"] in MATERIAL_ISSUES
            ]
            lines.append(f"- Review pass {index}: {len(issues)} material finding(s).")
            lines.extend(
                f"  - {claim['block_id']} / {claim['verdict']}: {claim['reason']}"
                for claim in issues
            )
    lines.extend(["", "### Warnings for the editor"])
    all_warnings = list(
        dict.fromkeys([*warnings, *(editorial.warnings if editorial else [])])
    )
    if include_warnings:
        lines.extend(
            [f"- {warning}" for warning in all_warnings]
            or ["- None recorded. This does not certify factual accuracy."]
        )
    else:
        lines.append(
            "See the newsletter validation warnings above, including any semantic failures."
        )
    lines.extend(
        [
            "",
            "Retrieval failure is not evidence of poor disclosure, transparency or governance.",
            "A generated draft, a draft requiring review and a human-approved final newsletter are different states. Only the editorial team can approve the final text.",
        ]
    )
    return "\n".join(lines) + "\n"


def save_review_candidate(
    base: Path,
    week_start: str,
    articles: list[DraftArticle],
    warnings: list[str],
    editorial: EditorialReviewResult,
) -> Path:
    """Keep each candidate and audit, including failures, without overwriting history."""

    run_dir = base / week_start / uuid4().hex[:12]
    run_dir.mkdir(parents=True, exist_ok=False)
    data = json.dumps(editorial.to_dict(), indent=2, ensure_ascii=False)
    (run_dir / "editorial_review.json").write_text(data, encoding="utf-8")
    (run_dir / "newsletter_candidate.md").write_text(
        editorial.content, encoding="utf-8"
    )
    (run_dir / "reviewer_summary.md").write_text(
        newsletter_review_report(articles, warnings, editorial), encoding="utf-8"
    )
    # Retain the existing latest-report location for existing users/scripts.
    (base / f"{week_start}_editorial_review.json").write_text(data, encoding="utf-8")
    return run_dir
