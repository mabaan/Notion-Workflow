"""Regression coverage for the live NetZero error and stored publisher notes."""

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from research_automation.clients.llm_client import (
    LlmClient,
    _external_enrichment_context,
)
from research_automation.models.article import Article, EnrichedArticle
from research_automation.models.draft import DraftArticle
from research_automation.models.evidence import (
    EvidenceFact,
    EvidenceSource,
    ExternalResearch,
)
from research_automation.notion_schema import ARTICLE_QUEUE
from research_automation.pipeline.draft import (
    _page_to_draft_article,
    format_articles_for_prompt,
    format_newsletter_articles_for_prompt,
    format_social_articles_for_prompt,
)
from research_automation.pipeline.draft_validation import (
    signature_date_warnings,
    validate_newsletter_draft,
)
from research_automation.pipeline.editorial_review import (
    authoritative_evidence,
    review_newsletter,
)
from research_automation.pipeline.notion_write import _research_note_blocks

SIGNING_ERROR = "The agreements were signed on December 2, 2026."
SOURCE_FACT = (
    "The agreements were signed on the sidelines of CMF Select Sustainability 2026, "
    "which commenced in Riyadh on December 2."
)
SOURCE_URL = "https://alriyadhdaily.com/article/fixture"


def research():
    return ExternalResearch(
        "https://publisher.example/story",
        "blocked",
        "verified",
        [EvidenceSource(SOURCE_URL, "Riyadh Daily")],
        [EvidenceFact(SOURCE_FACT, SOURCE_URL)],
        [SIGNING_ERROR],
    )


@pytest.mark.parametrize(
    "formatter",
    [
        format_newsletter_articles_for_prompt,
        format_social_articles_for_prompt,
        format_articles_for_prompt,
    ],
)
def test_netzerocommentary_cannot_supply_a_signing_date(formatter):
    item = DraftArticle(
        "NetZero agreements",
        "SPA",
        "https://publisher.example/story",
        external_research=research(),
        summary=SIGNING_ERROR,
        why_it_matters=SIGNING_ERROR,
        newsletter_angle=SIGNING_ERROR,
        sns_hook=SIGNING_ERROR,
        research_limitations=[SIGNING_ERROR],
        editorial_implications=[SIGNING_ERROR],
    )
    before = deepcopy(item)
    context = formatter([item])
    assert SIGNING_ERROR not in context
    assert SOURCE_FACT in context and SOURCE_URL in context
    assert signature_date_warnings(SIGNING_ERROR, item)
    assert (
        item == before
    )  # Preserve human properties and the audit, omit only model context.


def test_enrichment_and_next_source_verification_exclude_generated_limitations(
    monkeypatch,
):
    item = Article(
        "NetZero agreements",
        "https://publisher.example/story",
        "https://publisher.example/story",
        "SPA",
        "",
        external_research=research(),
    )
    assert SIGNING_ERROR not in _external_enrichment_context(item)
    assert SOURCE_FACT in _external_enrichment_context(item)
    client = LlmClient(
        "openai", "offline", "offline", Path("src/research_automation/prompts")
    )
    calls = []
    monkeypatch.setattr(
        client, "_generate_json", lambda prompt, **kwargs: calls.append(prompt) or {}
    )
    client.verify_external_source(item, SOURCE_URL, SOURCE_FACT, item.external_research)
    assert SIGNING_ERROR not in calls[0]
    assert SOURCE_FACT in calls[0]
    assert item.external_research.limitations == [SIGNING_ERROR]
    client.client.close()


@pytest.mark.parametrize(
    "formatter",
    [format_newsletter_articles_for_prompt, format_social_articles_for_prompt],
)
def test_stored_successful_publisher_notes_override_human_properties_without_writing(
    formatter,
):
    fresh = "The researchers compared carbon densities across ten ecosystem types."
    source = Article(
        "Carbon research",
        "https://publisher.example/research",
        "https://publisher.example/research",
        "Journal",
        "",
        evidence_retrieval_status="extracted",
    )
    blocks = _research_note_blocks(
        source, EnrichedArticle("", "", 4, factual_points=[fresh])
    )
    stale = "The researchers measured 900 million tonnes of achieved reductions."
    properties = {
        ARTICLE_QUEUE["title"]: {"title": [{"plain_text": source.title}]},
        ARTICLE_QUEUE["summary"]: {"rich_text": [{"plain_text": stale}]},
        ARTICLE_QUEUE["why_it_matters"]: {"rich_text": [{"plain_text": stale}]},
        ARTICLE_QUEUE["newsletter_angle"]: {"rich_text": [{"plain_text": stale}]},
        ARTICLE_QUEUE["sns_hook"]: {"rich_text": [{"plain_text": stale}]},
        ARTICLE_QUEUE["canonical_url"]: {"url": source.canonical_url},
        ARTICLE_QUEUE["status"]: {"select": {"name": "Use in Newsletter"}},
    }
    page = {"id": "existing-page", "properties": properties}
    snapshot = deepcopy(page)
    api = SimpleNamespace(list_block_children=lambda _: blocks)
    loaded = _page_to_draft_article(api, {}, page, include_research_notes=True)
    assert (
        not loaded.publisher_text
    )  # Normal stored-Notion path, not a fresh-body shortcut.
    assert loaded.summary == stale and loaded.factual_points == [fresh]
    context = formatter([loaded])
    assert fresh in context and stale not in context
    assert page == snapshot and loaded.summary == stale
    assert any(
        "900 million" in warning
        for warning in validate_newsletter_draft(
            "## Research\n#NetZeroTransition\n\n900 million tonnes of achieved reductions.",
            [loaded],
        )
    )
    evidence = authoritative_evidence([loaded])[0]
    assert evidence["facts"][0]["text"] == fresh
    assert stale not in str(evidence) and evidence["derived_notes_only"]


def test_review_and_correction_commentary_is_not_reused_as_factual_evidence():
    from test_editorial_review import FakeLlm, article, settings, story

    item = article()
    item.research_limitations = [SIGNING_ERROR]
    item.external_research = research()
    content = story("The project was completed.").replace(
        item.canonical_url, SOURCE_URL
    )

    class CommentaryLlm(FakeLlm):
        def review_newsletter_editorial(self, data, **limits):
            response = super().review_newsletter_editorial(data, **limits)
            for claim in response["claims"]:
                claim["reason"] = SIGNING_ERROR
            return response

    llm = CommentaryLlm("The project was completed.", "The project remains planned.")
    review_newsletter(content, [item], settings(), llm)
    verify_calls = [data for operation, data, _ in llm.calls if operation == "verify"]
    correction_calls = [
        data for operation, data, _ in llm.calls if operation == "correct"
    ]
    assert verify_calls and correction_calls
    assert all(
        SIGNING_ERROR not in str(data) for data in [*verify_calls, *correction_calls]
    )
    assert all("reason" not in finding for finding in correction_calls[0]["findings"])
    assert item.external_research.limitations == [SIGNING_ERROR]


def test_metadata_summary_is_not_authoritative_review_evidence():
    item = DraftArticle(
        "Research lead",
        "Publisher",
        "https://publisher.example/story",
        evidence_retrieval_status="blocked",
        summary=SIGNING_ERROR,
        factual_points=[SIGNING_ERROR],
    )
    evidence = authoritative_evidence([item])[0]
    assert evidence["metadata_only"]
    assert SIGNING_ERROR not in str(evidence)
    assert signature_date_warnings(SIGNING_ERROR, item)
