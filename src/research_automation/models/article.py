"""Article domain model."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from research_automation.models.evidence import ExternalResearch
from research_automation.utils.dates import utc_now


@dataclass
class Article:
    """Normalized article record used throughout the pipeline."""

    title: str
    url: str
    canonical_url: str
    source_name: str
    source_page_id: str
    published_date: datetime | None = None
    collected_date: datetime = field(default_factory=utc_now)
    snippet: str = ""
    region: list[str] = field(default_factory=list)
    topic_focus: list[str] = field(default_factory=list)
    source_editorial_quality: float | None = None
    publisher_key: str = ""
    discovery_provider: str | None = None
    url_hash: str = ""
    content_hash: str = ""
    image_url: str = ""
    url_resolution_status: str = "not_attempted"
    evidence_retrieval_status: str = "not_attempted"
    article_text: str = ""
    external_research: ExternalResearch | None = None
    discovery_method: str = ""
    discovery_page: str = ""
    date_provenance: str = ""
    date_precision: str = ""
    feed_wrapper_replaced: bool = False
    discovery_origins: list[dict] = field(default_factory=list)
    google_news_resolution: dict = field(default_factory=dict)
    publication_kind: str = ""


@dataclass
class EnrichedArticle:
    """OpenAI-generated enrichment payload."""

    summary: str
    why_it_matters: str
    relevance_score: int
    topic: list[str] = field(default_factory=list)
    region: list[str] = field(default_factory=list)
    newsletter_angle: str = ""
    sns_hook: str = ""
    factual_points: list[str] = field(default_factory=list)
    editorial_significance: int = 3
    significance_reason: str = ""
    story_type: str = "other"
    is_new_development: bool | str = "unclear"
    research_limitations: list[str] = field(default_factory=list)
    editorial_implications: list[str] = field(default_factory=list)
