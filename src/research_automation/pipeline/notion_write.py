"""Write helpers for the live Notion workflow."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from research_automation.clients.notion_client import NotionClient
from research_automation.models.article import Article, EnrichedArticle
from research_automation.notion_schema import (
    ARTICLE_QUEUE,
    NEWSLETTER_STATUS_IN_PROGRESS,
    NEWSLETTERS,
    SOCIAL_MEDIA,
    SOCIAL_REVIEWED_NOT_YET,
    SOCIAL_STATUS_READY,
)
from research_automation.pipeline.images import markdown_image_match
from research_automation.utils import notion_properties as props
from research_automation.utils.editorial_notes import split_editorial_points
from research_automation.utils.evidence import (
    ABSTRACT_CONTENT_LIMITATION,
    FEED_CONTENT_LIMITATION,
    evidence_basis,
    is_abstract_content,
    is_feed_content,
)
from research_automation.utils.evidence_selection import select_factual_points
from research_automation.utils.research_metadata import metadata_toggle
from research_automation.utils.topics import normalize_topics
from research_automation.utils.urls import is_google_news_url

logger = logging.getLogger(__name__)


def create_article_queue_page(
    notion: NotionClient,
    database_id: str,
    article: Article,
    dataset_meeting_page_id: str | None,
    *,
    enriched: EnrichedArticle | None = None,
    processed_at: datetime | None = None,
    queue_score: float | None = None,
    selection_reason: str = "",
    available_properties: set[str] | None = None,
    approved_topics: list[str] | None = None,
) -> dict[str, Any]:
    """Create one complete winner page after enrichment and final selection."""

    relation_ids = [article.source_page_id] if article.source_page_id else []
    dataset_relation_ids = [dataset_meeting_page_id] if dataset_meeting_page_id else []

    properties = {
            ARTICLE_QUEUE["title"]: props.title(article.title),
            ARTICLE_QUEUE["url"]: props.url(article.url),
            ARTICLE_QUEUE["canonical_url"]: props.url(article.canonical_url),
            ARTICLE_QUEUE["source"]: props.relation(relation_ids),
            ARTICLE_QUEUE["published_date"]: props.date_value(article.published_date),
            ARTICLE_QUEUE["collected_date"]: props.date_value(article.collected_date),
            ARTICLE_QUEUE["dataset_meeting"]: props.relation(dataset_relation_ids),
            ARTICLE_QUEUE["topic"]: props.multi_select(article.topic_focus),
            ARTICLE_QUEUE["region"]: props.multi_select(article.region),
            ARTICLE_QUEUE["status"]: props.select("New"),
            ARTICLE_QUEUE["processed"]: props.checkbox(False),
            ARTICLE_QUEUE["duplicate"]: props.checkbox(False),
            ARTICLE_QUEUE["url_hash"]: props.rich_text(article.url_hash),
            ARTICLE_QUEUE["content_hash"]: props.rich_text(article.content_hash),
    }
    if enriched is not None:
        properties.update(
            {
                ARTICLE_QUEUE["summary"]: props.rich_text(enriched.summary),
                ARTICLE_QUEUE["why_it_matters"]: props.rich_text(
                    enriched.why_it_matters
                ),
                ARTICLE_QUEUE["relevance_score"]: props.number(
                    enriched.relevance_score
                ),
                ARTICLE_QUEUE["newsletter_angle"]: props.rich_text(
                    enriched.newsletter_angle
                ),
                ARTICLE_QUEUE["sns_hook"]: props.rich_text(enriched.sns_hook),
                ARTICLE_QUEUE["topic"]: props.multi_select(enriched.topic),
                ARTICLE_QUEUE["region"]: props.multi_select(article.region),
                ARTICLE_QUEUE["processed"]: props.checkbox(True),
                ARTICLE_QUEUE["last_processed"]: props.date_value(
                    processed_at or article.collected_date
                ),
                ARTICLE_QUEUE["error_notes"]: props.rich_text(""),
            }
        )
    if available_properties is not None:
        if ARTICLE_QUEUE["queue_score"] in available_properties and queue_score is not None:
            properties[ARTICLE_QUEUE["queue_score"]] = props.number(queue_score)
        if ARTICLE_QUEUE["selection_reason"] in available_properties:
            properties[ARTICLE_QUEUE["selection_reason"]] = props.rich_text(
                selection_reason
            )
    if approved_topics is not None:
        topics = enriched.topic if enriched is not None else article.topic_focus
        properties[ARTICLE_QUEUE['topic']] = props.multi_select(normalize_topics(topics, approved_topics))
        unknown = [topic for topic in topics if not normalize_topics([topic], approved_topics)]
        if unknown:
            logger.warning('Topic labels omitted because they are not existing approved options: %s', unknown)
    children = _research_note_blocks(article, enriched) if enriched is not None else []
    return notion.create_page(
        database_id=database_id,
        properties=properties,
        children=children,
    )


def ensure_relation_contains(
    notion: NotionClient,
    page: dict[str, Any],
    property_name: str,
    target_page_ids: Iterable[str],
) -> None:
    """Ensure a relation property contains the requested page IDs."""

    existing_ids = relation_ids(page, property_name)
    merged_ids = list(dict.fromkeys([*existing_ids, *target_page_ids]))
    if merged_ids == existing_ids:
        return
    notion.update_page(page["id"], {property_name: props.relation(merged_ids)})


def relation_ids(page: dict[str, Any], property_name: str) -> list[str]:
    """Return relation page IDs from a page property."""

    relation_items = page.get("properties", {}).get(property_name, {}).get("relation", [])
    return [item.get("id", "") for item in relation_items if item.get("id")]


def mark_newsletter_ready_for_review(
    notion: NotionClient,
    newsletter_page_id: str,
) -> None:
    """Update newsletter status after generating a draft."""

    notion.update_page(
        newsletter_page_id,
        {
            NEWSLETTERS["status"]: props.status(NEWSLETTER_STATUS_IN_PROGRESS),
        },
    )


def mark_social_media_ready(
    notion: NotionClient,
    social_media_page_id: str,
) -> None:
    """Update social page statuses after generating a draft."""

    notion.update_page(
        social_media_page_id,
        {
            SOCIAL_MEDIA["content_status"]: props.status(SOCIAL_STATUS_READY),
            SOCIAL_MEDIA["reviewed"]: props.status(SOCIAL_REVIEWED_NOT_YET),
        },
    )


def replace_generated_section(
    notion: NotionClient,
    page_id: str,
    marker_name: str,
    content: str,
) -> None:
    """Replace one automation-managed top-level section on a Notion page."""

    start_marker = f"[AUTOMATION:{marker_name}:start]"
    end_marker = f"[AUTOMATION:{marker_name}:end]"

    existing_blocks = notion.list_block_children(page_id)
    delete_ids = _section_block_ids(existing_blocks, start_marker, end_marker)

    for block_id in reversed(delete_ids):
        notion.delete_block(block_id)

    children = [_paragraph_block(start_marker)]
    children.extend(_markdown_blocks(content))
    children.append(_paragraph_block(end_marker))
    notion.append_block_children(page_id, children)


def _section_block_ids(
    blocks: list[dict[str, Any]],
    start_marker: str,
    end_marker: str,
) -> list[str]:
    in_section = False
    collected: list[str] = []

    for block in blocks:
        plain_text = _block_plain_text(block)
        if plain_text == start_marker:
            in_section = True
            collected.append(block["id"])
            continue

        if in_section:
            collected.append(block["id"])
            if plain_text == end_marker:
                break

    return collected


def _markdown_blocks(content: str) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line in {"---", "***", "___"}:
            continue
        image = markdown_image_match(line)
        if image is not None:
            alt, url = image
            blocks.append(_image_block(url, alt))
            continue
        if line.startswith("### "):
            blocks.append(_rich_text_block("heading_3", line[4:]))
        elif line.startswith("## "):
            blocks.append(_rich_text_block("heading_2", line[3:]))
        elif line.startswith("# "):
            blocks.append(_rich_text_block("heading_1", line[2:]))
        elif line.startswith("- "):
            blocks.append(_rich_text_block("bulleted_list_item", line[2:]))
        elif _is_numbered_list_item(line):
            blocks.append(_rich_text_block("numbered_list_item", line.split(". ", 1)[1]))
        else:
            blocks.append(_paragraph_block(line))
    return blocks


def _is_numbered_list_item(line: str) -> bool:
    number, dot, remainder = line.partition(". ")
    return bool(number.isdigit() and dot and remainder)


def _research_note_blocks(
    article: Article,
    enriched: EnrichedArticle,
) -> list[dict[str, Any]]:
    """Build concise evidence notes without storing retrieved article bodies."""

    blocks = [_rich_text_block("heading_2", "Research Notes")]
    if article.canonical_url and not is_google_news_url(article.canonical_url):
        blocks.append(
            _paragraph_block(f"Resolved publisher URL: {article.canonical_url}")
        )
    status = article.evidence_retrieval_status.replace("_", " ").strip().title()
    blocks.append(_paragraph_block(f"Evidence retrieval status: {status or 'Unknown'}"))
    blocks.append(_paragraph_block(f"Original publisher: {article.source_name}"))
    blocks.append(_paragraph_block(f"Evidence basis: {evidence_basis(article)}"))
    if article.publication_kind:
        blocks.append(_paragraph_block(f'Publication kind: {article.publication_kind}'))
    if is_feed_content(article.evidence_retrieval_status):
        blocks.append(_paragraph_block(FEED_CONTENT_LIMITATION))
    research = article.external_research
    points = select_factual_points(enriched.factual_points)
    limitations = list(enriched.research_limitations)
    implications = list(enriched.editorial_implications)
    if research and research.verified:
        points = [
            f"{fact.text} [Source: {', '.join(fact.source_urls)}]"
            for fact in research.facts
        ]
    else:
        points, point_limits, point_implications = split_editorial_points(points)
        limitations.extend(point_limits)
        implications.extend(point_implications)
    if points:
        blocks.append(_rich_text_block("heading_3", "Key Factual Points"))
        blocks.extend(
            _rich_text_block("bulleted_list_item", point[:1800])
            for point in points
            if point.strip()
        )
    if research:
        blocks.append(_paragraph_block(f"External research status: {research.status}"))
        blocks.append(_rich_text_block("heading_3", "Alternative Sources"))
        for source in research.sources:
            blocks.append(_rich_text_block(
                "bulleted_list_item",
                f"{source.organization} | {source.published_date or 'Publication date unknown'} | "
                f"Source text retrieved: {source.text_retrieved} | {source.url}",
            ))
        limitations.extend(research.limitations)
    if implications:
        blocks.append(_rich_text_block('heading_3', 'Editorial Implications (analysis)'))
        blocks.extend(_rich_text_block('bulleted_list_item', point) for point in dict.fromkeys(implications))
    if is_abstract_content(article.evidence_retrieval_status):
        limitations.append(ABSTRACT_CONTENT_LIMITATION)
    if limitations:
        blocks.append(_rich_text_block('heading_3', 'Research Limitations (supplied material)'))
        blocks.extend(_rich_text_block('bulleted_list_item', point) for point in dict.fromkeys(limitations))
    if research:
        # A bounded machine-readable copy preserves claim attribution across reads.
        blocks.append(metadata_toggle(research))
    return blocks


def _paragraph_block(text: str) -> dict[str, Any]:
    return _rich_text_block("paragraph", text)


def _image_block(url: str, caption: str) -> dict[str, Any]:
    return {
        "object": "block",
        "type": "image",
        "image": {
            "type": "external",
            "external": {"url": url},
            "caption": props.rich_text_items(caption) if caption else [],
        },
    }


def _rich_text_block(block_type: str, text: str) -> dict[str, Any]:
    return {
        "object": "block",
        "type": block_type,
        block_type: {
            "rich_text": props.rich_text_items(text),
        },
    }


def _block_plain_text(block: dict[str, Any]) -> str:
    block_type = block.get("type", "")
    data = block.get(block_type, {})
    rich_text = data.get("rich_text", [])
    return "".join(item.get("plain_text", "") for item in rich_text).strip()
