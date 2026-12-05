"""Application configuration loaded from environment variables."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

from research_automation.notion_schema import DATABASE_ID_FIELDS

logger = logging.getLogger(__name__)


def _env_first(*names: str, default: str = "") -> str:
    """Return the first non-empty environment variable value from a list."""

    for name in names:
        value = os.getenv(name, "").strip()
        if value:
            return value
    return default


def _env_csv(name: str, default: str) -> tuple[str, ...]:
    """Read a comma-delimited environment variable into a tuple."""

    raw_value = os.getenv(name, default)
    return tuple(item.strip() for item in raw_value.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    """Runtime settings for local scripts."""

    notion_token: str = ""
    notion_source_registry_database_id: str = ""
    notion_article_queue_database_id: str = ""
    notion_dataset_meetings_database_id: str = ""
    notion_newsletters_database_id: str = ""
    notion_social_media_database_id: str = ""
    llm_provider: str = "openai"
    llm_model: str = "gpt-6-luna"
    article_selection_mode: str = "deterministic"
    direct_site_discovery_enabled: bool = False
    google_news_url_resolution_enabled: bool = False
    article_enrichment_budget: int = 32
    article_enrichment_initial_budget: int | None = None
    article_enrichment_max_budget: int = 48
    article_enrichment_backfill_batch: int = 8
    classification_model: str = "gpt-6-luna"
    classification_batch_size: int = 100
    classification_max_request_bytes: int = 200_000
    classification_max_output_tokens: int = 32_768
    classification_max_attempts: int = 2
    classification_timeout_seconds: int = 120
    openai_api_key: str = ""
    unsplash_access_key: str = ""
    brave_search_api_key: str = ""
    news_api_key: str = ""
    local_state_path: Path = Path(".local_state")
    log_level: str = "INFO"
    max_articles_per_run: int = 12
    minimum_article_relevance_score: int = 4
    max_articles_per_publisher_per_week: int = 2
    article_freshness_days: int = 7
    article_shortlist_initial_per_region: int = 6
    article_shortlist_max_per_region: int = 8
    news_discovery_providers: tuple[str, ...] = ("brave", "newsapi")
    image_discovery_providers: tuple[str, ...] = ("unsplash", "brave")
    article_queue_weekly_target_global: int = 3
    article_queue_weekly_target_uae: int = 4
    article_queue_weekly_target_ksa: int = 3
    article_queue_weekly_target_egypt: int = 2
    discovery_global_countries: tuple[str, ...] = ("ALL",)
    discovery_uae_countries: tuple[str, ...] = ("AE",)
    discovery_ksa_countries: tuple[str, ...] = ("SA",)
    discovery_egypt_countries: tuple[str, ...] = ("EG",)
    discovery_global_languages: tuple[str, ...] = ("en",)
    discovery_uae_languages: tuple[str, ...] = ("en", "ar")
    discovery_ksa_languages: tuple[str, ...] = ("en", "ar")
    discovery_egypt_languages: tuple[str, ...] = ("en", "ar")
    discovery_topics: tuple[str, ...] = (
        "food security",
        "water security",
        "net zero transition",
        "energy transition",
        "trade",
        "resilience",
        "regulation",
        "supply chains",
        "desalination",
        "agri-food",
    )
    brave_max_requests_per_run: int = 20
    external_research_enabled: bool = False
    external_research_search_budget: int = 8
    external_research_queries_per_article: int = 2
    external_research_results_per_query: int = 5
    external_research_sources_per_article: int = 3
    external_research_timeout_seconds: int = 15
    external_research_max_response_bytes: int = 1_000_000
    newsletter_semantic_verification_enabled: bool = False
    newsletter_contact_url: str = ""
    newsletter_auto_correction_enabled: bool = False
    newsletter_review_model: str = ""
    newsletter_review_max_requests: int = 3
    newsletter_review_max_input_bytes: int = 150_000
    newsletter_review_max_output_tokens: int = 8000
    newsletter_review_timeout_seconds: int = 90
    newsletter_review_max_corrections: int = 1
    newsapi_max_requests_per_run: int = 20

    @property
    def enrichment_initial_budget(self) -> int:
        """The new setting takes precedence over the legacy initial-budget alias."""

        return self.article_enrichment_initial_budget if self.article_enrichment_initial_budget is not None else self.article_enrichment_budget

    @property
    def prompt_directory(self) -> Path:
        """Return the package prompt directory."""

        return Path(__file__).resolve().parent / "prompts"

    @property
    def seen_articles_path(self) -> Path:
        """Return the local dedupe store path."""

        return self.local_state_path / "seen_articles.json"

    @property
    def candidate_audit_directory(self) -> Path:
        """Diagnostics are separate from ingestion state, including in dry runs."""

        return self.local_state_path.parent / ".preview" / "ingestion_audits"

    @property
    def article_assets_path(self) -> Path:
        """Return the local image asset cache path."""

        return self.local_state_path / "article_assets.json"

    def database_id(self, alias: str) -> str:
        """Resolve a friendly database alias to its configured ID."""

        attr_name = DATABASE_ID_FIELDS[alias]
        return getattr(self, attr_name)

    @property
    def weekly_region_targets(self) -> dict[str, int]:
        """Return weekly coverage targets (hard ceilings in legacy mode)."""

        return {
            "Global": self.article_queue_weekly_target_global,
            "UAE": self.article_queue_weekly_target_uae,
            "KSA": self.article_queue_weekly_target_ksa,
            "Egypt": self.article_queue_weekly_target_egypt,
        }

    def discovery_countries(self, region: str) -> tuple[str, ...]:
        """Return configured discovery countries for a target region."""

        mapping = {
            "Global": self.discovery_global_countries,
            "UAE": self.discovery_uae_countries,
            "KSA": self.discovery_ksa_countries,
            "Egypt": self.discovery_egypt_countries,
        }
        return mapping.get(region, ("ALL",))

    def discovery_languages(self, region: str) -> tuple[str, ...]:
        """Return configured discovery languages for a target region."""

        mapping = {
            "Global": self.discovery_global_languages,
            "UAE": self.discovery_uae_languages,
            "KSA": self.discovery_ksa_languages,
            "Egypt": self.discovery_egypt_languages,
        }
        return mapping.get(region, ("en",))

    def validate(self) -> None:
        """Reject unsafe or internally inconsistent ingestion settings."""

        errors: list[str] = []
        if self.newsletter_contact_url and (
            not self.newsletter_contact_url.startswith(("https://", "http://"))
            or any(char.isspace() for char in self.newsletter_contact_url)
            or not urlsplit(self.newsletter_contact_url).hostname
        ):
            errors.append('NEWSLETTER_CONTACT_URL must be an HTTP(S) URL without whitespace')
        for name, value, lower, upper in (
            ('MAX_REQUESTS', self.newsletter_review_max_requests, 1, 3),
            ('MAX_INPUT_BYTES', self.newsletter_review_max_input_bytes, 1000, 200_000),
            ('MAX_OUTPUT_TOKENS', self.newsletter_review_max_output_tokens, 500, 16_384),
            ('TIMEOUT_SECONDS', self.newsletter_review_timeout_seconds, 1, 180),
            ('MAX_CORRECTIONS', self.newsletter_review_max_corrections, 0, 1),
        ):
            if not lower <= value <= upper:
                errors.append(f'NEWSLETTER_REVIEW_{name} must be between {lower} and {upper}')
        for name, value, lower, upper in (
            ("SEARCH_BUDGET", self.external_research_search_budget, 0, 100),
            ("QUERIES_PER_ARTICLE", self.external_research_queries_per_article, 1, 2),
            ("RESULTS_PER_QUERY", self.external_research_results_per_query, 1, 10),
            ("SOURCES_PER_ARTICLE", self.external_research_sources_per_article, 1, 3),
            ("TIMEOUT_SECONDS", self.external_research_timeout_seconds, 1, 60),
            ("MAX_RESPONSE_BYTES", self.external_research_max_response_bytes, 1000, 2_000_000),
        ):
            if not lower <= value <= upper:
                errors.append(f"EXTERNAL_RESEARCH_{name} must be between {lower} and {upper}")
        if self.article_selection_mode not in {"deterministic", "luna"}:
            errors.append("ARTICLE_SELECTION_MODE must be deterministic or luna")
        if self.article_enrichment_initial_budget is None and self.article_enrichment_budget <= 0:
            errors.append("ARTICLE_ENRICHMENT_BUDGET must be greater than zero")
        if self.article_selection_mode == "luna":
            if not 1 <= self.enrichment_initial_budget <= self.article_enrichment_max_budget <= 48:
                errors.append("Luna enrichment budgets require 1 <= INITIAL_BUDGET <= MAX_BUDGET <= 48")
            if self.article_enrichment_backfill_batch <= 0:
                errors.append("ARTICLE_ENRICHMENT_BACKFILL_BATCH must be positive")
            if self.classification_model != "gpt-6-luna" or self.llm_model not in {"gpt-6-luna", "gpt-6-sol"}:
                errors.append("Luna selection requires CLASSIFICATION_MODEL=gpt-6-luna and LLM_MODEL=gpt-6-luna or gpt-6-sol")
            if self.minimum_article_relevance_score < 4:
                errors.append("Luna selection requires MIN_ARTICLE_RELEVANCE_SCORE >= 4")
        if self.max_articles_per_run <= 0:
            errors.append("MAX_ARTICLES_PER_RUN must be greater than zero")
        if any(target <= 0 for target in self.weekly_region_targets.values()):
            errors.append("all ARTICLE_QUEUE_WEEKLY_TARGET_* values must be positive")
        if self.max_articles_per_publisher_per_week <= 0:
            errors.append("MAX_ARTICLES_PER_PUBLISHER_PER_WEEK must be greater than zero")
        if self.article_freshness_days <= 0:
            errors.append("ARTICLE_FRESHNESS_DAYS must be greater than zero")
        largest_target = max(self.weekly_region_targets.values())
        if self.article_selection_mode == "deterministic" and self.article_shortlist_initial_per_region < largest_target:
            errors.append(
                "ARTICLE_SHORTLIST_INITIAL_PER_REGION must be at least the largest regional target"
            )
        if (
            self.article_selection_mode == "deterministic" and
            self.article_shortlist_max_per_region
            < self.article_shortlist_initial_per_region
        ):
            errors.append(
                "ARTICLE_SHORTLIST_MAX_PER_REGION must be at least ARTICLE_SHORTLIST_INITIAL_PER_REGION"
            )
        if self.article_selection_mode == "luna" and self.article_shortlist_max_per_region <= 0:
            errors.append("ARTICLE_SHORTLIST_MAX_PER_REGION discovery collection limit must be positive")
        if errors:
            raise ValueError("Invalid configuration:\n- " + "\n- ".join(errors))


def _env_int(name: str, default: int) -> int:
    """Read an integer from the environment with a fallback."""

    raw_value = os.getenv(name, str(default)).strip()
    try:
        return int(raw_value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer; received {raw_value!r}") from exc


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, str(default)).strip().lower()
    if raw in {"true", "1", "yes"}:
        return True
    if raw in {"false", "0", "no", ""}:
        return False
    raise ValueError(f"{name} must be true or false")


def _publisher_cap() -> int:
    current = os.getenv("MAX_ARTICLES_PER_PUBLISHER_PER_WEEK", "").strip()
    if current:
        return _env_int("MAX_ARTICLES_PER_PUBLISHER_PER_WEEK", 2)
    legacy = os.getenv("MAX_ARTICLES_PER_SOURCE_PER_RUN", "").strip()
    if legacy:
        logger.warning(
            "MAX_ARTICLES_PER_SOURCE_PER_RUN is deprecated; use "
            "MAX_ARTICLES_PER_PUBLISHER_PER_WEEK."
        )
        return _env_int("MAX_ARTICLES_PER_SOURCE_PER_RUN", 2)
    return 2


def load_settings() -> Settings:
    """Load settings from .env and process environment."""

    load_dotenv()

    settings = Settings(
        notion_token=os.getenv("NOTION_TOKEN", ""),
        notion_source_registry_database_id=os.getenv(
            "NOTION_SOURCE_REGISTRY_DATABASE_ID", ""
        ),
        notion_article_queue_database_id=os.getenv(
            "NOTION_ARTICLE_QUEUE_DATABASE_ID", ""
        ),
        notion_dataset_meetings_database_id=os.getenv(
            "NOTION_DATASET_MEETINGS_DATABASE_ID", ""
        ),
        notion_newsletters_database_id=os.getenv(
            "NOTION_NEWSLETTERS_DATABASE_ID", ""
        ),
        notion_social_media_database_id=os.getenv(
            "NOTION_SOCIAL_MEDIA_DATABASE_ID", ""
        ),
        llm_provider=os.getenv("LLM_PROVIDER", "openai"),
        llm_model=os.getenv("LLM_MODEL", "gpt-6-luna"),
        article_selection_mode=os.getenv("ARTICLE_SELECTION_MODE", "deterministic").strip().lower(),
        direct_site_discovery_enabled=_env_bool("DIRECT_SITE_DISCOVERY_ENABLED"),
        google_news_url_resolution_enabled=_env_bool("GOOGLE_NEWS_URL_RESOLUTION_ENABLED"),
        article_enrichment_budget=_env_int("ARTICLE_ENRICHMENT_BUDGET", 32),
        article_enrichment_initial_budget=(
            _env_int("ARTICLE_ENRICHMENT_INITIAL_BUDGET", 32)
            if os.getenv("ARTICLE_ENRICHMENT_INITIAL_BUDGET", "").strip() else None
        ),
        article_enrichment_max_budget=_env_int("ARTICLE_ENRICHMENT_MAX_BUDGET", 48),
        article_enrichment_backfill_batch=_env_int("ARTICLE_ENRICHMENT_BACKFILL_BATCH", 8),
        classification_model=os.getenv("CLASSIFICATION_MODEL", "gpt-6-luna"),
        classification_batch_size=_env_int("CLASSIFICATION_BATCH_SIZE", 100),
        classification_max_request_bytes=_env_int("CLASSIFICATION_MAX_REQUEST_BYTES", 200_000),
        classification_max_output_tokens=_env_int("CLASSIFICATION_MAX_OUTPUT_TOKENS", 32_768),
        classification_max_attempts=_env_int("CLASSIFICATION_MAX_ATTEMPTS", 2),
        classification_timeout_seconds=_env_int("CLASSIFICATION_TIMEOUT_SECONDS", 120),
        openai_api_key=os.getenv("OPENAI_API_KEY", ""),
        unsplash_access_key=_env_first(
            "UNSPLASH_ACCESS_KEY",
            "Unsplash_Access_Key",
        ),
        brave_search_api_key=os.getenv("BRAVE_SEARCH_API_KEY", ""),
        external_research_enabled=_env_bool("EXTERNAL_RESEARCH_ENABLED"),
        external_research_search_budget=_env_int("EXTERNAL_RESEARCH_SEARCH_BUDGET", 8),
        external_research_queries_per_article=_env_int("EXTERNAL_RESEARCH_QUERIES_PER_ARTICLE", 2),
        external_research_results_per_query=_env_int("EXTERNAL_RESEARCH_RESULTS_PER_QUERY", 5),
        external_research_sources_per_article=_env_int("EXTERNAL_RESEARCH_SOURCES_PER_ARTICLE", 3),
        external_research_timeout_seconds=_env_int("EXTERNAL_RESEARCH_TIMEOUT_SECONDS", 15),
        external_research_max_response_bytes=_env_int("EXTERNAL_RESEARCH_MAX_RESPONSE_BYTES", 1_000_000),
        newsletter_semantic_verification_enabled=_env_bool('NEWSLETTER_SEMANTIC_VERIFICATION_ENABLED'),
        newsletter_contact_url=os.getenv('NEWSLETTER_CONTACT_URL', '').strip(),
        newsletter_auto_correction_enabled=_env_bool('NEWSLETTER_AUTO_CORRECTION_ENABLED'),
        newsletter_review_model=os.getenv('NEWSLETTER_REVIEW_MODEL', '').strip(),
        newsletter_review_max_requests=_env_int('NEWSLETTER_REVIEW_MAX_REQUESTS', 3),
        newsletter_review_max_input_bytes=_env_int('NEWSLETTER_REVIEW_MAX_INPUT_BYTES', 150_000),
        newsletter_review_max_output_tokens=_env_int('NEWSLETTER_REVIEW_MAX_OUTPUT_TOKENS', 8000),
        newsletter_review_timeout_seconds=_env_int('NEWSLETTER_REVIEW_TIMEOUT_SECONDS', 90),
        newsletter_review_max_corrections=_env_int('NEWSLETTER_REVIEW_MAX_CORRECTIONS', 1),
        news_api_key=os.getenv("NEWS_API_KEY", ""),
        local_state_path=Path(os.getenv("LOCAL_STATE_PATH", ".local_state")),
        log_level=os.getenv("LOG_LEVEL", "INFO"),
        max_articles_per_run=_env_int("MAX_ARTICLES_PER_RUN", 12),
        minimum_article_relevance_score=_env_int(
            "MIN_ARTICLE_RELEVANCE_SCORE",
            4,
        ),
        max_articles_per_publisher_per_week=_publisher_cap(),
        article_freshness_days=_env_int("ARTICLE_FRESHNESS_DAYS", 7),
        article_shortlist_initial_per_region=_env_int(
            "ARTICLE_SHORTLIST_INITIAL_PER_REGION", 6
        ),
        article_shortlist_max_per_region=_env_int(
            "ARTICLE_SHORTLIST_MAX_PER_REGION", 8
        ),
        news_discovery_providers=_env_csv(
            "NEWS_DISCOVERY_PROVIDERS",
            "brave,newsapi",
        ),
        image_discovery_providers=_env_csv(
            "IMAGE_DISCOVERY_PROVIDERS",
            "unsplash,brave",
        ),
        article_queue_weekly_target_global=_env_int(
            "ARTICLE_QUEUE_WEEKLY_TARGET_GLOBAL",
            3,
        ),
        article_queue_weekly_target_uae=_env_int(
            "ARTICLE_QUEUE_WEEKLY_TARGET_UAE",
            4,
        ),
        article_queue_weekly_target_ksa=_env_int(
            "ARTICLE_QUEUE_WEEKLY_TARGET_KSA",
            3,
        ),
        article_queue_weekly_target_egypt=_env_int(
            "ARTICLE_QUEUE_WEEKLY_TARGET_EGYPT",
            2,
        ),
        discovery_global_countries=_env_csv(
            "DISCOVERY_GLOBAL_COUNTRIES",
            "ALL",
        ),
        discovery_uae_countries=_env_csv(
            "DISCOVERY_UAE_COUNTRIES",
            "AE",
        ),
        discovery_ksa_countries=_env_csv(
            "DISCOVERY_KSA_COUNTRIES",
            "SA",
        ),
        discovery_egypt_countries=_env_csv(
            "DISCOVERY_EGYPT_COUNTRIES",
            "EG",
        ),
        discovery_global_languages=_env_csv(
            "DISCOVERY_GLOBAL_LANGUAGES",
            "en",
        ),
        discovery_uae_languages=_env_csv(
            "DISCOVERY_UAE_LANGUAGES",
            "en,ar",
        ),
        discovery_ksa_languages=_env_csv(
            "DISCOVERY_KSA_LANGUAGES",
            "en,ar",
        ),
        discovery_egypt_languages=_env_csv(
            "DISCOVERY_EGYPT_LANGUAGES",
            "en,ar",
        ),
        discovery_topics=_env_csv(
            "DISCOVERY_TOPICS",
            (
                "food security,water security,net zero transition,energy transition,"
                "trade,resilience,regulation,supply chains,desalination,agri-food"
            ),
        ),
        brave_max_requests_per_run=_env_int("BRAVE_MAX_REQUESTS_PER_RUN", 20),
        newsapi_max_requests_per_run=_env_int("NEWSAPI_MAX_REQUESTS_PER_RUN", 20),
    )
    settings.validate()
    return settings
