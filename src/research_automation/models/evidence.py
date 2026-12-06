"""Concise external evidence persisted with Research Notes, without source bodies."""

from dataclasses import asdict, dataclass, field


@dataclass
class EvidenceSource:
    url: str
    organization: str
    published_date: str = ""
    text_retrieved: bool = True


@dataclass
class EvidenceFact:
    text: str
    source_url: str
    corroborating_urls: list[str] = field(default_factory=list)

    @property
    def source_urls(self) -> list[str]:
        return [self.source_url, *self.corroborating_urls]


@dataclass
class ExternalResearch:
    original_url: str
    original_status: str
    status: str = "no_usable_evidence"
    sources: list[EvidenceSource] = field(default_factory=list)
    facts: list[EvidenceFact] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    diagnostics: list[dict] = field(default_factory=list)

    @property
    def verified(self) -> bool:
        return self.status == "verified" and bool(self.sources and self.facts)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ExternalResearch":
        return cls(
            original_url=data["original_url"],
            original_status=data["original_status"],
            status=data["status"],
            sources=[EvidenceSource(**item) for item in data.get("sources", [])],
            facts=[EvidenceFact(**item) for item in data.get("facts", [])],
            limitations=list(data.get("limitations", [])),
            diagnostics=list(data.get("diagnostics", []))[:40],
        )
