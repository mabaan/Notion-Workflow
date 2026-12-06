"""House-template rendering and human-review artifacts without model requests."""

from dataclasses import replace
from pathlib import Path

import pytest

from research_automation.clients.llm_client import LlmClient
from research_automation.config import Settings
from research_automation.models.draft import DraftArticle
from research_automation.pipeline.editorial_review import EditorialReviewResult
from research_automation.pipeline.newsletter_review_report import (
    newsletter_review_report,
    save_review_candidate,
)
from research_automation.utils.newsletter_house import DESCRIPTION, SIGNOFF, WELCOME


@pytest.mark.parametrize("contact", ["", "https://contact.example/form"])
def test_prompt_contains_exact_house_copy_without_invented_contact_or_activity(
    monkeypatch, contact
):
    client = LlmClient(
        "openai",
        "offline-model",
        "offline-key",
        Path("src/research_automation/prompts"),
        newsletter_contact_url=contact,
    )
    prompts = []
    monkeypatch.setattr(
        client,
        "_generate_text",
        lambda prompt: (
            prompts.append(prompt) or "MOCK: rendering test, not generated prose"
        ),
    )
    assert (
        client.generate_newsletter_draft(
            "2026-10-12", "2026-10-23", "ARTICLE 1 - REFERENCE DATA"
        )
        == "MOCK: rendering test, not generated prose"
    )
    prompt = prompts[0]
    assert WELCOME in prompt and DESCRIPTION in prompt and SIGNOFF in prompt
    assert "#FoodandWaterSecurity and/or #NetZeroTransition" in prompt
    assert "{{ house_" not in prompt
    assert (
        "wkf.ms" not in prompt
        and "SOMA MATER is writing Intelligence Reports" not in prompt
    )
    if contact:
        assert contact in prompt
    else:
        assert "contact us:\nhttps://" not in prompt
    client.client.close()


@pytest.mark.parametrize(
    "url", ["javascript:alert(1)", "https://", "https://host.example/a b"]
)
def test_invalid_contact_configuration_is_rejected(url):
    with pytest.raises(ValueError, match="NEWSLETTER_CONTACT_URL"):
        replace(Settings(), newsletter_contact_url=url).validate()


def test_review_summary_keeps_research_hold_separate_from_institutional_criticism():
    item = DraftArticle(
        "Saudi Reef support in Jazan",
        "SPA",
        "https://news.google.com/rss/articles/story",
        summary="No further details are available.",
        evidence_retrieval_status="insufficient_content",
        factual_points=[
            "Saudi Reef reportedly provided more than SAR1.2 billion in support in Jazan.",
            "The reporting period is unknown in the supplied metadata.",
        ],
    )
    review = EditorialReviewResult(
        "Useful draft",
        "Useful draft",
        status="requires_human_review",
        warnings=["Timeframe verification unresolved."],
    )
    text = newsletter_review_report([item], [], review)
    assert "Original publisher retrieval: insufficient_content" in text
    assert "Metadata or snippet only" in text
    assert "more than SAR1.2 billion" in text
    assert (
        "Research hold" in text
        and "No approval or rejection status has been changed" in text
    )
    assert "Timeframe verification unresolved" in text
    assert "No further details have been disclosed" not in text
    assert "local draft remains available" in text
    assert "not proof" in text


def test_successful_semantic_status_is_not_described_as_human_approval():
    review = EditorialReviewResult("draft", "draft", status="verified")
    text = newsletter_review_report([], [], review)
    assert "Automatic semantic status: verified" in text
    assert "human editorial approval is still required" in text
    assert "not proof that every claim is correct" in text


def test_failed_review_candidates_and_originals_are_retained_across_runs(tmp_path):
    first = EditorialReviewResult(
        "Original one", "Candidate one", status="requires_human_review"
    )
    second = EditorialReviewResult(
        "Original two", "Candidate two", status="requires_human_review"
    )
    first_dir = save_review_candidate(tmp_path, "2026-10-12", [], [], first)
    second_dir = save_review_candidate(tmp_path, "2026-10-12", [], [], second)
    assert first_dir != second_dir
    assert (first_dir / "newsletter_candidate.md").read_text() == "Candidate one"
    assert "Original one" in (first_dir / "editorial_review.json").read_text()
    assert (second_dir / "newsletter_candidate.md").read_text() == "Candidate two"
    assert (
        "human editorial approval" in (second_dir / "reviewer_summary.md").read_text()
    )


def test_publisher_review_uses_source_qualifications_instead_of_derived_claim():
    item = DraftArticle(
        "Pollinator study",
        "Guardian",
        "https://publisher.example/study",
        evidence_retrieval_status="extracted",
        factual_points=["9% of species went extinct."],
        publisher_text="The study found 91% in modern records. Although some species were missing, researchers do not expect widespread extinctions to have occurred yet.",
    )
    text = newsletter_review_report([item], [])
    assert "91%" in text and "do not expect widespread extinctions" in text
    assert "9% of species went extinct" not in text


def test_review_excerpts_prioritize_late_sampling_caveats_and_skip_marked_promotion():
    item = DraftArticle(
        "Study",
        "Publisher",
        "https://publisher.example/study",
        evidence_retrieval_status="extracted",
    )
    item.publisher_text = "The study found a mixed regional pattern. " + " ".join(
        f"Background statement {index} is a repeated contextual detail."
        for index in range(14)
    )
    item.publisher_text += " skip past newsletter promotionSign up for more newsafter newsletter promotionThe study found 91% of historical species in modern records. Although other species were missing, researchers do not expect widespread extinctions."
    text = newsletter_review_report([item], [])
    assert "91%" in text and "do not expect widespread extinctions" in text
    assert "Sign up for more news" not in text
