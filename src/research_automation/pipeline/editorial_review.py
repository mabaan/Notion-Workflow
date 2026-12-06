"""Batched semantic review and one evidence-constrained newsletter correction."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

from openai import OpenAIError

from research_automation.config import Settings
from research_automation.models.draft import DraftArticle
from research_automation.pipeline.draft_validation import (
    _SOURCES_LABEL_RE,
    _URL_RE,
    _funding_qualification_warnings,
    _source_warnings,
    _story_sections,
    newsletter_paragraph_counts,
    signature_date_warnings,
    validate_newsletter_draft,
)
from research_automation.utils.evidence import (
    authoritative_publisher_text,
    evidence_basis,
    has_article_evidence,
    is_abstract_content,
    supporting_urls,
)

VERDICTS = {
    "supported_fact",
    "supported_paraphrase",
    "grounded_analysis",
    "unsupported",
    "misqualified",
    "contradiction",
    "needs_review",
    "no_material_claim",
}
MATERIAL_ISSUES = {"unsupported", "misqualified", "contradiction", "needs_review"}
PROTECTED_SECTIONS = {"sources", "image", "tags", "perspective_label"}


@dataclass(frozen=True)
class DraftBlock:
    id: str
    story_id: str
    section: str
    text: str
    start: int
    end: int


@dataclass
class EditorialReviewResult:
    original: str
    content: str
    status: str = "disabled"
    reviews: list[dict] = field(default_factory=list)
    corrections: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    usage: list[dict] = field(default_factory=list)
    requests: int = 0

    @property
    def may_replace_saved_draft(self) -> bool:
        return self.status in {"disabled", "verified"}

    def to_dict(self) -> dict:
        return asdict(self)


def newsletter_blocks(content: str) -> list[DraftBlock]:
    """Retain exact spans so corrections cannot rewrite unaffected paragraphs."""

    blocks = []
    story = 0
    section = "front_matter"
    for match in re.finditer(r"[^\n]+(?:\n(?![ \t]*\n)[^\n]+)*", content):
        text = match.group().strip()
        label = text.replace("**", "").replace("’", "'").replace("ʼ", "'")
        first = label.splitlines()[0].strip()
        if re.match(r"^##\s+", first) and not re.match(
            r"^##\s+(?:SOMA's Perspective|Sources?)", first, re.I
        ):
            story += 1
            section = "headline"
        elif _SOURCES_LABEL_RE.match(first):
            section = "sources"
        elif re.match(r"^(?:#{1,6}\s+)?SOMA's Perspective\s*:", first, re.I):
            section = (
                "perspective"
                if len(label.splitlines()) > 1 or first.partition(":")[2].strip()
                else "perspective_label"
            )
        elif first.startswith("!["):
            section = "image"
        elif first.startswith("#") and not re.match(r"^#{1,6}\s", first):
            section = "tags"
        elif section == "sources":
            if not all(_URL_RE.search(line) for line in text.splitlines()):
                section = "closing"
        elif section == "closing":
            pass
        elif story:
            section = (
                "perspective"
                if section in {"perspective", "perspective_label"}
                else "body"
            )
        story_id = f"story_{story}" if story and section != "closing" else "newsletter"
        blocks.append(
            DraftBlock(
                f"b{len(blocks) + 1}",
                story_id,
                section,
                match.group(),
                match.start(),
                match.end(),
            )
        )
    return blocks


def authoritative_evidence(articles: list[DraftArticle]) -> list[dict]:
    """Keep source facts and their limitations separate from generated framing."""

    records = []
    for index, article in enumerate(articles, 1):
        story_id = f"story_{index}"
        research = article.external_research
        external = bool(research and research.verified)
        publisher_text = authoritative_publisher_text(article)
        facts = (
            [fact.text for fact in research.facts]
            if external
            else ([] if publisher_text or not has_article_evidence(article.evidence_retrieval_status, research)
                  else article.factual_points)
        )
        record = {
            "story_id": story_id,
            "original_title": article.title,
            "publisher_retrieval_status": article.evidence_retrieval_status,
            "evidence_basis": evidence_basis(article),
            "publisher_publication_date": article.published_date.isoformat()
            if article.published_date
            else "",
            "facts": [
                {
                    "id": f"{story_id}_f{n}",
                    "text": fact,
                    "source_urls": research.facts[n - 1].source_urls
                    if external
                    else supporting_urls(article),
                }
                for n, fact in enumerate(facts, 1)
            ],
            "source_urls": supporting_urls(article),
            'publication_kind': article.publication_kind,
            'abstract_only': is_abstract_content(article.evidence_retrieval_status),
            "publisher_text": publisher_text,
        }
        if not has_article_evidence(article.evidence_retrieval_status, research):
            record["metadata_only"] = True
        elif not external and not publisher_text:
            record["derived_notes_only"] = True
        records.append(record)
    return records


def _protected_prose_warnings(blocks: list[DraftBlock]) -> list[str]:
    """Do not hide prose inside blocks excluded as formatting or attribution."""

    for block in blocks:
        if block.section not in {"sources", "tags", "image"}:
            continue
        for line in block.text.splitlines():
            line = line.strip()
            if not line:
                continue
            if block.section == "sources":
                label = _SOURCES_LABEL_RE.match(line)
                if label:
                    line = (label.group("value") or "").strip()
                valid = not line or _URL_RE.fullmatch(line)
            elif block.section == "tags":
                valid = re.fullmatch(r"#[^\s#]+(?:\s+#[^\s#]+)*", line)
            else:
                valid = re.fullmatch(r"!\[[^\]]*\]\(https?://[^\s)]+\)", line)
            if not valid:
                return [
                    f"Block {block.id} mixes prose with protected formatting; separate it before semantic review."
                ]
    return []


def _parse_review(payload, blocks, evidence):
    reviewable = {
        block.id: block for block in blocks if block.section not in PROTECTED_SECTIONS
    }
    if set(payload.get("covered_blocks", [])) != set(reviewable):
        raise ValueError(
            "Semantic review did not cover every material newsletter block"
        )
    claims = payload.get("claims")
    if not isinstance(claims, list) or len(claims) > 120:
        raise ValueError("Invalid semantic claim assessments")
    known_evidence = {
        fact["id"]: record["story_id"]
        for record in evidence
        for fact in record["facts"]
    }
    known_stories = {record["story_id"] for record in evidence}
    assessed = set()
    for claim in claims:
        block = reviewable.get(claim.get("block_id"))
        if not block or claim.get("verdict") not in VERDICTS:
            raise ValueError("Semantic claim references an invalid block or verdict")
        quote = claim.get("quote")
        if not isinstance(quote, str) or not quote.strip() or quote not in block.text:
            raise ValueError("Semantic claim quote does not match the draft")
        if not isinstance(claim.get("reason"), str) or not claim["reason"].strip():
            raise ValueError("Semantic claim lacks an explanation")
        ids = claim.get("evidence_ids")
        if not isinstance(ids, list) or any(
            item not in known_evidence and item not in known_stories for item in ids
        ):
            raise ValueError("Semantic claim references unknown evidence")
        owners = {known_evidence.get(item, item) for item in ids}
        if block.story_id != "newsletter" and owners - {block.story_id}:
            raise ValueError("Semantic claim uses evidence from a different story")
        if (
            claim["verdict"]
            in {"supported_fact", "supported_paraphrase", "grounded_analysis"}
            and not ids
        ):
            raise ValueError("Supported claim has no factual premises")
        assessed.add(block.id)
    if assessed != set(reviewable):
        raise ValueError("Semantic review omitted block assessments")
    return payload


def _apply_corrections(content, blocks, payload, findings, articles):
    allowed = {
        claim["block_id"] for claim in findings if claim["verdict"] in MATERIAL_ISSUES
    }
    patches = payload.get("patches")
    if not isinstance(patches, list) or not patches:
        raise ValueError("Correction returned no targeted changes")
    indexed = {block.id: block for block in blocks}
    seen = set()
    changes = []
    for patch in patches:
        key = patch.get("block_id")
        if (
            key not in allowed
            or key in seen
            or indexed[key].section in PROTECTED_SECTIONS
        ):
            raise ValueError(
                "Correction attempted to change an unaffected or protected block"
            )
        replacement = patch.get("replacement")
        if not isinstance(replacement, str) or not replacement.strip():
            raise ValueError("Correction returned empty text")
        seen.add(key)
        changes.append((indexed[key], replacement))
    candidate = content
    for block, replacement in sorted(
        changes, key=lambda item: item[0].start, reverse=True
    ):
        candidate = candidate[: block.start] + replacement + candidate[block.end :]
    if _URL_RE.findall(candidate) != _URL_RE.findall(content):
        raise ValueError("Correction changed source or image URLs")

    def tags(text):
        return re.findall(r"^#[^#\s].*$", text, re.MULTILINE)

    if tags(candidate) != tags(content):
        raise ValueError("Correction changed story tags")
    sections = _story_sections(candidate, "newsletter")
    if len(sections) != len(articles):
        raise ValueError("Correction changed the number of stories")
    for section in sections:
        counts = newsletter_paragraph_counts(section)
        if (
            len(counts.body_words) != 3
            or len(counts.perspective_words) != 1
            or counts.tag_lines != 1
        ):
            raise ValueError("Correction changed newsletter structure")
    return candidate


def _blocking_warnings(warnings):
    markers = (
        "numerical claim",
        "qualification is missing",
        "missing sources section",
        "missing source url",
        "missing or altered",
        "supplied publisher url is missing",
        "missing story section",
        "story section is empty",
        "story section(s)",
        "body paragraphs; expected 3",
        "expected one soma's perspective",
        "hashtag lines; expected 1",
    )
    return [
        warning
        for warning in warnings
        if any(marker in warning.casefold() for marker in markers)
    ]


def _model_validation_warnings(content, articles):
    # Keep commentary in the human audit, not the review/correction evidence.
    return [warning for warning in validate_newsletter_draft(content, articles)
            if ': external research review — ' not in warning]


def review_newsletter(
    content: str, articles: list[DraftArticle], settings: Settings, llm
) -> EditorialReviewResult:
    """Review once, optionally patch once, then require a successful recheck."""

    result = EditorialReviewResult(content, content)
    if not settings.newsletter_semantic_verification_enabled:
        return result
    result.status = "requires_human_review"
    formatting_warnings = _protected_prose_warnings(newsletter_blocks(content))
    if formatting_warnings:
        result.warnings = formatting_warnings
        return result
    if len(_story_sections(content, "newsletter")) != len(articles):
        result.warnings = validate_newsletter_draft(content, articles)
        result.warnings.append(
            "Newsletter story structure requires human review before semantic verification."
        )
        return result
    provenance_warnings = [
        warning
        for index, (section, article) in enumerate(
            zip(_story_sections(content, "newsletter"), articles), 1
        )
        for warning in _source_warnings(f"Newsletter story {index}", section, article)
    ]
    if provenance_warnings:
        result.warnings = provenance_warnings
        result.warnings.append(
            "Resolve story attribution and source formatting before semantic verification."
        )
        return result
    evidence = authoritative_evidence(articles)

    def request(operation, data):
        encoded = json.dumps(data, ensure_ascii=False).encode("utf-8")
        if len(encoded) > settings.newsletter_review_max_input_bytes:
            raise ValueError("Editorial input exceeds the configured byte limit")
        if result.requests >= settings.newsletter_review_max_requests:
            raise ValueError("Editorial request budget exhausted")
        result.requests += 1
        method = (
            llm.review_newsletter_editorial
            if operation == "verify"
            else llm.correct_newsletter_editorial
        )
        try:
            return method(
                data,
                max_tokens=settings.newsletter_review_max_output_tokens,
                timeout=settings.newsletter_review_timeout_seconds,
                model=settings.newsletter_review_model or getattr(llm, "model", ""),
            )
        finally:
            usage = dict(getattr(llm, "last_usage", {}))
            cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0)
            cost = None
            model = settings.newsletter_review_model or getattr(llm, "model", "")
            prices = {"gpt-4.1-mini": (0.4, 0.1, 1.6), "gpt-4.1": (2.0, 0.5, 8.0)}
            if model in prices and usage:
                input_price, cached_price, output_price = prices[model]
                cost = (
                    (usage.get("prompt_tokens", 0) - cached) * input_price
                    + cached * cached_price
                    + usage.get("completion_tokens", 0) * output_price
                ) / 1e6
            result.usage.append(
                {
                    "operation": operation,
                    "model": model,
                    "tokens": usage,
                    "estimated_usd": cost,
                }
            )

    def verify(text):
        blocks = newsletter_blocks(text)
        protected_prose = _protected_prose_warnings(blocks)
        if protected_prose:
            raise ValueError(protected_prose[0])
        data = {
            "required_block_ids": [
                block.id for block in blocks if block.section not in PROTECTED_SECTIONS
            ],
            "evidence": evidence,
            "blocks": [asdict(block) for block in blocks],
            "deterministic_warnings": _model_validation_warnings(text, articles),
        }
        payload = _parse_review(request("verify", data), blocks, evidence)
        for block in blocks:
            if block.section in PROTECTED_SECTIONS:
                continue
            scoped = (
                enumerate(articles, 1)
                if block.story_id == "newsletter"
                else [
                    (
                        int(block.story_id.split("_")[1]),
                        articles[int(block.story_id.split("_")[1]) - 1],
                    )
                ]
            )
            for number, article in scoped:
                findings = _funding_qualification_warnings(
                    block.id, block.text, article
                )
                if block.story_id != "newsletter":
                    findings.extend(signature_date_warnings(block.text, article))
                if findings:
                    payload["claims"].append(
                        {
                            "block_id": block.id,
                            "quote": block.text,
                            "verdict": "misqualified",
                            "reason": findings[0],
                            "evidence_ids": [f"story_{number}"],
                        }
                    )
        result.reviews.append(payload)
        return blocks, [
            claim for claim in payload["claims"] if claim["verdict"] in MATERIAL_ISSUES
        ]

    try:
        blocks, issues = verify(content)
        if (
            issues
            and settings.newsletter_auto_correction_enabled
            and settings.newsletter_review_max_corrections
        ):
            if result.requests + 2 > settings.newsletter_review_max_requests:
                raise ValueError(
                    "Editorial request budget cannot support correction and recheck"
                )
            data = {
                "evidence": evidence,
                "blocks": [asdict(block) for block in blocks],
                "findings": [{key: claim[key] for key in ('block_id', 'quote', 'verdict', 'evidence_ids')}
                             for claim in issues],
                "deterministic_warnings": _model_validation_warnings(content, articles),
            }
            patches = request("correct", data)
            candidate = _apply_corrections(content, blocks, patches, issues, articles)
            result.corrections = patches["patches"]
            result.content = candidate
            _, issues = verify(candidate)
        result.warnings = validate_newsletter_draft(result.content, articles)
        result.warnings.extend(
            f"Semantic {claim['verdict']} in {claim['block_id']}: {claim['reason']}"
            for claim in issues
        )
        limited = any(record.get("metadata_only") for record in evidence)
        abstract_only = any(record.get('abstract_only') for record in evidence)
        if abstract_only:
            result.warnings.append('At least one source is an abstract only; full-source human review is required.')
        if limited:
            result.warnings.append(
                "Evidence remains limited to metadata for at least one story; human source review is required."
            )
        derived_only = any(record.get("derived_notes_only") for record in evidence)
        if derived_only:
            result.warnings.append(
                "At least one story has only derived Research Notes, without source text or verified external facts; human source review is required."
            )
        if (
            not issues
            and not limited
            and not abstract_only
            and not derived_only
            and not _blocking_warnings(result.warnings)
        ):
            result.status = "verified"
    except (
        OpenAIError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RuntimeError,
        OSError,
    ) as exc:
        result.warnings.append(
            f"Editorial review requires human attention ({type(exc).__name__}): {str(exc)[:250]}"
        )
    return result
