"""Run the AGBI regression entirely offline using synthetic HTTP and model fixtures."""

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx

from research_automation.clients.brave_search_client import BraveSearchClient
from research_automation.config import Settings
from research_automation.models.article import Article, EnrichedArticle
from research_automation.pipeline.article_retrieval import (
    ArticleRetriever,
    apply_retrieval_result,
)
from research_automation.pipeline.external_research import ExternalResearchService
from research_automation.pipeline.notion_write import _research_note_blocks


def main():
    fixtures = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
    data = json.loads(
        (fixtures / "isdb_ifad_research.json").read_text(encoding="utf-8")
    )
    print(data["fixture_notice"])

    def respond(request):
        if request.url.host == "api.search.brave.com":
            return httpx.Response(
                200,
                json={
                    "web": {"results": [{"url": url} for url in data["source_urls"]]}
                },
            )
        if request.url.host == "www.agbi.com":
            return httpx.Response(500)
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text="<article><p>" + " ".join(data["facts"]) + "</p></article>",
        )

    def verify(*args):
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
        ) | {"facts": data["facts"], "conflicts": [], "limitations": []}

    def display_notes(article, enriched):
        for block in _research_note_blocks(article, enriched):
            if block["type"] == "code":
                continue
            print(
                "".join(
                    item["text"]["content"]
                    for item in block[block["type"]]["rich_text"]
                )
            )

    settings = Settings(
        external_research_enabled=True, brave_search_api_key="offline-fixture"
    )
    article = Article(
        data["title"],
        data["original_url"],
        data["original_url"],
        "AGBI",
        "",
        published_date=datetime(2026, 10, 15, tzinfo=UTC),
        snippet=data["title"],
    )
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        retriever = ArticleRetriever(client=client)
        apply_retrieval_result(article, retriever.retrieve(article))
        print("\nBefore external research\n")
        display_notes(
            article,
            EnrichedArticle(article.title, "", 4, factual_points=[article.title]),
        )
        search = BraveSearchClient("offline-fixture")
        search.client.close()
        search.client = httpx.Client(
            base_url="https://api.search.brave.com/res/v1",
            transport=httpx.MockTransport(respond),
        )
        try:
            research = ExternalResearchService(
                settings, verify, search=search, retriever=retriever
            ).research(article)
        finally:
            search.client.close()
    print("\nAfter external research\n")
    display_notes(
        article,
        EnrichedArticle(
            article.title, "", 4, factual_points=[fact.text for fact in research.facts]
        ),
    )
    print("\nIllustrative newsletter text, authored for this synthetic fixture\n")
    print((fixtures / "isdb_ifad_newsletter.txt").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
