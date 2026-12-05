"""Newsletter-only paragraph measurements and sparse-evidence editorial warnings."""

from research_automation.models.draft import DraftArticle
from research_automation.pipeline.draft_validation import (
    newsletter_paragraph_counts,
    validate_newsletter_draft,
    validate_social_draft,
)


def story(body_words=(80, 80, 80), perspective_words=80):
    paragraphs = [" ".join(["Evidence"] * words) + "." for words in body_words]
    return "\n\n".join(
        [
            "## An editorial headline 900",
            "#FoodandWaterSecurity #NetZeroTransition",
            "![Image 1234](https://example.org/image-444.jpg)",
            *paragraphs,
            "SOMA's Perspective:",
            " ".join(["Analysis"] * perspective_words) + ".",
            "Sources:",
            "https://example.org/source-9999",
        ]
    )


def article():
    return DraftArticle(
        "Selected article",
        "Publisher",
        "https://example.org/source-9999",
        factual_points=["Supported facts."],
        evidence_retrieval_status="extracted",
    )


def test_exactly_three_body_paragraphs_exclude_all_non_body_content():
    counts = newsletter_paragraph_counts(story())
    assert counts.body_words == (80, 80, 80)
    assert counts.perspective_words == (80,)
    assert counts.tag_lines == counts.perspective_labels == 1
    warnings = validate_newsletter_draft(story(), [article()])
    assert not any("words" in warning or "paragraph" in warning for warning in warnings)


def test_short_and_long_paragraphs_warn_without_mutating_sparse_draft():
    content = story((20, 130, 20), 20)
    warnings = validate_newsletter_draft(content, [article()])
    assert any(
        "paragraph 1" in w and "20 words" in w and "avoid padding" in w
        for w in warnings
    )
    assert any("paragraph 2" in w and "130 words" in w for w in warnings)
    assert any("SOMA's Perspective has approximately 20" in w for w in warnings)
    assert newsletter_paragraph_counts(content).body_words == (20, 130, 20)


def test_multiple_articles_are_evaluated_separately():
    warnings = validate_newsletter_draft(
        story() + "\n\n" + story((20, 20)), [article(), article()]
    )
    assert any("story 2" in w and "found 2 body" in w for w in warnings)
    assert not any("story 1" in w and "words" in w for w in warnings)


def test_perspective_inline_bold_label_and_wrapped_paragraphs():
    content = story().replace("SOMA's Perspective:\n\n", "**SOMA's Perspective:** ")
    content = content.replace(
        "Evidence Evidence Evidence", "Evidence Evidence\nEvidence", 1
    )
    counts = newsletter_paragraph_counts(content)
    assert counts.body_words == (80, 80, 80)
    assert counts.perspective_words == (80,)


def test_missing_perspective_and_extra_tags_are_structural_warnings():
    content = (
        story()
        .replace("SOMA's Perspective:", "Other analysis")
        .replace(
            "#FoodandWaterSecurity #NetZeroTransition",
            "#FoodandWaterSecurity\n#NetZeroTransition",
        )
    )
    warnings = validate_newsletter_draft(content, [article()])
    assert any("hashtag lines" in w for w in warnings)
    assert any("expected one SOMA's Perspective" in w for w in warnings)


def test_perspective_and_source_headings_are_excluded_from_story_boundaries():
    content = (
        story()
        .replace("SOMA's Perspective:", "## SOMA’s Perspective")
        .replace("Sources:", "## Sources")
    )
    warnings = validate_newsletter_draft(content, [article()])
    assert not any(
        "story section" in w
        or "words" in w
        or "paragraph" in w
        or "Sources section" in w
        for w in warnings
    )


def test_social_scripts_receive_no_newsletter_paragraph_targets():
    warnings = validate_social_draft(
        "Topic 1: Development\nHook: One short line.\nSources: https://example.org/source-9999",
        [article()],
    )
    assert not any(
        "words" in w or "paragraph" in w or "Perspective" in w for w in warnings
    )


def test_illustrative_newsletter_has_developed_evidence_constrained_paragraphs():
    from pathlib import Path

    sample = (Path(__file__).parent / "fixtures/isdb_ifad_newsletter.txt").read_text(
        encoding="utf-8"
    )
    counts = newsletter_paragraph_counts(sample)
    assert len(counts.body_words) == 3
    assert all(65 <= words <= 100 for words in counts.body_words)
    assert 210 <= sum(counts.body_words) <= 270
    assert 65 <= counts.perspective_words[0] <= 100
    assert "up to $750 million" in sample
    assert "individual country allocations unspecified" in sample
