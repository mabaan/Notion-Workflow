"""Draft models used for newsletter and social generation."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from research_automation.models.evidence import ExternalResearch


@dataclass
class DraftArticle:
    """Article context used when generating weekly drafts."""

    title: str
    source_name: str
    canonical_url: str
    summary: str = ""
    why_it_matters: str = ""
    newsletter_angle: str = ""
    sns_hook: str = ""
    topic: list[str] = field(default_factory=list)
    region: list[str] = field(default_factory=list)
    relevance_score: int = 0
    image_url: str = ""
    factual_points: list[str] = field(default_factory=list)
    evidence_retrieval_status: str = ""
    resolved_publisher_url: str = ""
    image_provider: str = ""
    external_research: ExternalResearch | None = None
    published_date: datetime | None = None
    publisher_text: str = ""
    publication_kind: str = ""
    research_limitations: list[str] = field(default_factory=list)
    editorial_implications: list[str] = field(default_factory=list)
