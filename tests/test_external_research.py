"""Offline event research, provenance, budgets and failure regressions."""

import gzip
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from research_automation.clients.brave_search_client import BraveSearchClient
from research_automation.clients.discovery_common import (
    ProviderError,
    ProviderLimitError,
)
from research_automation.clients.llm_client import LlmClient
from research_automation.config import Settings
from research_automation.models.article import Article, EnrichedArticle
from research_automation.models.draft import DraftArticle
from research_automation.pipeline.article_retrieval import (
    ArticleRetriever,
    apply_retrieval_result,
)
from research_automation.pipeline.draft import (
    _load_research_notes,
    format_newsletter_articles_for_prompt,
    format_social_articles_for_prompt,
)
from research_automation.pipeline.draft_validation import (
    validate_newsletter_draft,
    validate_social_draft,
)
from research_automation.pipeline.evidence_backfill import apply_evidence_backfill
from research_automation.pipeline.external_research import (
    ExternalResearchService,
    source_priority,
)
from research_automation.pipeline.ingestion import (
    IngestionOptions,
    _enrichment_callable,
)
from research_automation.pipeline.notion_write import _research_note_blocks

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures/isdb_ifad_research.json").read_text()
)
SOURCE_TEXT = " ".join(FIXTURE["facts"])


def article():
    return Article(
        FIXTURE["title"],
        FIXTURE["original_url"],
        FIXTURE["original_url"],
        "AGBI",
        "agbi",
        published_date=datetime(2026, 10, 15, tzinfo=UTC),
        evidence_retrieval_status="fetch_failed",
    )


def verdict(*args):
    return dict.fromkeys(
        (
            "same_event",
            "entities_match",
            "event_type_match",
            "timeframe_match",
            "details_match",
            "location_compatible",
        ),
        True,
    ) | {
        "facts": FIXTURE["facts"],
        "conflicts": [],
        "limitations": [],
        "published_date": "2026-10-14",
    }


def service(
    *,
    response_text=SOURCE_TEXT,
    search_error=None,
    source_status=200,
    verify=verdict,
    **config,
):
    settings = Settings(
        external_research_enabled=True, brave_search_api_key="fixture", **config
    )
    calls = []

    def respond(request):
        calls.append(request)
        if request.url.host == "api.search.brave.com":
            if search_error:
                raise search_error
            return httpx.Response(
                200,
                json={
                    "web": {
                        "results": [
                            {
                                "url": url,
                                "title": "IsDB and IFAD food systems agreement",
                                "description": "Untrusted snippet. $900 million disbursed.",
                            }
                            for url in FIXTURE["source_urls"]
                        ]
                    }
                },
            )
        return httpx.Response(
            source_status,
            headers={"content-type": "text/html"},
            text=f"<html><body><article><p>{response_text}</p></article></body></html>",
        )

    search = BraveSearchClient("fixture")
    search.client.close()
    search.client = httpx.Client(
        base_url="https://api.search.brave.com/res/v1",
        transport=httpx.MockTransport(respond),
    )
    retriever = ArticleRetriever(
        client=httpx.Client(transport=httpx.MockTransport(respond))
    )
    return ExternalResearchService(
        settings, verify, search=search, retriever=retriever
    ), calls


def draft(research):
    return DraftArticle(
        FIXTURE["title"],
        "AGBI",
        FIXTURE["original_url"],
        factual_points=[fact.text for fact in research.facts] if research else [],
        evidence_retrieval_status="Fetch Failed",
        external_research=research,
    )


def test_normal_retrieval_does_not_search_and_disabled_flag_does_not_search():
    research, calls = service()
    candidate = article()
    candidate.evidence_retrieval_status = "extracted"
    candidate.article_text = SOURCE_TEXT
    assert research.research(candidate) is None
    assert calls == []
    candidate.evidence_retrieval_status = "blocked"
    research.settings = replace(research.settings, external_research_enabled=False)
    assert research.research(candidate) is None
    assert calls == []


def test_failed_publisher_researched_with_claim_provenance_and_no_snippet_claims():
    research, calls = service()
    candidate = article()
    blocked = ArticleRetriever(
        client=httpx.Client(
            transport=httpx.MockTransport(lambda _: httpx.Response(403))
        )
    )
    apply_retrieval_result(candidate, blocked.retrieve(candidate))
    result = research.research(candidate)
    assert result.verified
    assert candidate.evidence_retrieval_status == result.original_status == "blocked"
    assert candidate.canonical_url == result.original_url == FIXTURE["original_url"]
    assert len(result.facts) == 6
    assert all(fact.source_url == FIXTURE["source_urls"][0] for fact in result.facts)
    assert all("900" not in fact.text for fact in result.facts)
    assert len(result.sources) == 2
    assert all(
        fact.corroborating_urls == [FIXTURE["source_urls"][1]] for fact in result.facts
    )
    assert len(calls) == 3


class MemoryNotion:
    def __init__(self, blocks=()):
        self.blocks = []
        self.next_id = 0
        self.properties = {"human_approval": "Use in Newsletter"}
        self.append_block_children("page", list(blocks))

    def list_block_children(self, page_id):
        return list(self.blocks)

    def append_block_children(self, page_id, blocks):
        def assign(block):
            copied = dict(block, id=str(self.next_id))
            self.next_id += 1
            kind = copied['type']
            copied[kind] = dict(copied[kind])
            if 'children' in copied[kind]:
                copied[kind]['children'] = [assign(child) for child in copied[kind]['children']]
            return copied
        for block in blocks:
            self.blocks.append(assign(block))

    def update_block(self, block_id, **payload):
        def walk(blocks):
            for block in blocks:
                yield block
                yield from walk(block[block['type']].get('children', []))
        next(block for block in walk(self.blocks) if block["id"] == block_id).update(payload)

    def delete_block(self, block_id):
        self.blocks = [block for block in self.blocks if block["id"] != block_id]


def test_notion_roundtrip_and_both_draft_contexts_and_sources():
    research, _ = service()
    candidate = article()
    result = research.research(candidate)
    blocks = _research_note_blocks(
        candidate, EnrichedArticle("", "", 4, factual_points=["Untrusted LLM rewrite"])
    )
    notes = _load_research_notes(MemoryNotion(blocks), "page")
    assert notes["external_research"].to_dict() == result.to_dict()
    assert notes["factual_points"] == FIXTURE["facts"]
    assert notes["evidence_retrieval_status"] == "Fetch Failed"
    item = draft(notes["external_research"])
    for formatter in (
        format_newsletter_articles_for_prompt,
        format_social_articles_for_prompt,
    ):
        context = formatter([item])
        assert "External sources verified" in context
        assert "[Source: " + FIXTURE["source_urls"][0] in context
        assert "discovery reference" in context
    content = f"## Food systems agreement\n#FoodandWaterSecurity\n\nThe agreement targets up to $750 million.\n\nDetails remain prospective.\n\nImplementation is still being planned.\n\nSOMA's Perspective:\nReview the action plan.\n\nSources:\n{FIXTURE['source_urls'][0]}\n{FIXTURE['source_urls'][1]}"
    warnings = validate_newsletter_draft(content, [item])
    assert not any(
        "numerical claim" in w or "URL is missing" in w or "limited" in w
        for w in warnings
    )
    omitted = validate_newsletter_draft(
        content.replace(FIXTURE["source_urls"][0], FIXTURE["original_url"]), [item]
    )
    assert any("supporting alternative" in w for w in omitted)
    social = content.replace(
        "## Food systems agreement", "Topic 1: Food systems agreement"
    )
    assert not any(
        "body paragraph" in w or "words" in w
        for w in validate_social_draft(social, [item])
    )


def test_stale_summary_cannot_justify_external_draft_figures():
    research, _ = service()
    item = draft(research.research(article()))
    item.summary = "Egypt received $900 million in disbursements."
    content = "## Agreement\n#FoodandWaterSecurity\nThe agreement targets $900 million."
    warnings = validate_newsletter_draft(content, [item])
    assert any('numerical claim "900 million"' in warning for warning in warnings)
    item.why_it_matters = "Unsupported achieved outcome"
    item.newsletter_angle = "Unsupported growth claim"
    item.sns_hook = "Unsupported promotional claim"
    for formatter in (format_newsletter_articles_for_prompt, format_social_articles_for_prompt):
        context = formatter([item])
        assert "Egypt received $900 million" not in context
        assert "Unsupported" not in context


def test_target_qualification_is_checked_in_introduction_and_headline():
    research, _ = service()
    item = draft(research.research(article()))
    content = 'Welcome. The institutions commit $750 million.\n\n## Institutions mobilize $750 million\n#FoodandWaterSecurity\n\nThe agreement targets up to $750 million.\n\nSources:\n' + FIXTURE['source_urls'][0]
    warnings = validate_newsletter_draft(content, [item])
    assert any('Newsletter introduction' in warning and 'qualification' in warning for warning in warnings)
    assert any('Newsletter story 1' in warning and 'qualification' in warning for warning in warnings)
    pact_warnings = validate_newsletter_draft(content.replace('Institutions mobilize $750 million', '$750 million pact'), [item])
    assert any('Newsletter story 1' in warning and 'qualification' in warning for warning in pact_warnings)


def test_inadequate_publisher_text_is_not_promoted_after_failed_research():
    from research_automation.utils.evidence import evidence_basis, has_article_evidence

    research, _ = service(external_research_search_budget=0)
    candidate = article()
    candidate.evidence_retrieval_status = "extracted"
    candidate.article_text = "A short headline."
    result = research.research(candidate)
    assert not has_article_evidence(candidate.evidence_retrieval_status, result)
    assert evidence_basis(candidate) == "Metadata or snippet only"


@pytest.mark.parametrize(
    "text",
    [
        "The World Bank announced $750 million for food security in 2024. " * 8,
        "IsDB and IFAD hosted a food security meeting on October 14, 2025. " * 8,
    ],
)
def test_false_event_matches_are_rejected(text):
    def verify(candidate, url, source, prior):
        return verdict() | {"timeframe_match": False, "event_type_match": False}

    research, _ = service(response_text=text, verify=verify)
    assert not research.research(article()).verified


def test_obvious_entity_collision_is_rejected_before_model_call():
    def never(*args):
        pytest.fail("Entity mismatch should be rejected before verification")

    research, _ = service(
        response_text="The World Bank mobilizes $750 million for food security. " * 8,
        verify=never,
    )
    result = research.research(article())
    assert not result.verified
    assert any("anchors" in item for item in result.limitations)


def test_fabricated_or_unqualified_points_are_rejected_and_status_warned():
    fabricated = [
        "$750 million has been disbursed.",
        "Egypt has been allocated $100 million.",
        "The investments are complete.",
        "up to $750 million in co-financing for food systems and rural transformation.",
    ]
    research, _ = service(verify=lambda *args: verdict() | {"facts": fabricated})
    assert not research.research(article()).verified
    research, _ = service()
    item = draft(research.research(article()))
    content = f"## Story\n#FoodandWaterSecurity\n$750 million has been disbursed in completed investments.\nSources:\n{FIXTURE['source_urls'][0]}"
    assert any(
        "financing status" in w for w in validate_newsletter_draft(content, [item])
    )


@pytest.mark.parametrize(
    "error",
    [
        httpx.ReadTimeout("fixture timeout"),
        ProviderError("bad JSON"),
        ProviderLimitError("429"),
    ],
)
def test_provider_failures_are_best_effort(error):
    research, _ = service(search_error=error)
    result = research.research(article())
    assert not result.verified
    assert result.limitations
    assert draft(result).canonical_url == FIXTURE["original_url"]
    assert format_social_articles_for_prompt([draft(result)])


def test_missing_credentials_and_exhausted_quota_and_unusable_content():
    settings = Settings(external_research_enabled=True)
    assert (
        ExternalResearchService(settings, verdict).research(article()).status
        == "missing_credentials"
    )
    research, calls = service(external_research_search_budget=0)
    assert research.research(article()).status == "budget_exhausted"
    assert calls == []
    research, _ = service(source_status=403)
    assert not research.research(article()).verified
    research, _ = service(response_text="Short excerpt.")
    assert not research.research(article()).verified


def test_empty_search_and_caching_and_query_and_retrieval_limits():
    research, calls = service()
    research.search.search_web = lambda **kwargs: []
    assert not research.research(article()).verified
    assert research.searches_used == 2
    research, calls = service(external_research_sources_per_article=1)
    first = research.research(article())
    assert research.research(article()).to_dict() == first.to_dict()
    assert len(calls) == 2
    assert research.searches_used == 1


def test_conflicting_source_is_quarantined_for_human_review():
    def verify(candidate, url, text, prior):
        return verdict() | (
            {"conflicts": ["Source gives a different target amount."]}
            if prior.facts
            else {}
        )

    research, _ = service(verify=verify)
    result = research.research(article())
    assert result.verified
    assert len(result.sources) == 1
    assert any("discrepancy" in item for item in result.limitations)
    assert any(
        "human review" in item for item in validate_social_draft("", [draft(result)])
    )


def test_ingestion_enrichment_wrapper_runs_after_retrieval(monkeypatch):
    research, _ = service()
    monkeypatch.setattr(
        "research_automation.pipeline.external_research.ExternalResearchService",
        lambda *args: research,
    )
    captured = []
    llm = SimpleNamespace(
        verify_external_source=verdict,
        enrich_article=lambda candidate: (
            captured.append(candidate.external_research) or EnrichedArticle("", "", 4)
        ),
    )
    enrich = _enrichment_callable(
        research.settings, IngestionOptions(dry_run=True), llm
    )
    enrich(article())
    assert captured[0].verified


def test_backfill_preserves_human_content_properties_and_is_retry_safe():
    research, _ = service()
    result = research.research(article())
    human = {
        "object": "block",
        "type": "paragraph",
        "paragraph": {"rich_text": [{"text": {"content": "Editor notes"}}]},
    }
    notion = MemoryNotion([human])
    apply_evidence_backfill(notion, "page", result)
    apply_evidence_backfill(notion, "page", result)
    assert len(notion.blocks) == 2
    assert notion.blocks[0]["paragraph"] == human["paragraph"]
    assert notion.properties == {"human_approval": "Use in Newsletter"}
    notes = _load_research_notes(notion, "page")
    assert notes["external_research"].verified
    assert notes["evidence_retrieval_status"] == "fetch_failed"


def test_backfill_retry_recovers_after_append_succeeded_but_response_timed_out():
    research, _ = service()
    result = research.research(article())
    notion = MemoryNotion()
    append = notion.append_block_children

    def ambiguous_append(*args):
        append(*args)
        raise httpx.ReadTimeout("Response lost after server applied append")

    notion.append_block_children = ambiguous_append
    with pytest.raises(httpx.ReadTimeout):
        apply_evidence_backfill(notion, "page", result)
    apply_evidence_backfill(notion, "page", result)
    assert len(notion.blocks) == 1
    assert _load_research_notes(notion, "page")["external_research"].verified


@pytest.mark.parametrize("status", [401, 402, 403, 429])
def test_web_search_entitlement_and_rate_errors(status):
    client = BraveSearchClient("fixture")
    client.client.close()
    client.client = httpx.Client(
        base_url="https://api.search.brave.com/res/v1",
        transport=httpx.MockTransport(lambda _: httpx.Response(status, json={})),
    )
    with pytest.raises(ProviderLimitError):
        client.search_web(query="test")


def test_web_response_bound_and_malformed_payload():
    client = BraveSearchClient("fixture", max_response_bytes=10)
    client.client.close()
    client.client = httpx.Client(
        base_url="https://api.search.brave.com/res/v1",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"unexpected": "x" * 100})
        ),
    )
    with pytest.raises(ProviderError, match="size"):
        client.search_web(query="test")


def test_compressed_brave_response_is_decoded_once():
    payload = {"web": {"results": [{"url": FIXTURE["source_urls"][0]}]}}
    client = BraveSearchClient("fixture")
    client.client.close()
    client.client = httpx.Client(
        base_url="https://api.search.brave.com/res/v1",
        transport=httpx.MockTransport(lambda request: httpx.Response(
            200, headers={"content-encoding": "gzip"},
            content=gzip.compress(json.dumps(payload).encode()),
        )),
    )
    assert client.search_web(query="fixture") == payload["web"]["results"]


def test_regional_reporting_is_ranked_after_official_sources():
    assert source_priority("https://www.spa.gov.sa/en/example") == 0
    assert source_priority("https://saudigazette.com.sa/article/example") == 1
    assert source_priority("https://iot.alriyadhdaily.com/article/example") == 1
    assert source_priority("https://unrelated-aggregator.example/article") == 3


def test_source_sentences_after_closing_quotes_and_datelines_keep_qualifiers():
    from research_automation.pipeline.external_research import (
        is_complete_source_statement,
    )
    point = "The institutions are developing a joint action plan."
    assert is_complete_source_statement(point, f'“Earlier statement.” {point}')
    point = "The commission signed contracts to purchase 94 trains."
    assert is_complete_source_statement(point, f'RIYADH — {point}')
    assert not is_complete_source_statement("$750 million was disbursed.", "No, $750 million was disbursed.")
    assert not is_complete_source_statement("$750 million in financing.", "Up to $750 million in financing.")


def test_llm_enrichment_keeps_verified_facts_even_if_model_rewrites_them(monkeypatch):
    research, _ = service()
    candidate = article()
    research.research(candidate)
    llm = LlmClient("openai", "fixture", "fixture", Settings().prompt_directory)
    prompts = []

    def generate(prompt):
        prompts.append(prompt)
        return {
            "story_type": "investment_financing",
            "is_new_development": True,
            "factual_points": ["The $750 million was disbursed."],
        }

    monkeypatch.setattr(llm, "_generate_json", generate)
    assert llm.enrich_article(candidate).factual_points == FIXTURE["facts"]
    assert "External sources verified" in prompts[0]
    assert FIXTURE["source_urls"][0] in prompts[0]


def test_existing_approved_article_preview_shares_external_facts_between_both_drafts():
    from scripts.run_weekly_drafts_local import _refresh_preview_evidence

    research, _ = service()
    newsletter = draft(None)
    social = draft(None)
    retriever = SimpleNamespace(
        retrieve=lambda candidate: SimpleNamespace(
            canonical_url=candidate.canonical_url,
            url_resolution_status="publisher_url",
            evidence_retrieval_status="fetch_failed",
            article_text="",
        )
    )
    llm = SimpleNamespace(
        enrich_article=lambda candidate: EnrichedArticle("Updated context", "", 4)
    )
    records = _refresh_preview_evidence(
        [newsletter], [social], llm, retriever, {}, research_service=research
    )
    assert len(records) == 1
    assert records[0].evidence_retrieval_status == "fetch_failed"
    assert records[0].evidence_basis == "External sources verified"
    assert set(records[0].alternative_urls) == set(FIXTURE["source_urls"])
    assert newsletter.factual_points == social.factual_points == FIXTURE["facts"]
    assert newsletter.canonical_url == social.canonical_url == FIXTURE["original_url"]


@pytest.mark.parametrize("apply", [False, True])
def test_single_record_command_is_read_only_unless_apply(monkeypatch, apply):
    from scripts import backfill_article_evidence as cli

    research, _ = service()
    result = research.research(article())
    settings = replace(research.settings, notion_article_queue_database_id="article-db")
    notion = SimpleNamespace(
        retrieve_page=lambda page_id: {"parent": {"database_id": "article-db"}}
    )
    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    monkeypatch.setattr(cli, "NotionClient", lambda *args: notion)
    monkeypatch.setattr(
        cli, "_page_to_draft_article", lambda *args, **kwargs: draft(result)
    )
    monkeypatch.setattr(
        cli,
        "ArticleRetriever",
        lambda: SimpleNamespace(
            retrieve=lambda candidate: SimpleNamespace(
                canonical_url=candidate.canonical_url,
                url_resolution_status="publisher_url",
                evidence_retrieval_status="fetch_failed",
                article_text="",
            )
        ),
    )
    monkeypatch.setattr(
        cli, "LlmClient", lambda *args: SimpleNamespace(verify_external_source=verdict)
    )
    monkeypatch.setattr(
        cli,
        "ExternalResearchService",
        lambda *args: SimpleNamespace(research=lambda candidate: result),
    )
    writes = []
    monkeypatch.setattr(
        cli, "apply_evidence_backfill", lambda *args: writes.append(args)
    )
    monkeypatch.setattr(
        "sys.argv",
        ["backfill_article_evidence.py", "page-id", *(["--apply"] if apply else [])],
    )
    cli.main()
    assert len(writes) == int(apply)
