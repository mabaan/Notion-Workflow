"""Offline source-excerpt retention, diversity, provenance and sparse evidence."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from research_automation.config import Settings
from research_automation.models.article import Article, EnrichedArticle
from research_automation.models.draft import DraftArticle
from research_automation.models.evidence import ExternalResearch
from research_automation.pipeline.draft import (
    _load_research_notes,
    format_newsletter_articles_for_prompt,
)
from research_automation.pipeline.draft_validation import validate_newsletter_draft
from research_automation.pipeline.editorial_review import authoritative_evidence
from research_automation.pipeline.external_research import ExternalResearchService
from research_automation.pipeline.notion_write import _research_note_blocks
from research_automation.utils.evidence_selection import (
    MAX_EVIDENCE_WORDS,
    select_factual_points,
)

CASES = json.loads(
    (Path(__file__).parent / "fixtures/phase4_rich_evidence.json").read_text(
        encoding="utf-8"
    )
)["cases"]
CHECKS = (
    "same_event",
    "entities_match",
    "event_type_match",
    "timeframe_match",
    "details_match",
    "location_compatible",
)


def replay(case, *, failed_check="", points=None):
    data = CASES[case]
    text = " ".join(data["facts"])
    result = ExternalResearch(data["original_url"], data["original_status"])
    verdict = {
        **dict.fromkeys(CHECKS, True),
        "facts": data["facts"] if points is None else points,
        "conflicts": [],
        "limitations": [],
    }
    if failed_check:
        verdict[failed_check] = False
    retrieval = SimpleNamespace(
        canonical_url=data["source_url"],
        article_text=text,
        evidence_retrieval_status="extracted",
        source_publication_date=data["published_date"],
    )
    article = Article(
        data["title"],
        data["original_url"],
        data["original_url"],
        "Publisher",
        "",
        evidence_retrieval_status=data["original_status"],
    )
    service = ExternalResearchService(
        Settings(),
        lambda *args: verdict,
        retriever=SimpleNamespace(retrieve=lambda _: retrieval),
    )
    service._collect_source(
        article, {"title": data["title"]}, data["source_url"], result
    )
    if result.facts:
        result.status = "verified"  # mocked verdict: tests retention, not live accuracy
    article.external_research = result
    return article, result


@pytest.mark.parametrize("case,count", [("isdb", 10), ("metro", 9)])
def test_rich_source_points_survive_collection_notes_and_newsletter_context(
    case, count
):
    article, research = replay(case)
    assert research.verified
    assert len(research.facts) == count > CASES[case]["prior_point_count"]
    assert sum(len(fact.text.split()) for fact in research.facts) <= MAX_EVIDENCE_WORDS
    assert (
        article.evidence_retrieval_status
        == research.original_status
        == CASES[case]["original_status"]
    )
    article.article_text = "UNPERSISTED full publisher body"
    blocks = _research_note_blocks(
        article, EnrichedArticle("", "", 4, factual_points=["Stale generated claim."])
    )
    assert "UNPERSISTED" not in json.dumps(blocks)
    notion = SimpleNamespace(list_block_children=lambda _: blocks)
    notes = _load_research_notes(notion, "article")
    assert notes["external_research"].to_dict() == research.to_dict()
    assert len(notes["factual_points"]) == count
    item = DraftArticle(
        article.title,
        article.source_name,
        article.canonical_url,
        summary="Stale generated claim.",
        external_research=notes["external_research"],
        evidence_retrieval_status=article.evidence_retrieval_status,
    )
    context = format_newsletter_articles_for_prompt([item])
    assert all(fact.text in context for fact in research.facts)
    assert context.count("[Source: " + CASES[case]["source_url"]) == count
    assert "Stale generated claim" not in context
    assert len(authoritative_evidence([item])[0]["facts"]) == count


@pytest.mark.parametrize("failed_check", CHECKS)
def test_more_evidence_does_not_relax_event_verification(failed_check):
    _, result = replay("metro", failed_check=failed_check)
    assert not result.verified and not result.facts
    assert any(failed_check in limitation for limitation in result.limitations)


def test_up_to_history_and_common_country_scope_remain_separate():
    article, research = replay("isdb")
    text = " ".join(fact.text for fact in research.facts)
    assert "up to US$750 million" in text
    assert "began in 1980" in text
    assert "29 projects" in text and "approximately US$1.45 billion" in text
    assert "across common member countries" in text
    item = DraftArticle(
        article.title,
        "AGBI",
        article.canonical_url,
        external_research=research,
        evidence_retrieval_status="fetch_failed",
    )
    content = (
        "## Partnership targets up to $750 million\n#FoodandWaterSecurity\n\nThe institutions aim to mobilize up to $750 million.\n\nSince 1980, they co-financed 29 projects with a combined value of approximately $1.45 billion.\n\nThe institutions are developing a joint action plan.\n\nSOMA's Perspective:\nProject selection is worth examining.\n\nSources:\n"
        + CASES["isdb"]["source_url"]
    )
    warnings = validate_newsletter_draft(content, [item])
    assert not any(
        "qualification is missing" in warning or "numerical claim" in warning
        for warning in warnings
    )
    warnings = validate_newsletter_draft(
        content.replace(
            "Partnership targets up to $750 million", "A $750 million pact"
        ),
        [item],
    )
    assert any("qualification is missing" in warning for warning in warnings)


def test_metro_points_keep_future_capacity_survey_and_usage_attribution():
    _, research = replay("metro")
    text = " ".join(fact.text for fact in research.facts)
    assert "will see the largest capacity increase at 142%" in text
    assert "Yellow Line at 116%" in text and "Blue Line at 60%" in text
    assert "carried more than 300 million passengers since operations began" in text
    assert "An RCRC survey found that 83%" in text
    assert "ahead of Expo 2030 Riyadh and the 2034 FIFA World Cup" in text
    assert "begin in phases in 2028" in text
    assert "before entering service in phases" in text


def test_diversity_reserves_space_for_later_history_and_measured_outcomes():
    repeats = [f"The plan lists cooperation priority {index}." for index in range(12)]
    history = "The partnership began in 1980 and previously co-financed 29 projects."
    measured = "A survey found that 83% of respondents use the service daily."
    chosen = select_factual_points([*repeats, history, measured, repeats[0].upper()])
    assert len(chosen) == 12
    assert repeats[0] in chosen and history in chosen and measured in chosen
    assert chosen.count(repeats[0]) == 1


def test_sparse_points_have_no_minimum_and_sentences_are_not_truncated():
    assert select_factual_points([]) == []
    assert select_factual_points(
        ["Support timing is unknown.", "  Support timing is unknown.  "]
    ) == ["Support timing is unknown."]
    points = [
        f"Source item {index} " + "qualified " * 50 + "is not operational."
        for index in range(24)
    ]
    chosen = select_factual_points(points)
    assert sum(len(point.split()) for point in chosen) <= MAX_EVIDENCE_WORDS
    assert all(
        point in points and point.endswith("is not operational.") for point in chosen
    )


def test_primary_notes_roundtrip_supports_twelve_points_without_storing_body():
    article = Article(
        "Project details",
        "https://publisher.example/story",
        "https://publisher.example/story",
        "Publisher",
        "",
        evidence_retrieval_status="extracted",
        article_text="Full body must not be stored.",
    )
    points = [
        f"The signed contract covers operational component {index}."
        for index in range(12)
    ]
    blocks = _research_note_blocks(
        article, EnrichedArticle("", "", 4, factual_points=points)
    )
    notes = _load_research_notes(
        SimpleNamespace(list_block_children=lambda _: blocks), "page"
    )
    assert notes["factual_points"] == points
    assert article.article_text not in json.dumps(blocks)


def test_inadequate_original_text_cannot_override_verified_external_facts():
    article, research = replay("isdb")
    item = DraftArticle(
        article.title,
        "AGBI",
        article.canonical_url,
        external_research=research,
        evidence_retrieval_status="insufficient_content",
        publisher_text="The full $750 million has been disbursed.",
    )
    assert item.publisher_text not in format_newsletter_articles_for_prompt([item])
    assert authoritative_evidence([item])[0]["publisher_text"] == ""
    assert "up to US$750 million" in format_newsletter_articles_for_prompt([item])
