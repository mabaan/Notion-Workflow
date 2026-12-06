"""End-to-end pool-wide ingestion orchestration."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from research_automation.clients.article_classifier import ArticleClassifier
from research_automation.clients.llm_client import LlmClient
from research_automation.clients.notion_client import NotionClient
from research_automation.config import Settings
from research_automation.models.article import Article
from research_automation.models.candidate import CandidateEvaluation, CandidateResult
from research_automation.models.source import SourceAttempt
from research_automation.notion_schema import ARTICLE_QUEUE
from research_automation.pipeline.article_retrieval import ArticleRetrievalResult
from research_automation.pipeline.candidate_audit import write_candidate_audit
from research_automation.pipeline.candidate_ranking import evaluate_candidate_pool
from research_automation.pipeline.collect import CollectionResult, collect_articles
from research_automation.pipeline.deduplicate import SeenArticleStore
from research_automation.pipeline.direct_site_discovery import supplement_articles
from research_automation.pipeline.discovery import DiscoveryService
from research_automation.pipeline.google_news_resolver import (
    GoogleNewsResolvingRetriever,
)
from research_automation.pipeline.luna_selection import (
    classify_luna_candidates,
    enrich_luna_candidates,
    finish_luna_evaluation,
)
from research_automation.pipeline.notion_write import create_article_queue_page
from research_automation.pipeline.selection import (
    SelectionResult,
    WeeklyQueueState,
    load_weekly_queue_state,
    select_final_candidates,
    weekly_capacity_snapshot,
)
from research_automation.pipeline.source_health import (
    select_due_sources,
    update_source_health,
)
from research_automation.pipeline.source_registry import load_active_sources
from research_automation.pipeline.weekly_pages import (
    ensure_current_weekly_pages,
    find_dataset_meeting_for_week,
)
from research_automation.utils.dates import current_workweek, utc_now
from research_automation.utils.regions import TARGET_REGION_ORDER, target_deficits

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class IngestionOptions:
    dry_run: bool = False
    no_enrich: bool = False
    all_sources: bool = False
    limit: int | None = None


@dataclass
class IngestionReport:
    existing_region_counts: dict[str, int]
    initial_deficits: dict[str, int]
    due_sources: list[str]
    skipped_sources: list[str]
    attempts: list[SourceAttempt]
    collected_count: int
    discovered_count: int
    evaluation: CandidateEvaluation
    selection: SelectionResult
    pages_created: int = 0
    page_errors: list[str] = field(default_factory=list)
    provider_requests: dict[str, int] = field(default_factory=dict)
    dry_run: bool = False
    audit_path: Path | None = None
    selection_mode: str = "deterministic"
    enrichment_budget: dict[str, int] = field(default_factory=dict)
    direct_site_discovery: dict = field(default_factory=dict)
    google_news_url_resolution_enabled: bool = False
    weekly_capacity: dict[str, int] = field(default_factory=dict)


def run_ingestion(
    settings: Settings,
    options: IngestionOptions,
    *,
    notion=None,
    llm_client=None,
    article_classifier=None,
    collector: Callable[[list], CollectionResult] = collect_articles,
    discovery_factory: Callable[[Settings, list], DiscoveryService] = DiscoveryService,
    retrieve_article: Callable[[Article], ArticleRetrievalResult] | None = None,
    direct_collector: Callable | None = None,
    output: Callable[[str], None] = print,
) -> IngestionReport:
    """Evaluate the complete bounded pool before creating any Article Queue page."""

    settings.validate()
    if settings.direct_site_discovery_enabled and not options.dry_run:
        raise ValueError("DIRECT_SITE_DISCOVERY_ENABLED is shadow-only and requires --dry-run")
    if options.no_enrich and not options.dry_run:
        raise ValueError("--no-enrich is read-only and requires --dry-run")
    requested_limit = options.limit if options.limit is not None else settings.max_articles_per_run
    if requested_limit <= 0:
        raise ValueError("--limit must be greater than zero")
    run_limit = min(requested_limit, settings.max_articles_per_run)
    now = utc_now()
    workweek = current_workweek()
    notion = notion or NotionClient(token=settings.notion_token)

    sources = load_active_sources(notion, settings)
    if settings.google_news_url_resolution_enabled and retrieve_article is not None:
        retrieve_article = GoogleNewsResolvingRetriever(
            retrieve_article, sources, max_resolution_attempts=settings.article_enrichment_max_budget,
        )
    due_sources = select_due_sources(sources, now, all_sources=options.all_sources)
    due_ids = {source.notion_page_id for source in due_sources}
    skipped_due = [
        source.name
        for source in sources
        if source.source_type == "Publisher" and source.notion_page_id not in due_ids
    ]

    # Read existing queue capacity before weekly setup can create/update pages.
    dataset = find_dataset_meeting_for_week(notion, settings, workweek)
    dataset_meeting_page_id = dataset.get("id") if dataset else None
    weekly_state = load_weekly_queue_state(
        notion, settings, dataset_meeting_page_id
    )
    initial_deficits = target_deficits(
        weekly_state.region_counts, settings.weekly_region_targets
    )
    capacity = weekly_capacity_snapshot(weekly_state, settings.weekly_region_targets, requested_limit)
    run_limit = min(run_limit, capacity["remaining_weekly_capacity"])
    capacity["effective_run_capacity"] = run_limit
    if run_limit == 0:
        report = IngestionReport(
            existing_region_counts=dict(weekly_state.region_counts), initial_deficits=initial_deficits,
            due_sources=[source.name for source in due_sources], skipped_sources=skipped_due,
            attempts=[], collected_count=0, discovered_count=0, evaluation=CandidateEvaluation(),
            selection=select_final_candidates(
                [], weekly_state=weekly_state, targets=settings.weekly_region_targets,
                run_limit=0, publisher_cap=settings.max_articles_per_publisher_per_week,
            ),
            provider_requests={"brave": 0, "newsapi": 0}, dry_run=options.dry_run,
            selection_mode=settings.article_selection_mode, weekly_capacity=capacity,
            enrichment_budget={
                "initial": settings.enrichment_initial_budget,
                "maximum": settings.article_enrichment_max_budget,
                "backfill_batch": settings.article_enrichment_backfill_batch,
                "attempted": 0,
            } if settings.article_selection_mode == "luna" else {},
            google_news_url_resolution_enabled=settings.google_news_url_resolution_enabled,
        )
        return _complete_ingestion_report(report, settings, now, output)
    if not options.dry_run:
        dataset_meeting_page_id = ensure_current_weekly_pages(
            notion, settings, reference_date=workweek.start,
        ).dataset_meeting_id

    collection = collector(due_sources)
    articles = collection.articles
    direct_site_metrics = {}
    if settings.direct_site_discovery_enabled:
        supplement = (direct_collector or supplement_articles)(
            articles, due_sources, now=now, freshness_days=settings.article_freshness_days,
        )
        articles = supplement.articles
        direct_site_metrics = {"enabled": True, "shadow_only": True, "sources": supplement.sources}
    if not options.dry_run:
        for attempt in collection.attempts:
            try:
                update_source_health(notion, attempt)
            except Exception:
                logger.exception("Failed to update source health for %s", attempt.source_name)

    store = SeenArticleStore(settings.seen_articles_path)
    excluded_urls = set(weekly_state.existing_urls)
    excluded_urls.update(
        str(record.get("canonical_url") or "") for record in store.records.values()
    )
    enrich_callable = (
        _enrichment_callable(settings, options, llm_client)
        if any(initial_deficits.values())
        else None
    )
    if settings.article_selection_mode == "luna":
        evaluation, selection, discovered, discovery = _evaluate_luna_ingestion(
            settings, options, articles=articles, sources=sources,
            classifier=article_classifier, enrich=enrich_callable, retrieve=retrieve_article,
            now=now, excluded_urls=excluded_urls, store=store,
            weekly_state=weekly_state, deficits=initial_deficits, run_limit=run_limit,
            discovery_factory=discovery_factory,
        )
    else:
        attempted_urls: set[str] = set()
        feed_evaluation = evaluate_candidate_pool(
            articles,
            deficits=initial_deficits,
            settings=settings,
            enrich=enrich_callable,
            retrieve=retrieve_article,
            now=now,
            excluded_urls=excluded_urls,
            phase_ceiling_per_region=settings.article_shortlist_initial_per_region,
            attempted_urls=attempted_urls,
        )
        feed_selection = select_final_candidates(
            [result for result in feed_evaluation.results if result.eligible],
            weekly_state=weekly_state,
            targets=settings.weekly_region_targets,
            run_limit=run_limit,
            publisher_cap=settings.max_articles_per_publisher_per_week,
        )

        discovery = discovery_factory(settings, sources)
        expansion_evaluation = CandidateEvaluation()
        discovered = []
        if (
            any(feed_selection.shortages.values())
            and len(feed_selection.winners) < run_limit
            and not options.no_enrich
        ):
            known_hashes = set(store.records)
            known_hashes.update(
                result.article.url_hash for result in feed_evaluation.results
                if result.article.url_hash
            )
            discovered = discovery.discover_articles(
                feed_selection.shortages,
                max_per_region=settings.article_shortlist_max_per_region,
                excluded_hashes=known_hashes,
            )
            deferred_feed_articles = [
                result.article
                for result in feed_evaluation.results
                if result.rejection_reason == "shortlist deferred"
                and feed_selection.shortages.get(result.target_region or "", 0) > 0
            ]
            expansion_pool = [*deferred_feed_articles, *discovered]
            if expansion_pool:
                expansion_evaluation = evaluate_candidate_pool(
                    expansion_pool,
                    deficits=feed_selection.shortages,
                    settings=settings,
                    enrich=enrich_callable,
                    retrieve=retrieve_article,
                    now=now,
                    excluded_urls=excluded_urls,
                    already_shortlisted=feed_evaluation.shortlisted_counts,
                    first_batch_size=2,
                    stop_when_qualified=False,
                    reserve_discovery=True,
                    attempted_urls=attempted_urls,
                    phase="expansion",
                )

        evaluation = _merge_evaluations(feed_evaluation, expansion_evaluation)
        selection = select_final_candidates(
            [result for result in evaluation.results if result.eligible],
            weekly_state=weekly_state,
            targets=settings.weekly_region_targets,
            run_limit=run_limit,
            publisher_cap=settings.max_articles_per_publisher_per_week,
        )

    all_attempts = [*collection.attempts, *discovery.attempts]
    if not options.dry_run:
        for attempt in discovery.attempts:
            try:
                update_source_health(notion, attempt)
            except Exception:
                logger.exception("Failed to update provider health for %s", attempt.source_name)

    pages_created = 0
    page_errors: list[str] = []
    actual_state = _copy_weekly_state(weekly_state)
    if not options.dry_run:
        article_database = notion.retrieve_database(settings.notion_article_queue_database_id)
        article_property_schema = article_database.get("properties", {})
        available_properties = set(article_property_schema)
        if article_property_schema.get(ARTICLE_QUEUE["queue_score"], {}).get("type") != "number":
            available_properties.discard(ARTICLE_QUEUE["queue_score"])
        if article_property_schema.get(ARTICLE_QUEUE["selection_reason"], {}).get("type") != "rich_text":
            available_properties.discard(ARTICLE_QUEUE["selection_reason"])
        for optional_name in (
            ARTICLE_QUEUE["queue_score"],
            ARTICLE_QUEUE["selection_reason"],
        ):
            if optional_name not in available_properties:
                logger.info(
                    "Article Queue has no %s property; value will remain in run logs.",
                    optional_name,
                )
        for winner in selection.winners:
            try:
                page = create_article_queue_page(
                    notion,
                    settings.notion_article_queue_database_id,
                    winner.article,
                    dataset_meeting_page_id,
                    enriched=winner.enrichment,
                    processed_at=now,
                    queue_score=winner.queue_score,
                    selection_reason=winner.selection_reason,
                    available_properties=available_properties,
                    approved_topics=[option['name'] for option in article_property_schema[ARTICLE_QUEUE['topic']].get('multi_select', {}).get('options', [])]
                    if ARTICLE_QUEUE['topic'] in article_property_schema else None,
                )
            except Exception as exc:
                message = f"{winner.article.title}: {exc}"
                page_errors.append(message)
                logger.exception("Failed to create Article Queue winner %s", winner.article.title)
                continue
            pages_created += 1
            _add_winner_to_state(actual_state, winner)
            store.record(
                url_hash=winner.article.url_hash,
                title=winner.article.title,
                canonical_url=winner.article.canonical_url,
                source=winner.article.source_name,
                notion_page_id=page["id"],
                created_at=now.isoformat(),
            )
        selection.final_state = actual_state
        selection.shortages = target_deficits(
            actual_state.region_counts, settings.weekly_region_targets
        )

    report = IngestionReport(
        existing_region_counts=dict(weekly_state.region_counts),
        initial_deficits=initial_deficits,
        due_sources=[source.name for source in due_sources],
        skipped_sources=[*skipped_due, *collection.skipped_sources],
        attempts=all_attempts,
        collected_count=len(collection.articles),
        discovered_count=len(discovered),
        evaluation=evaluation,
        selection=selection,
        pages_created=pages_created,
        page_errors=page_errors,
        provider_requests={
            "brave": discovery.budget.brave_requests,
            "newsapi": discovery.budget.newsapi_requests,
        },
        dry_run=options.dry_run,
        selection_mode=settings.article_selection_mode,
        enrichment_budget=(
            {
                "initial": settings.enrichment_initial_budget,
                "maximum": settings.article_enrichment_max_budget,
                "backfill_batch": settings.article_enrichment_backfill_batch,
                "attempted": sum(result.enrichment_attempted for result in evaluation.results),
            } if settings.article_selection_mode == "luna" else {}
        ),
        direct_site_discovery=direct_site_metrics,
        google_news_url_resolution_enabled=settings.google_news_url_resolution_enabled,
        weekly_capacity=capacity,
    )
    return _complete_ingestion_report(report, settings, now, output)


def _complete_ingestion_report(report, settings, now, output):
    """Keep the same local audit/console trail for active and full-week runs."""

    try:
        report.audit_path = write_candidate_audit(report, settings.candidate_audit_directory, now)
    except OSError:
        logger.warning("Could not write local candidate audit", exc_info=True)
    print_ingestion_report(report, output=output)
    return report


def print_ingestion_report(
    report: IngestionReport,
    *,
    output: Callable[[str], None] = print,
) -> None:
    """Print the dry-run/live audit trail required for safe operation."""

    output(f"Article selection mode: {report.selection_mode}")
    if report.enrichment_budget:
        output(f"Enrichment budget: {report.enrichment_budget}")
    for classification in report.evaluation.classification_reports:
        output(
            f"Classification: model={classification.model}; requests={classification.request_count}; "
            f"usage={classification.token_usage}; unresolved={len(classification.failed_ids)}; "
            f"requests without usage={classification.requests_without_usage}"
        )
    output("Existing weekly counts: " + _format_regions(report.existing_region_counts))
    if report.weekly_capacity:
        for label, key in (
            ("Weekly article target", "weekly_total_target"),
            ("Existing weekly total", "existing_weekly_total"),
            ("Remaining weekly capacity", "remaining_weekly_capacity"),
            ("Requested run limit", "requested_run_limit"),
            ("Effective run capacity", "effective_run_capacity"),
        ):
            output(f"{label}: {report.weekly_capacity[key]}")
        if report.weekly_capacity["remaining_weekly_capacity"] == 0:
            output("Weekly article capacity exhausted; collection, classification and enrichment skipped.")
    output("Regional deficits: " + _format_regions(report.initial_deficits))
    output("Due sources: " + (", ".join(report.due_sources) or "none"))
    output("Skipped sources: " + (", ".join(report.skipped_sources) or "none"))
    for attempt in report.attempts:
        detail = f"; error={attempt.error}" if attempt.error else ""
        output(
            f"Source outcome: {attempt.source_name}={attempt.outcome}; "
            f"articles={attempt.article_count}; duration_ms={attempt.duration_ms}{detail}"
        )
    output(f"Number collected from due feeds: {report.collected_count}")
    output(f"Number collected from discovery: {report.discovered_count}")
    if report.google_news_url_resolution_enabled:
        from research_automation.pipeline.candidate_audit import (
            google_news_resolution_metrics,
        )
        resolution = google_news_resolution_metrics(report)
        output("Google News URL resolution: " + "; ".join(
            f"{key}={resolution[key]}" for key in (
                "wrappers_reaching_enrichment", "attempted", "resolved", "failed", "rate_limited",
                "google_429_responses", "request_count", "cache_hits", "median_latency_seconds",
                "skipped_after_resolution_cap", "publisher_access_refusals", "publisher_bodies_recovered",
            )
        ))
        output("Publisher bodies are raw ArticleRetriever extractions; completeness is unverified.")
        output(f"Selected Google-wrapper evidence: {resolution['selected_evidence']}")
    if report.direct_site_discovery:
        from research_automation.pipeline.candidate_audit import acquisition_metrics
        metrics = acquisition_metrics(report)
        output("Direct-site supplementation: enabled (shadow only)")
        for publisher, counts in report.direct_site_discovery["sources"].items():
            direct = metrics["direct_by_publisher"].get(publisher, {})
            output(
                f"Direct-site {publisher}: status={counts['status']}; "
                f"feed={counts['feed_candidates_collected']}; found={counts['direct_candidates_discovered']}; "
                f"recent={counts['recent_direct_candidates_accepted']}; "
                f"matches={counts['direct_feed_headline_matches']}; "
                f"wrappers_replaced={counts['wrappers_replaced_by_direct_urls']}; "
                f"direct_only={counts['direct_only_candidates']}; duplicates_removed={counts['duplicates_removed']}; "
                f"Luna={direct.get('luna_attempted', 0)}; enrichment={direct.get('enrichment_attempted', 0)}"
            )
        for method, counts in metrics["by_method"].items():
            output(f"Acquisition {method}: {counts}")
    if report.audit_path:
        output(f"Local candidate audit: {report.audit_path}")
    for reason, count in sorted(report.evaluation.rejection_counts.items()):
        label = "Strict qualification rejected" if report.selection_mode == "luna" and reason.startswith("relevance below") else "Rejected"
        output(f"{label} [{reason}]: {count}")
    for reason, count in sorted(report.selection.rejected_by_constraint.items()):
        output(f"Constraint rejected [{reason}]: {count}")
    output(
        "Number shortlisted: "
        + _format_regions(report.evaluation.shortlisted_counts)
    )
    output("Number enriched: " + _format_regions(report.evaluation.enriched_counts))
    prefix = "Would create" if report.dry_run else "Created/winner"
    for rank, winner in enumerate(report.selection.winners, start=1):
        enriched = winner.enrichment
        output(
            f"{prefix} #{rank}: region={winner.target_region}; publisher={winner.article.source_name}; "
            f"relevance={enriched.relevance_score if enriched else 'n/a'}; "
            f"significance={getattr(enriched, 'editorial_significance', 'n/a') if enriched else 'n/a'}; "
            f"source_rating={winner.source_quality if winner.source_quality is not None else 'unscored'}; "
            f"queue_score={winner.queue_score:.2f}; selection_tier={winner.selection_tier}; "
            f"overflow={winner.regional_overflow}; title={winner.article.title}"
        )
        if winner.fallback_reason:
            output(f"  Fallback reason: {winner.fallback_reason}")
    output(
        "Publisher counts: "
        + ", ".join(
            f"{key}={count}"
            for key, count in sorted(report.selection.final_state.publisher_counts.items())
        )
        or "Publisher counts: none"
    )
    output("Remaining regional shortages: " + _format_regions(report.selection.shortages))
    output(f"Strict selections: {report.selection.tier_counts['strict']}")
    output(f"Fallback selections: {report.selection.tier_counts['fallback']}")
    output(f"Total selections: {len(report.selection.winners)}")
    output(
        "Provider request counts: "
        + ", ".join(
            f"{name}={count}" for name, count in report.provider_requests.items()
        )
    )
    if report.dry_run:
        output("Notion writes: 0 (dry-run)")
    else:
        output(f"Article Queue pages created: {report.pages_created}")
    for error in report.page_errors:
        output(f"Page creation error: {error}")


def _enrichment_callable(settings, options, llm_client):
    if options.no_enrich:
        return None
    client = llm_client or LlmClient(
        provider=settings.llm_provider,
        model=settings.llm_model,
        api_key=settings.openai_api_key,
        prompt_directory=settings.prompt_directory,
        company_topics=settings.discovery_topics,
    )
    if not settings.external_research_enabled:
        return client.enrich_article
    from research_automation.pipeline.external_research import ExternalResearchService

    research = ExternalResearchService(settings, client.verify_external_source)

    def enrich_with_research(article):
        research.research(article)
        return client.enrich_article(article)

    return enrich_with_research


def _evaluate_luna_ingestion(
    settings, options, *, articles, sources, classifier, enrich, retrieve, now,
    excluded_urls, store, weekly_state, deficits, run_limit, discovery_factory,
):
    """Classify RSS completely, assess a bounded pool, then backfill if needed."""

    enabled = run_limit > 0 and not options.no_enrich and any(deficits.values())
    classifier = (classifier or ArticleClassifier(settings)) if enabled else None
    evaluation = classify_luna_candidates(
        articles, settings=settings, classifier=classifier, now=now,
        excluded_urls=excluded_urls, seen_url_hashes=store.records,
    )
    discovery = discovery_factory(settings, sources)
    discovered = []
    attempted_urls: set[str] = set()
    initial_budget = settings.enrichment_initial_budget
    maximum_budget = settings.article_enrichment_max_budget
    used = 0

    def select():
        return select_final_candidates(
            [result for result in evaluation.results if result.eligible],
            weekly_state=weekly_state, targets=settings.weekly_region_targets,
            run_limit=run_limit, publisher_cap=settings.max_articles_per_publisher_per_week,
            allow_regional_overflow=True,
        )

    def assess(budget, remaining_deficits, *, positive_only=False, quality_backfill=False):
        return enrich_luna_candidates(
            evaluation, settings=settings, deficits=remaining_deficits, budget=budget,
            enrich=enrich, retrieve=retrieve, excluded_urls=excluded_urls,
            attempted_urls=attempted_urls, weekly_state=weekly_state,
            enough_candidates=lambda: len(select().winners) >= run_limit,
            positive_only=positive_only,
            quality_backfill=quality_backfill,
        )

    if enabled:
        # Preserve the RSS/discovery allocation inside the initial budget.
        used = assess((3 * initial_budget + 3) // 4, deficits)
    selection = select()
    if enabled and used < initial_budget and len(selection.winners) < run_limit:
        if any(selection.shortages.values()):
            known_hashes = set(store.records)
            known_hashes.update(result.candidate_id for result in evaluation.results)
            known_hashes.update(result.article.url_hash for result in evaluation.results if result.article.url_hash)
            discovered = discovery.discover_articles(
                selection.shortages, max_per_region=settings.article_shortlist_max_per_region,
                excluded_hashes=known_hashes,
            )
            expansion = classify_luna_candidates(
                discovered, settings=settings, classifier=classifier, now=now,
                excluded_urls=excluded_urls, seen_url_hashes=known_hashes, phase="expansion",
            )
            evaluation = _merge_evaluations(evaluation, expansion)
        # Merge every discovery batch with all deferred RSS candidates before
        # allocating the remaining initial budget. No repeated classification.
        used += assess(initial_budget - used, selection.shortages)
        selection = select()

    while enabled and used < maximum_budget and len(selection.winners) < run_limit:
        if not any(
            not result.rejection_reason and not result.enrichment_attempted
            and result.classification is not None
            and result.classification.decision in {"Relevant", "Borderline"}
            for result in evaluation.results
        ):
            break
        extra = assess(
            min(settings.article_enrichment_backfill_batch, maximum_budget - used),
            selection.shortages, positive_only=True, quality_backfill=True,
        )
        used += extra
        selection = select()
        if extra == 0:
            break
    finish_luna_evaluation(
        evaluation, budget_exhausted=used >= maximum_budget,
        coverage_filled=len(selection.winners) >= run_limit,
    )
    # Fallback is a final-selection step only. All assessment stop conditions,
    # discovery decisions and budgets above continue to use strict qualification.
    selection = select_final_candidates(
        evaluation.results, weekly_state=weekly_state,
        targets=settings.weekly_region_targets, run_limit=run_limit,
        publisher_cap=settings.max_articles_per_publisher_per_week,
        allow_regional_overflow=True, allow_fallback=True,
    )
    for winner in selection.winners:
        winner.selection_reason += f"; selection tier {winner.selection_tier}"
        if winner.fallback_reason:
            winner.selection_reason += "; " + winner.fallback_reason
        if winner.regional_overflow:
            winner.selection_reason += "; regional overflow after coverage allocation"
    return evaluation, selection, discovered, discovery


def _merge_evaluations(*evaluations: CandidateEvaluation) -> CandidateEvaluation:
    merged = CandidateEvaluation()
    for evaluation in evaluations:
        merged.results.extend(evaluation.results)
        merged.classification_reports.extend(evaluation.classification_reports)
        for target, source in (
            (merged.rejection_counts, evaluation.rejection_counts),
            (merged.shortlisted_counts, evaluation.shortlisted_counts),
            (merged.enriched_counts, evaluation.enriched_counts),
        ):
            for key, value in source.items():
                target[key] = target.get(key, 0) + value
    return merged


def _copy_weekly_state(state: WeeklyQueueState) -> WeeklyQueueState:
    return WeeklyQueueState(
        region_counts=dict(state.region_counts),
        publisher_counts=dict(state.publisher_counts),
        existing_urls=set(state.existing_urls),
        existing_titles=list(state.existing_titles),
    )


def _add_winner_to_state(state: WeeklyQueueState, winner: CandidateResult) -> None:
    region = winner.target_region
    if region:
        state.region_counts[region] = state.region_counts.get(region, 0) + 1
    key = winner.article.publisher_key
    state.publisher_counts[key] = state.publisher_counts.get(key, 0) + 1
    state.existing_urls.add(winner.article.canonical_url)
    state.existing_titles.append(winner.article.title)


def _format_regions(values: dict[str, int]) -> str:
    return ", ".join(f"{region}={values.get(region, 0)}" for region in TARGET_REGION_ORDER)
