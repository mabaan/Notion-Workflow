"""Batched review, factual-fidelity regression fixtures, and safe correction boundaries."""

import json
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from openai import APITimeoutError

from research_automation.config import Settings
from research_automation.models.draft import DraftArticle
from research_automation.models.evidence import (
    EvidenceFact,
    EvidenceSource,
    ExternalResearch,
)
from research_automation.pipeline.draft import format_newsletter_articles_for_prompt
from research_automation.pipeline.draft_validation import newsletter_paragraph_counts
from research_automation.pipeline.editorial_review import (
    PROTECTED_SECTIONS,
    authoritative_evidence,
    newsletter_blocks,
    review_newsletter,
)

CASES = json.loads(
    (Path(__file__).parent / "fixtures/phase2_editorial_failures.json").read_text()
)


def article(fact="The project remains planned."):
    return DraftArticle(
        "Selected story",
        "Publisher",
        "https://publisher.example/story",
        factual_points=[fact],
        publisher_text=fact,
        evidence_retrieval_status="extracted",
    )


def story(statement="The project remains planned."):
    return "\n\n".join(
        [
            "Welcome to SOMA MATER.",
            "## A development to assess\n#FoodandWaterSecurity",
            statement,
            "Implementation details remain important.",
            "The proposal remains under review.",
            "SOMA's Perspective:",
            "Readers could examine the conditions for implementation.",
            "Sources:",
            "https://publisher.example/story",
            "Sustainably yours.",
        ]
    )


def valid_review(data, statement=None, verdict="unsupported"):
    claims = []
    for block in data["blocks"]:
        if block["section"] in PROTECTED_SECTIONS:
            continue
        bad = statement and statement in block["text"]
        claims.append(
            {
                "block_id": block["id"],
                "quote": statement if bad else block["text"],
                "verdict": verdict if bad else "supported_paraphrase",
                "reason": "Preserve the source qualification."
                if bad
                else "Supported by the supplied evidence.",
                "evidence_ids": [
                    block["story_id"]
                    if block["story_id"] != "newsletter"
                    else "story_1"
                ],
            }
        )
    return {"covered_blocks": [claim["block_id"] for claim in claims], "claims": claims}


class FakeLlm:
    model = "gpt-4.1-mini"
    last_usage = {"prompt_tokens": 100, "completion_tokens": 50}

    def __init__(self, statement=None, correction=None, category="unsupported"):
        self.statement = statement
        self.correction = correction
        self.category = category
        self.calls = []

    def review_newsletter_editorial(self, data, **limits):
        self.calls.append(("verify", data, limits))
        return valid_review(data, self.statement, self.category)

    def correct_newsletter_editorial(self, data, **limits):
        self.calls.append(("correct", data, limits))
        return {
            "patches": [
                {
                    "block_id": block["id"],
                    "replacement": block["text"].replace(
                        self.statement, self.correction
                    ),
                }
                for block in data["blocks"]
                if self.statement in block["text"]
            ]
        }


def settings(**values):
    return replace(
        Settings(),
        newsletter_semantic_verification_enabled=True,
        newsletter_auto_correction_enabled=True,
        **values,
    )


@pytest.mark.parametrize("case", CASES, ids=[str(index) for index in range(len(CASES))])
def test_phase2_material_errors_are_corrected_once_and_rechecked(case):
    original = story(case["statement"])
    llm = FakeLlm(case["statement"], case["correction"], case["category"])
    result = review_newsletter(original, [article(case["premise"])], settings(), llm)
    assert result.status == "verified"
    assert result.requests == 3
    assert [call[0] for call in llm.calls] == ["verify", "correct", "verify"]
    assert case["correction"] in result.content
    assert result.original == original
    original_blocks = newsletter_blocks(original)
    for block in original_blocks:
        if case["statement"] not in block.text:
            assert block.text in result.content
    assert (
        newsletter_paragraph_counts(
            result.content[result.content.index("## ") :]
        ).tag_lines
        == 1
    )
    assert "https://publisher.example/story" in result.content
    assert len(result.usage) == 3
    assert result.usage[0]["estimated_usd"] > 0


def test_disabled_review_is_free_and_preserves_content():
    llm = FakeLlm()
    result = review_newsletter(story(), [article()], Settings(), llm)
    assert result.content == result.original
    assert result.status == "disabled"
    assert llm.calls == []


@pytest.mark.parametrize(
    "verdict", ["supported_fact", "supported_paraphrase", "grounded_analysis"]
)
def test_supported_reporting_and_grounded_analysis_are_not_rewritten(verdict):
    class Supported(FakeLlm):
        def review_newsletter_editorial(self, data, **limits):
            self.calls.append(("verify", data, limits))
            return valid_review(data, "The project remains planned.", verdict)

    result = review_newsletter(story(), [article()], settings(), Supported())
    assert result.status == "verified"
    assert result.requests == 1
    assert result.content == result.original


@pytest.mark.parametrize("section", ["intro", "headline", "teaser", "perspective"])
def test_all_material_sections_are_reviewed(section):
    bad = "The institutions commit $750 million."
    content = story()
    if section == "intro":
        content = content.replace("Welcome to SOMA MATER.", bad)
    elif section == "headline":
        content = content.replace("A development to assess", bad)
    elif section == "teaser":
        content = content.replace(
            "Welcome to SOMA MATER.", f"How will {bad} change the market?"
        )
    else:
        content = content.replace(
            "Readers could examine the conditions for implementation.", bad
        )
    llm = FakeLlm(bad, "The institutions target up to $750 million.")
    result = review_newsletter(
        content,
        [article("The institutions target up to $750 million.")],
        settings(),
        llm,
    )
    assert result.status == "verified"
    assert bad not in result.content


def test_verification_failure_keeps_original_and_requires_review():
    class Failed(FakeLlm):
        def review_newsletter_editorial(self, *args, **kwargs):
            raise APITimeoutError(
                request=httpx.Request(
                    "POST", "https://api.openai.com/v1/chat/completions"
                )
            )

    result = review_newsletter(story(), [article()], settings(), Failed())
    assert result.status == "requires_human_review"
    assert result.requests == 1
    assert result.content == result.original
    assert not result.may_replace_saved_draft


def test_failed_correction_keeps_original_and_never_retries():
    class Failed(FakeLlm):
        def correct_newsletter_editorial(self, *args, **kwargs):
            raise ValueError("Invalid correction JSON")

    result = review_newsletter(
        story("Unsupported claim."),
        [article()],
        settings(),
        Failed("Unsupported claim."),
    )
    assert result.requests == 2
    assert result.content == result.original
    assert not result.may_replace_saved_draft


def test_new_error_after_correction_is_flagged_without_a_second_correction():
    class NewError(FakeLlm):
        def review_newsletter_editorial(self, data, **limits):
            self.calls.append(("verify", data, limits))
            bad = self.statement if len(self.calls) == 1 else self.correction
            return valid_review(data, bad, "contradiction")

    llm = NewError("Original unsupported claim.", "New unsupported claim.")
    result = review_newsletter(story(llm.statement), [article()], settings(), llm)
    assert result.status == "requires_human_review"
    assert result.requests == 3
    assert len(result.corrections) == 1
    assert any("contradiction" in warning for warning in result.warnings)


@pytest.mark.parametrize("mutation", ["unaffected", "sources", "structure", "tags"])
def test_correction_cannot_change_unaffected_content_or_break_format(mutation):
    class Invalid(FakeLlm):
        def correct_newsletter_editorial(self, data, **limits):
            block = next(
                block for block in data["blocks"] if self.statement in block["text"]
            )
            replacement = self.correction
            if mutation == "unaffected":
                block = data["blocks"][0]
            elif mutation == "sources":
                replacement += " https://invented.example/source"
            elif mutation == "structure":
                replacement += "\n\nAnother body paragraph."
            elif mutation == "tags":
                replacement += "\n#ExtraTag"
            return {"patches": [{"block_id": block["id"], "replacement": replacement}]}

    llm = Invalid("Unsupported claim.", "The project remains planned.")
    result = review_newsletter(story(llm.statement), [article()], settings(), llm)
    assert result.content == result.original
    assert result.status == "requires_human_review"
    assert result.requests == 2


def test_cross_story_evidence_is_rejected():
    class CrossStory(FakeLlm):
        def review_newsletter_editorial(self, data, **limits):
            answer = valid_review(data)
            next(
                claim
                for claim in answer["claims"]
                if data["blocks"][int(claim["block_id"][1:]) - 1]["story_id"]
                == "story_2"
            )["evidence_ids"] = ["story_1"]
            return answer

    content = (
        story()
        + "\n\n"
        + story().replace("## A development to assess", "## Another development")
    )
    result = review_newsletter(
        content, [article(), article()], settings(), CrossStory()
    )
    assert result.status == "requires_human_review"
    assert any("different story" in warning for warning in result.warnings)


def test_reordered_story_sources_require_review_without_paying_for_wrong_attribution():
    first, second = article(), article()
    second.canonical_url = "https://publisher.example/second"
    content = story().replace(first.canonical_url, second.canonical_url)
    content += "\n\n" + story()
    llm = FakeLlm()
    result = review_newsletter(content, [first, second], settings(), llm)
    assert not result.may_replace_saved_draft
    assert result.requests == 0
    assert not llm.calls
    assert any("attribution" in warning for warning in result.warnings)


@pytest.mark.parametrize("placement", ["tags", "sources"])
def test_prose_in_protected_formatting_cannot_escape_review(placement):
    content = story()
    if placement == "tags":
        content = content.replace(
            "## A development to assess\n", "## A development to assess\n\n"
        )
        content = content.replace(
            "#FoodandWaterSecurity",
            "#FoodandWaterSecurity\nFunding has been disbursed.",
        )
    else:
        content = content.replace(
            "https://publisher.example/story",
            "https://publisher.example/story Funding has been disbursed.",
        )
    result = review_newsletter(content, [article()], settings(), FakeLlm())
    assert not result.may_replace_saved_draft
    assert result.requests == 0
    assert any("mixes prose" in warning for warning in result.warnings)


def test_truncated_review_and_missing_assessments_fail_closed():
    class Incomplete(FakeLlm):
        def review_newsletter_editorial(self, data, **limits):
            return {"covered_blocks": [], "claims": []}

    result = review_newsletter(story(), [article()], settings(), Incomplete())
    assert result.status == "requires_human_review"
    assert result.requests == 1


def test_request_and_input_budgets_prevent_partial_unverified_correction():
    llm = FakeLlm("Unsupported claim.", "The project remains planned.")
    result = review_newsletter(
        story(llm.statement),
        [article()],
        settings(newsletter_review_max_requests=2),
        llm,
    )
    assert result.requests == 1
    assert result.content == result.original
    result = review_newsletter(
        story(), [article()], settings(newsletter_review_max_input_bytes=10), llm
    )
    assert result.requests == 0
    assert result.status == "requires_human_review"


def test_correction_flag_and_attempt_limit_are_respected():
    for config in [
        replace(settings(), newsletter_auto_correction_enabled=False),
        settings(newsletter_review_max_corrections=0),
    ]:
        result = review_newsletter(
            story("Unsupported claim."),
            [article()],
            config,
            FakeLlm("Unsupported claim."),
        )
        assert result.requests == 1
        assert result.status == "requires_human_review"


def test_raw_publisher_evidence_survives_prompt_and_semantic_input():
    item = article("Up to 9% of species may have gone extinct.")
    item.publisher_text = "91% of historically recorded species appeared in modern records. Researchers did not expect widespread extinctions."
    assert item.publisher_text in format_newsletter_articles_for_prompt([item])
    assert item.factual_points[0] not in format_newsletter_articles_for_prompt([item])
    evidence = authoritative_evidence([item])
    assert evidence[0]["publisher_text"] == item.publisher_text
    assert evidence[0]["facts"] == []
    llm = FakeLlm()
    review_newsletter(story(), [item], settings(), llm)
    assert llm.calls[0][1]["evidence"][0]["publisher_text"] == item.publisher_text


def test_metadata_only_story_cannot_receive_automatic_acceptance():
    item = article()
    item.evidence_retrieval_status = "fetch_failed"
    result = review_newsletter(story(), [item], settings(), FakeLlm())
    assert not result.may_replace_saved_draft
    assert any("limited to metadata" in warning for warning in result.warnings)


def test_legacy_derived_notes_require_source_review_even_when_model_passes():
    item = article()
    item.publisher_text = ""
    result = review_newsletter(story(), [item], settings(), FakeLlm())
    assert result.status == "requires_human_review"
    assert any("only derived Research Notes" in warning for warning in result.warnings)


def test_signature_date_guard_cannot_be_overridden_by_semantic_pass():
    item = article("Bangkok, 14 October 2026. A newly signed agreement was announced.")
    content = story("The institutions signed an agreement on 14 October 2026.")
    result = review_newsletter(
        content,
        [item],
        replace(settings(), newsletter_auto_correction_enabled=False),
        FakeLlm(),
    )
    assert result.status == "requires_human_review"
    assert any("signature date" in warning for warning in result.warnings)


def test_funding_guard_cannot_be_overridden_by_semantic_pass():
    item = article()
    url = "https://official.example/announcement"
    item.external_research = ExternalResearch(
        item.canonical_url,
        "fetch_failed",
        "verified",
        [EvidenceSource(url, "Official")],
        [EvidenceFact("The institutions aim to mobilize up to $750 million.", url)],
    )
    content = story("The institutions commit $750 million.").replace(
        item.canonical_url, url
    )
    result = review_newsletter(
        content,
        [item],
        replace(settings(), newsletter_auto_correction_enabled=False),
        FakeLlm(),
    )
    assert result.status == "requires_human_review"
    assert any("qualification is missing" in warning for warning in result.warnings)


def test_grounded_analysis_without_evidence_ids_fails_closed():
    class MissingPremises(FakeLlm):
        def review_newsletter_editorial(self, data, **limits):
            response = valid_review(data)
            response["claims"][0].update(verdict="grounded_analysis", evidence_ids=[])
            return response

    result = review_newsletter(story(), [article()], settings(), MissingPremises())
    assert not result.may_replace_saved_draft
    assert any("no factual premises" in warning for warning in result.warnings)


def test_config_rejects_unbounded_review_attempts():
    with pytest.raises(ValueError, match="MAX_CORRECTIONS"):
        replace(Settings(), newsletter_review_max_corrections=2).validate()
    with pytest.raises(ValueError, match="MAX_REQUESTS"):
        replace(Settings(), newsletter_review_max_requests=4).validate()
