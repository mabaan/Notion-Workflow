"""Opt-in, run-bounded research of inaccessible selected articles."""

from __future__ import annotations

import re
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
from hashlib import sha256

import httpx
from openai import OpenAIError

from research_automation.clients.brave_search_client import BraveSearchClient
from research_automation.clients.discovery_common import ProviderLimitError
from research_automation.config import Settings
from research_automation.models.article import Article
from research_automation.models.evidence import (
    EvidenceFact,
    EvidenceSource,
    ExternalResearch,
)
from research_automation.pipeline.article_retrieval import (
    MINIMUM_TEXT_CHARS,
    ArticleRetriever,
)
from research_automation.utils.evidence import has_article_evidence
from research_automation.utils.evidence_selection import (
    MAX_CANDIDATE_POINTS,
    select_factual_points,
)
from research_automation.utils.urls import clean_url, hostname_matches, url_hostname

# Conservative source policy. Unrecognized domains remain candidates for human review.
OFFICIAL_DOMAINS = (
    "isdb.org",
    "ifad.org",
    "worldbank.org",
    "imf.org",
    "fao.org",
    "un.org",
    "irena.org",
    "iea.org",
    "oecd.org",
    "ebrd.com",
    "afdb.org",
    "adb.org",
    "europa.eu",
    "wfp.org",
    "unfccc.int",
    "masdar.ae",
    "acwapower.com",
)
NEWS_DOMAINS = (
    "reuters.com",
    "apnews.com",
    "ft.com",
    "bbc.com",
    "bloomberg.com",
    "agbi.com",
    "thenationalnews.com",
    "saudigazette.com.sa",
    "alriyadhdaily.com",
)


def source_priority(url: str) -> int:
    host = url_hostname(url)
    if any(hostname_matches(host, domain) for domain in OFFICIAL_DOMAINS) or re.search(
        r"\.gov(?:\.[a-z]{2})?$", host
    ):
        return 0
    if any(hostname_matches(host, domain) for domain in NEWS_DOMAINS):
        return 1
    if host.endswith((".edu", ".ac.uk")):
        return 2
    return 3


def research_queries(article: Article) -> list[str]:
    # Retain named entities, amounts and event wording instead of expanding guessed entities.
    title = " ".join(article.title.split())[:300]
    if article.source_name:
        title = re.split(r'\s+[-|]\s+' + re.escape(article.source_name) + r'(?:\b|$)', title, maxsplit=1, flags=re.I)[0]
    timeframe = (
        article.published_date.strftime("%B %Y") if article.published_date else ""
    )
    return [
        f"{title} official announcement".strip(),
        f"{title} {timeframe}".strip(),
    ]


def event_anchors_match(article: Article, text: str) -> bool:
    """Reject obvious keyword collisions before spending a verification call."""

    aliases = {
        "isdb": "islamic development bank",
        "ifad": "international fund for agricultural development",
        "fao": "food and agriculture organization",
    }

    def normalized(value):
        value = value.casefold()
        for acronym, expanded in aliases.items():
            value = value.replace(expanded, acronym)
        return value

    title = normalized(article.title)
    source = normalized(text)
    for acronym in aliases:
        if re.search(rf"\b{acronym}\b", title) and not re.search(
            rf"\b{acronym}\b", source
        ):
            return False
    tokens = set(re.findall(r"[a-z]{3,}|\d+", title)) - {
        "the",
        "for",
        "and",
        "with",
        "from",
        "million",
        "billion",
        "new",
        "will",
        "mobilise",
        "mobilize",
        "announces",
        "announce",
        "plan",
        "plans",
    }
    return (
        len(tokens & set(re.findall(r"[a-z]{3,}|\d+", source))) >= min(3, len(tokens))
        and len(tokens) >= 2
    )


def _statement_spans(text):
    masked = re.sub(r'\b(?:Dr|Mr|Mrs|Ms|Prof|Co|Ltd|Inc|Fig|No|St|vs|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.',
                    lambda match: match.group()[:-1] + '\ue000', text)
    start = 0
    for match in re.finditer(r'[.!?]["”’\)\]]*(?:\s+|(?=[A-Z])|$)', masked):
        end = match.end()
        while end > start and text[end - 1].isspace():
            end -= 1
        left = start
        while left < end and text[left].isspace():
            left += 1
        yield left, end
        start = match.end()


def candidate_statements(text: str) -> dict[str, str]:
    """Stable IDs for eligible complete statements in the existing verifier call."""
    if text.startswith('Source publication metadata:') and '\nSource text:\n' in text:
        text = text.split('\nSource text:\n', 1)[1]
    text = ' '.join(text.split())
    statements = []
    dateline = ''
    for start, end in _statement_spans(text):
        point = text[start:end].strip('"“”‘’')
        if re.fullmatch(r'[A-Z][A-Za-z ,–—-]+,? \d{1,2} [A-Z][a-z]+ \d{4}\.', point):
            dateline = point
            continue
        if dateline:
            combined = dateline + ' ' + point
            if len(combined.split()) <= 55 and len(combined) <= 400:
                point = combined
            dateline = ''
        if 5 <= len(point.split()) <= 55 and len(point) <= 400:
            statements.append(point)
    return {f's{index}': point for index, point in enumerate(statements[:MAX_CANDIDATE_POINTS], 1)}


def is_complete_source_statement(point: str, text: str) -> bool:
    """Require both boundaries, allowing adjacent sentences but not a Dr. fragment."""
    if not point or point[-1:] not in '.!?':
        return False
    text = ' '.join(text.split())
    starts, ends = set(), set()
    for start, end in _statement_spans(text):
        starts.add(start)
        while start < end and text[start] in '"“‘':
            start += 1
            starts.add(start)
        while end > start and text[end - 1] in '"”’)]':
            end -= 1
        ends.add(end)
        dateline = re.match(r'[A-Z][A-Z ,]{1,60}\s*[—–-]\s*', text[start:end])
        if dateline:
            starts.add(start + dateline.end())
    return any(match.start() in starts and match.end() in ends for match in re.finditer(re.escape(point), text))


def _trace(result, stage, **details):
    if len(result.diagnostics) < 40:
        result.diagnostics.append({'stage': stage, **details})


@dataclass
class ExternalResearchService:
    settings: Settings
    verify: Callable[[Article, str, str, ExternalResearch], dict]
    search: BraveSearchClient | None = None
    retriever: ArticleRetriever | None = None
    searches_used: int = 0
    disabled_reason: str = ""
    cache: dict = field(default_factory=dict)
    search_cache: dict = field(default_factory=dict)
    source_cache: dict = field(default_factory=dict)

    def research(self, article: Article) -> ExternalResearch | None:
        """Keep publisher provenance intact and fail closed to metadata on weak evidence."""

        if not self.settings.external_research_enabled:
            return None
        if (
            has_article_evidence(article.evidence_retrieval_status)
            and len(article.article_text.strip()) >= MINIMUM_TEXT_CHARS
        ):
            article.external_research = None
            return None
        key = (
            clean_url(article.canonical_url or article.url),
            article.title.casefold(),
            article.evidence_retrieval_status,
        )
        if key not in self.cache:
            self.cache[key] = self._research(article)
        article.external_research = deepcopy(self.cache[key])
        return article.external_research

    def _research(self, article: Article) -> ExternalResearch:
        result = ExternalResearch(
            article.canonical_url or article.url, article.evidence_retrieval_status
        )
        if not self.settings.brave_search_api_key and self.search is None:
            result.status = "missing_credentials"
            result.limitations.append("Brave Web Search credentials are unavailable.")
            return result
        if self.disabled_reason:
            result.status = "provider_unavailable"
            result.limitations.append(self.disabled_reason)
            return result
        attempts = 0
        seen = {clean_url(article.canonical_url), clean_url(article.url)}
        owned_search = self.search is None
        search = self.search or BraveSearchClient(
            self.settings.brave_search_api_key,
            timeout_seconds=self.settings.external_research_timeout_seconds,
            max_response_bytes=self.settings.external_research_max_response_bytes,
        )
        try:
            for query in research_queries(article)[
                : self.settings.external_research_queries_per_article
            ]:
                if query not in self.search_cache:
                    if (
                        self.searches_used
                        >= self.settings.external_research_search_budget
                    ):
                        result.limitations.append(
                            "External research search budget exhausted."
                        )
                        result.status = "budget_exhausted"
                        _trace(result, 'search', query=query, outcome='budget_exhausted')
                        break
                    self.searches_used += 1
                    self.search_cache[query] = search.search_web(
                        query=query,
                        count=self.settings.external_research_results_per_query,
                    )
                candidates = self.search_cache[query][
                    : self.settings.external_research_results_per_query
                ]
                _trace(result, 'search', query=query, request_count=self.searches_used,
                       candidate_urls=[str(item.get('url', '')) for item in candidates])
                for candidate in sorted(
                    candidates,
                    key=lambda item: source_priority(str(item.get("url", ""))),
                ):
                    url = clean_url(str(candidate.get("url", "")))
                    if (
                        url in seen
                        or not url.startswith(("https://", "http://"))
                        or source_priority(url) > 2
                    ):
                        _trace(result, 'candidate', url=url, outcome='skipped_duplicate_or_ineligible', priority=source_priority(url))
                        continue
                    seen.add(url)
                    if attempts >= self.settings.external_research_sources_per_article:
                        break
                    attempts += 1
                    self._collect_source(article, candidate, url, result)
                if (
                    result.facts
                    or attempts >= self.settings.external_research_sources_per_article
                ):
                    break
        except ProviderLimitError:
            self.disabled_reason = (
                "Brave Web Search entitlement, quota or rate limit unavailable."
            )
            result.status = "provider_unavailable"
            result.limitations.append(self.disabled_reason)
        except (httpx.HTTPError, ValueError, RuntimeError):
            result.status = "provider_error"
            result.limitations.append("External search failed or timed out.")
        finally:
            if owned_search:
                search.client.close()
        if result.facts:
            result.status = "verified"
        elif not result.limitations:
            result.limitations.append(
                "No accessible credible source could be verified as the same event. Search snippets were excluded."
            )
        return result

    def _collect_source(self, article, candidate, url, result):
        try:
            if url not in self.source_cache:
                source_article = Article(
                    str(candidate.get("title", "")), url, url, url_hostname(url), ""
                )
                if self.retriever is not None:
                    retrieval = self.retriever.retrieve(source_article)
                else:
                    with httpx.Client(
                        follow_redirects=True,
                        timeout=self.settings.external_research_timeout_seconds,
                    ) as client:
                        retrieval = ArticleRetriever(
                            client=client,
                            max_response_bytes=self.settings.external_research_max_response_bytes,
                        ).retrieve(source_article)
                self.source_cache[url] = retrieval
            retrieval = self.source_cache[url]
            _trace(result, 'retrieval', url=url, status=retrieval.evidence_retrieval_status,
                   text_characters=len(retrieval.article_text), publication_date=retrieval.source_publication_date,
                   text_sha256=sha256(retrieval.article_text.encode('utf-8')).hexdigest())
            if (
                retrieval.evidence_retrieval_status != "extracted"
                or len(retrieval.article_text.strip()) < MINIMUM_TEXT_CHARS
            ):
                result.limitations.append(
                    f"Alternative source text unavailable ({retrieval.evidence_retrieval_status}): {url}"
                )
                return
            source_url = clean_url(retrieval.canonical_url)
            if source_url in {source.url for source in result.sources}:
                return
            if source_priority(source_url) > 2:
                result.limitations.append(
                    f"Alternative source redirected outside recognized sources: {url}"
                )
                return
            if not event_anchors_match(article, retrieval.article_text):
                result.limitations.append(
                    f"Event anchors did not match original metadata: {url}"
                )
                return
            publication_date = retrieval.source_publication_date
            verification_text = retrieval.article_text
            if publication_date:
                verification_text = f"Source publication metadata: {publication_date}\nSource text:\n{verification_text}"
            verdict = self.verify(article, source_url, verification_text, result)
            # Each dimension must be explicitly checked, including unknown or incompatible dates.
            checks = (
                "same_event",
                "entities_match",
                "event_type_match",
                "timeframe_match",
                "details_match",
                "location_compatible",
            )
            _trace(result, 'event_verification', url=source_url,
                   checks={name: verdict.get(name) for name in checks}, conflicts=verdict.get('conflicts', [])[:3])
            if not all(verdict.get(name) is True for name in checks):
                failed_checks = ', '.join(name for name in checks if verdict.get(name) is not True)
                result.limitations.append(
                    f"Same-event verification rejected source ({failed_checks}): {url}"
                )
                result.limitations.extend(
                    f"Unresolved source discrepancy at {url}: {str(item)[:400]}"
                    for item in verdict.get("conflicts", [])[:3]
                )
                return
            conflicts = verdict.get("conflicts", [])
            if conflicts:
                result.limitations.append(
                    f"Source discrepancy requires human review at {url}: {str(conflicts)[:500]}"
                )
                return
            text = " ".join(retrieval.article_text.split())
            facts = []
            corroborated = False
            indexed = candidate_statements(text)
            proposed = [indexed.get(key, '') for key in verdict.get('fact_ids', [])[:MAX_CANDIDATE_POINTS]] if 'fact_ids' in verdict else verdict.get('facts', [])[:MAX_CANDIDATE_POINTS]
            rejected_points = []
            for point in proposed:
                # Store short complete source sentences. The model cannot rewrite status or allocations.
                if not isinstance(point, str):
                    rejected_points.append({'reason': 'not_a_string'})
                    continue
                point = " ".join(point.split())
                size = len(point.split())
                if not 5 <= size <= 55 or len(point) > 400:
                    rejected_points.append({'reason': 'empty_unknown_id_or_size_limit', 'text': point[:400]})
                    continue
                if not is_complete_source_statement(point, text):
                    rejected_points.append({'reason': 'not_a_complete_exact_source_statement', 'text': point[:400]})
                    continue
                existing = next(
                    (fact for fact in result.facts if fact.text == point), None
                )
                if existing:
                    if source_url not in existing.source_urls:
                        existing.corroborating_urls.append(source_url)
                    corroborated = True
                    continue
                if not any(fact.text == point for fact in facts):
                    facts.append(EvidenceFact(point, source_url))
            source_selection = set(select_factual_points(fact.text for fact in facts))
            facts = [fact for fact in facts if fact.text in source_selection]
            _trace(result, 'evidence_selection', url=source_url, source_statement_count=len(indexed),
                   proposed_count=len(proposed), accepted_count=len(facts), corroborated=corroborated,
                   rejected=rejected_points[:8])
            if not facts and not corroborated:
                result.limitations.append(f'Source event verified but no complete eligible factual points retained: {source_url}')
            if facts or corroborated:
                result.sources.append(
                    EvidenceSource(
                        source_url,
                        url_hostname(source_url),
                        publication_date,
                    )
                )
                combined = [*result.facts, *facts]
                selection = set(select_factual_points(fact.text for fact in combined))
                result.facts = [fact for fact in combined if fact.text in selection]
                result.limitations.extend(
                    str(value)[:400] for value in verdict.get("limitations", [])[:4]
                )
                if not publication_date:
                    result.limitations.append(f'Source publication date not established by retrieved publication metadata: {source_url}')
        except (
            httpx.HTTPError,
            OpenAIError,
            RuntimeError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
        ):
            result.limitations.append(
                f"Alternative source retrieval or verification failed: {url}"
            )
