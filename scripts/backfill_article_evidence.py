"""Preview one existing Article Queue record's research. --apply upserts evidence only."""

import argparse
import json

from research_automation.clients.llm_client import LlmClient
from research_automation.clients.notion_client import NotionClient
from research_automation.config import load_settings
from research_automation.models.article import Article
from research_automation.pipeline.article_retrieval import (
    ArticleRetriever,
    apply_retrieval_result,
)
from research_automation.pipeline.draft import _page_to_draft_article
from research_automation.pipeline.evidence_backfill import apply_evidence_backfill
from research_automation.pipeline.external_research import ExternalResearchService


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("page_id", help="Existing Article Queue page ID")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Update only the managed research refresh block",
    )
    args = parser.parse_args()
    settings = load_settings()
    if not settings.external_research_enabled:
        parser.error("Enable EXTERNAL_RESEARCH_ENABLED to research this record")
    notion = NotionClient(settings.notion_token)
    page = notion.retrieve_page(args.page_id)
    parent_id = page.get("parent", {}).get("database_id", "").replace("-", "")
    if parent_id != settings.notion_article_queue_database_id.replace("-", ""):
        parser.error("Record must belong to the configured Article Queue database")
    draft = _page_to_draft_article(notion, {}, page, include_research_notes=True)
    article = Article(
        draft.title,
        draft.canonical_url,
        draft.resolved_publisher_url or draft.canonical_url,
        draft.source_name,
        "",
        published_date=draft.published_date,
        snippet='',  # Do not promote stored enrichment to original-source metadata.
    )
    apply_retrieval_result(article, ArticleRetriever().retrieve(article))
    llm = LlmClient(
        settings.llm_provider,
        settings.llm_model,
        settings.openai_api_key,
        settings.prompt_directory,
    )
    research = ExternalResearchService(settings, llm.verify_external_source).research(
        article
    )
    print(
        json.dumps(
            research.to_dict()
            if research
            else {"status": "publisher_evidence_available"},
            indent=2,
            ensure_ascii=False,
        )
    )
    if args.apply:
        if research is None or not research.verified:
            parser.error("No verified alternative evidence to apply")
        apply_evidence_backfill(notion, args.page_id, research)
        print("Updated the managed external research block.")


if __name__ == "__main__":
    main()
