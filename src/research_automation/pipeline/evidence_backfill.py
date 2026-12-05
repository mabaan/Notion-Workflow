"""Single-record external research refresh with explicit, narrowly scoped writes."""

import json

from research_automation.models.evidence import ExternalResearch

REFRESH_MARKER = "AUTOMATION:external_research"


def refresh_block_research(block):
    """Return metadata only from an explicitly marked automation block."""

    if not is_research_refresh(block):
        return None
    code = block.get("code", {})
    text = "".join(
        item.get("plain_text") or item.get("text", {}).get("content", "")
        for item in code.get("rich_text", [])
    )
    return ExternalResearch.from_dict(json.loads(text)["external_research"])


def is_research_refresh(block):
    caption = block.get("code", {}).get("caption", [])
    text = "".join(
        item.get("plain_text") or item.get("text", {}).get("content", "")
        for item in caption
    )
    return block.get("type") == "code" and text == REFRESH_MARKER


def apply_evidence_backfill(notion, page_id, research: ExternalResearch):
    """Upsert one automation block. Retrying reads its ID before any append."""

    if not research.verified:
        raise ValueError("Backfill requires verified external evidence.")
    blocks = notion.list_block_children(page_id)
    managed = [block for block in blocks if is_research_refresh(block)]
    metadata = json.dumps({"external_research": research.to_dict()}, ensure_ascii=False)
    code = {
        "language": "json",
        "caption": [{"type": "text", "text": {"content": REFRESH_MARKER}}],
        "rich_text": [
            {"type": "text", "text": {"content": metadata[start : start + 1800]}}
            for start in range(0, len(metadata), 1800)
        ],
    }
    if managed:
        notion.update_block(managed[0]["id"], code=code)
        for duplicate in managed[1:]:
            notion.delete_block(duplicate["id"])
    else:
        notion.append_block_children(
            page_id, [{"object": "block", "type": "code", "code": code}]
        )
