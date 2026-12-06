"""Collapsed automation metadata; readers remain compatible with top-level code."""

import json

TECHNICAL_TITLE = "Technical metadata (automation only)"
REFRESH_MARKER = "AUTOMATION:external_research"


def block_text(block):
    return "".join(
        item.get("plain_text") or item.get("text", {}).get("content", "")
        for item in block.get(block.get("type", ""), {}).get("rich_text", [])
    ).strip()


def metadata_toggle(research, *, refresh=False):
    text = json.dumps({"external_research": research.to_dict()}, ensure_ascii=False)
    code = {
        "language": "json",
        "rich_text": [
            {"type": "text", "text": {"content": text[start : start + 1800]}}
            for start in range(0, len(text), 1800)
        ],
    }
    if refresh:
        code["caption"] = [{"type": "text", "text": {"content": REFRESH_MARKER}}]
    return {
        "object": "block",
        "type": "toggle",
        "toggle": {
            "rich_text": [{"type": "text", "text": {"content": TECHNICAL_TITLE}}],
            "children": [{"object": "block", "type": "code", "code": code}],
        },
    }


def technical_children(block, notion):
    """Descend only into the named technical container, not arbitrary human blocks."""
    if block.get("type") != "toggle" or block_text(block) != TECHNICAL_TITLE:
        return []
    inline = block.get("toggle", {}).get("children")
    if inline is not None:
        return inline
    if block.get("has_children") and block.get("id"):
        return notion.list_block_children(block["id"])
    return []


def metadata_blocks(blocks, notion):
    for block in blocks:
        if block.get("type") == "code":
            yield block, block
        for child in technical_children(block, notion):
            if child.get("type") == "code":
                yield child, block
