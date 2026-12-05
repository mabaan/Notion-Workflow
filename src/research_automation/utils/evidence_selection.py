"""Small, bounded evidence selection; these heuristics do not verify claims."""

from __future__ import annotations

import re
from collections.abc import Iterable

MAX_FACTUAL_POINTS = 12
MAX_EVIDENCE_WORDS = 360
MAX_CANDIDATE_POINTS = 24

# Reserve room for different reporting purposes before filling in source order.
# Categories only choose among already eligible evidence; they confer no credibility.
_PURPOSES = (
    r"\b(?:unknown|unclear|uncertain|not specified|do not expect|although|however|subject to)\b",
    r"\b(?:began|since|previously|historical|co-financed|partnership.*\d{4})\b",
    r"\b(?:planned|scheduled|begin|testing|trials|developing|subject to|before entering)\b",
    r"\b(?:common member countries|allocated|allocation|geographic|lines|eligibility)\b",
    r"\b(?:survey|ridership|carried|recorded|measured|occupancy|study found)\b",
    r"\b(?:contracts?|manufactur\w*|market access|rural finance|affiliates|policy|regulat\w*)\b",
    r"\b(?:depend in part|approximately|up to)\b",
    r"(?:\d|\$|\b(?:million|billion|capacity|percent)\b)",
)


def select_factual_points(points: Iterable[str]) -> list[str]:
    """Keep a central point plus diverse details, without adding or shortening facts.

    Exact duplicates (case/whitespace differences included) are removed. Semantic
    paraphrase detection remains the existing model's task, not a new verifier.
    """

    candidates = []
    seen = set()
    for index, point in enumerate(points):
        if index >= MAX_CANDIDATE_POINTS:
            break
        if not isinstance(point, str):
            continue
        point = " ".join(point.split())
        key = point.casefold()
        if point and key not in seen:
            seen.add(key)
            candidates.append(point)
    chosen: set[int] = set()
    words = 0

    def take(index):
        nonlocal words
        size = len(candidates[index].split())
        if len(chosen) >= MAX_FACTUAL_POINTS or words + size > MAX_EVIDENCE_WORDS:
            return False
        chosen.add(index)
        words += size
        return True

    if candidates:
        take(0)
    for purpose in _PURPOSES:
        if any(re.search(purpose, candidates[index], re.I) for index in chosen):
            continue
        for index, point in enumerate(candidates):
            if index not in chosen and re.search(purpose, point, re.I) and take(index):
                break
    for index in range(len(candidates)):
        if index not in chosen:
            take(index)
    return [point for index, point in enumerate(candidates) if index in chosen]


def source_review_excerpts(text: str) -> list[str]:
    """Source-sentence review aids, not newly accepted external factual points."""

    # Old captures can retain accessibility markers around embedded newsletter ads.
    # Remove only that marked interstitial from review aids; source text stays intact.
    text = re.sub(
        r"skip past newsletter promotion.*?after newsletter promotion",
        "",
        text[:12000],
        flags=re.I | re.S,
    )
    statements = re.split(r"(?<=[.!?])(?:\s+|(?=[A-Z]))", text)
    groups: list[str] = []
    for statement in statements:
        if groups and re.match(
            r"^(?:Although|However|But|Yet|Though|Nevertheless)\b", statement
        ):
            groups[-1] += " " + statement
        else:
            groups.append(statement)
    return select_factual_points(groups)
