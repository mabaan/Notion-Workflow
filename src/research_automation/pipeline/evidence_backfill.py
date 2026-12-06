"""Single-record external research refresh with explicit, narrowly scoped writes."""

import json

from research_automation.models.evidence import ExternalResearch
from research_automation.utils.research_metadata import (
    REFRESH_MARKER,
    metadata_blocks,
    metadata_toggle,
    technical_children,
)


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
    managed = [(code, parent) for code, parent in metadata_blocks(blocks, notion) if is_research_refresh(code)]
    wrapped = next(((code, parent) for code, parent in managed if parent.get('type') == 'toggle'), None)
    toggle = metadata_toggle(research, refresh=True)
    if wrapped:
        notion.update_block(wrapped[0]['id'], code=toggle['toggle']['children'][0]['code'])
    else:
        # Append first: a failed migration never destroys the previous evidence.
        # An ambiguous successful append is found by the next read, so retry is safe.
        notion.append_block_children(page_id, [toggle])
    deleted = set()
    for code, parent in managed:
        if wrapped and code['id'] == wrapped[0]['id']:
            continue
        # A duplicate child may share the retained toggle or live beside human
        # notes. Remove its code only in those cases, preserving sibling content.
        remove_parent = (
            parent.get('type') == 'toggle'
            and (not wrapped or parent['id'] != wrapped[1]['id'])
            and all(is_research_refresh(child) for child in technical_children(parent, notion))
        )
        target = parent['id'] if remove_parent else code['id']
        if target not in deleted:
            notion.delete_block(target)
            deleted.add(target)
