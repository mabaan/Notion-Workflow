"""Keep source facts separate from generated research gaps and implications."""

import re


def split_editorial_points(points):
    facts, limitations, implications = [], [], []
    for point in points:
        if re.search(
            r"^(?:(?:No|Limited) (?:detailed )?(?:information|details|evidence)\b.*\b(?:available|provided|retrieved)|(?:The )?(?:timing|nature|period)\b.*\b(?:unknown|unclear|not specified))",
            point,
            re.I,
        ):
            limitations.append(point)
        elif re.search(
            r"^(?:This|The) (?:development|initiative|research|work) (?:supports?|contributes?|aligns?|underscores?|highlights?|helps?)\b",
            point,
            re.I,
        ):
            implications.append(point)
        else:
            facts.append(point)
    return facts, limitations, implications
