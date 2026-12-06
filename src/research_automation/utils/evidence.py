"""Evidence provenance shared by enrichment, Research Notes, and drafting."""

FEED_CONTENT_STATUS = "feed_content"
ABSTRACT_CONTENT_LIMITATION = 'Publisher abstract only; full article body was not available in the supplied HTML. Do not infer results or methods beyond the abstract.'
FEED_CONTENT_LIMITATION = (
    "Feed-provided article content; completeness not verified. "
    "It may be an excerpt. Use only the supplied text."
)


def is_feed_content(status: str) -> bool:
    """Recognize both the in-memory and Research Notes status spellings."""

    return status.strip().casefold().replace(" ", "_") == FEED_CONTENT_STATUS


def has_article_evidence(status: str, external_research=None) -> bool:
    """Recognize usable article text without asserting that a feed is complete."""

    if external_research is not None:
        return external_research.verified
    return status.strip().casefold() == "extracted" or is_feed_content(status) or is_abstract_content(status)


def is_abstract_content(status: str) -> bool:
    return status.strip().casefold().replace(' ', '_') == 'abstract_only'


def evidence_basis(article) -> str:
    if article.external_research and article.external_research.verified:
        return "External sources verified"
    if article.external_research is None and is_abstract_content(article.evidence_retrieval_status):
        return 'Publisher abstract only'
    if (
        article.external_research is None
        and article.evidence_retrieval_status.strip().casefold() == "extracted"
    ):
        return "Publisher article extracted"
    if article.external_research is None and is_feed_content(
        article.evidence_retrieval_status
    ):
        return "Publisher feed content"
    context = getattr(article, "summary", getattr(article, "snippet", ""))
    if context or article.title:
        return "Metadata or snippet only"
    return "No usable evidence"


def supporting_urls(article) -> list[str]:
    research = article.external_research
    if research and research.verified:
        return list(
            dict.fromkeys(url for fact in research.facts for url in fact.source_urls)
        )
    return [article.resolved_publisher_url or article.canonical_url]


def authoritative_publisher_text(article) -> str:
    """Exclude inadequate original text when external research is the evidence basis."""

    if article.external_research is not None or not has_article_evidence(article.evidence_retrieval_status):
        return ""
    return getattr(article, "publisher_text", "")[:12000]


def factual_evidence_text(article) -> str:
    """Evidence for checks; generated summaries/commentary cannot corroborate claims."""
    research = article.external_research
    if research is not None:
        return '\n'.join(fact.text for fact in research.facts) if research.verified else ''
    if not has_article_evidence(article.evidence_retrieval_status):
        return ''
    return authoritative_publisher_text(article) or '\n'.join(article.factual_points)
