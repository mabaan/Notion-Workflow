"""Normalize only to existing Notion topic options; never create new variations."""

import re

_ALIASES = (
    ("investment financing", "investment and financing", "investment", "investments"),
    ("net zero", "net zero transition", "netzero transition"),
    ("fertilizer", "fertilizers", "fertiliser", "fertilisers"),
    ("trade", "international trade"),
)


def _key(value):
    key = " ".join(re.findall(r"[a-z0-9]+", value.casefold()))
    return key.replace(" and ", " ")


def normalize_topics(values, approved):
    approved = list(approved)
    by_key = {}
    for option in approved:
        by_key.setdefault(_key(option), option)
    for aliases in _ALIASES:
        keys = {_key(alias) for alias in aliases}
        preferred = next((option for option in approved if _key(option) in keys), None)
        if preferred:
            for key in keys:
                by_key[key] = preferred
    normalized = []
    for value in values:
        option = by_key.get(_key(value))
        if option and option not in normalized:
            normalized.append(option)
    return normalized
