"""Collapsed metadata, legacy reads and idempotent migration without live writes."""

from copy import deepcopy

import httpx
import pytest

from research_automation.models.evidence import (
    EvidenceFact,
    EvidenceSource,
    ExternalResearch,
)
from research_automation.pipeline.draft import _load_research_notes
from research_automation.pipeline.evidence_backfill import apply_evidence_backfill
from research_automation.utils.research_metadata import (
    TECHNICAL_TITLE,
    block_text,
    metadata_toggle,
)


class BlockAPI:
    """Model Notion's separate child-list calls and server-assigned block IDs."""

    def __init__(self, blocks=()):
        self.nodes, self.children = {}, {"page": []}
        self.operations = []
        self.properties = {"Status": "Use in Newsletter"}
        self.append_block_children("page", blocks)
        self.operations.clear()

    def append_block_children(self, parent, blocks):
        self.operations.append(("append", parent))
        for source in blocks:
            block = deepcopy(source)
            key = str(len(self.nodes) + 1)
            descendants = block[block["type"]].pop("children", [])
            block.update(id=key, has_children=bool(descendants))
            self.nodes[key] = block
            self.children.setdefault(parent, []).append(key)
            self.children[key] = []
            if descendants:
                self.append_block_children(key, descendants)

    def list_block_children(self, parent):
        return [deepcopy(self.nodes[key]) for key in self.children[parent]]

    def update_block(self, key, **payload):
        self.operations.append(("update", key))
        self.nodes[key].update(deepcopy(payload))

    def delete_block(self, key):
        self.operations.append(("delete", key))
        for children in self.children.values():
            if key in children:
                children.remove(key)


def research():
    url = "https://official.example/announcement"
    return ExternalResearch(
        "https://publisher.example/story",
        "blocked",
        "verified",
        [EvidenceSource(url, "Official")],
        [
            EvidenceFact(
                f"The source establishes qualified factual point {index} with its original terms.",
                url,
            )
            for index in range(12)
        ],
        ["Country allocations remain unspecified."],
        [{"stage": "search", "query": "source evidence " * 100} for _ in range(5)],
    )


def heading():
    return {
        "type": "heading_2",
        "heading_2": {"rich_text": [{"text": {"content": "Research Notes"}}]},
    }


def test_nested_long_json_roundtrip_joins_rich_text_items_and_retrieves_children():
    result = research()
    toggle = metadata_toggle(result)
    code = toggle["toggle"]["children"][0]["code"]
    assert len(code["rich_text"]) > 1
    assert max(len(item["text"]["content"]) for item in code["rich_text"]) <= 1800
    api = BlockAPI([heading(), toggle])
    notes = _load_research_notes(api, "page")
    assert notes["external_research"].to_dict() == result.to_dict()
    assert notes["factual_points"] == [fact.text for fact in result.facts]
    assert api.list_block_children("page")[1]["type"] == "toggle"
    assert block_text(api.list_block_children("page")[1]) == TECHNICAL_TITLE
    assert api.operations == []


def test_legacy_top_level_json_still_parses():
    result = research()
    legacy = metadata_toggle(result)["toggle"]["children"][0]
    notes = _load_research_notes(BlockAPI([heading(), legacy]), "page")
    assert notes["external_research"].to_dict() == result.to_dict()


def test_refresh_migrates_only_marked_legacy_code_then_updates_nested_code_in_place():
    result = research()
    human = {
        "type": "paragraph",
        "paragraph": {"rich_text": [{"text": {"content": "Human editorial notes"}}]},
    }
    legacy = metadata_toggle(result, refresh=True)["toggle"]["children"][0]
    api = BlockAPI([human, legacy, deepcopy(legacy)])
    human_id = api.children["page"][0]
    apply_evidence_backfill(api, "page", result)
    first_root = list(api.children["page"])
    assert len(first_root) == 2
    assert api.operations[0][0] == "append"
    assert any(operation[0] == "delete" for operation in api.operations)
    api.operations.clear()
    apply_evidence_backfill(api, "page", result)
    assert api.children["page"] == first_root
    assert [operation[0] for operation in api.operations] == ["update"]
    assert block_text(api.nodes[human_id]) == "Human editorial notes"
    assert api.properties == {"Status": "Use in Newsletter"}
    assert _load_research_notes(api, "page")["external_research"].verified


def test_ambiguous_append_retry_recovers_without_duplicate_or_lost_legacy_data():
    result = research()
    api = BlockAPI([metadata_toggle(result, refresh=True)["toggle"]["children"][0]])
    append = api.append_block_children
    failed = False

    def ambiguous(parent, blocks):
        nonlocal failed
        append(parent, blocks)
        if parent == "page" and not failed:
            failed = True
            raise httpx.ReadTimeout("Server applied append but response was lost")

    api.append_block_children = ambiguous
    with pytest.raises(httpx.ReadTimeout):
        apply_evidence_backfill(api, "page", result)
    assert len(api.children["page"]) == 2
    apply_evidence_backfill(api, "page", result)
    assert len(api.children["page"]) == 1
    assert (
        _load_research_notes(api, "page")["external_research"].to_dict()
        == result.to_dict()
    )


def test_unrelated_human_toggle_is_not_interpreted_as_automation_metadata():
    toggle = metadata_toggle(research())
    toggle["toggle"]["rich_text"][0]["text"]["content"] = "Human evidence scratchpad"
    assert (
        _load_research_notes(BlockAPI([heading(), toggle]), "page")["external_research"]
        is None
    )


def test_duplicate_child_refresh_preserves_retained_metadata_and_human_siblings():
    result = research()
    toggle = metadata_toggle(result, refresh=True)
    toggle["toggle"]["children"].extend(
        [
            deepcopy(toggle["toggle"]["children"][0]),
            {
                "type": "paragraph",
                "paragraph": {"rich_text": [{"text": {"content": "Human note"}}]},
            },
        ]
    )
    api = BlockAPI([heading(), toggle])
    toggle_id = api.children["page"][1]
    apply_evidence_backfill(api, "page", result)
    children = api.list_block_children(toggle_id)
    assert len(children) == 2
    assert block_text(children[1]) == "Human note"
    assert _load_research_notes(api, "page")["external_research"].verified
    apply_evidence_backfill(api, "page", result)
    assert len(api.list_block_children(toggle_id)) == 2
