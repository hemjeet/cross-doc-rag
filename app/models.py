from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


GlobalSubtype = Literal[
    "common_intersection",
    "filtered_discovery",
    "suite_summary",
    "cross_cutting_pattern",
]


class RoutePlan(BaseModel):
    """Structured routing decision for an incoming user query."""

    mode: Literal["local", "global"] = Field(
        description="Use 'local' for single-product narrow lookups; 'global' for multi-document synthesis."
    )
    global_subtype: Optional[GlobalSubtype] = Field(
        default=None,
        description="Required when mode == 'global'. Classifies the cross-document synthesis strategy.",
    )
    target_entity: Optional[str] = Field(
        default=None,
        description="Specific product name when mode == 'local' (e.g., 'QuickLink'), else null.",
    )
    target_suite: Optional[str] = Field(
        default=None,
        description="Product suite name if the query is scoped to a specific suite, else null.",
    )
    reasoning: str = Field(
        default="",
        description="Concise explanation of why this routing plan was selected.",
    )


class ProductProfile(BaseModel):
    """Structured per-product representation extracted during the parallel Map stage."""

    product_name: str
    suite: str
    core_features: list[str] = Field(default_factory=list)
    processing_speed: str
    supports_realtime: bool
    supported_markets: list[str] = Field(default_factory=list)
    client_segments: list[str] = Field(default_factory=list)
    key_benefits: list[str] = Field(default_factory=list)
    explicit_limitations: list[str] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)


class ChunkMetadata(BaseModel):
    """Structured metadata persisted in the JSONB metadata column."""

    doc_version: str = "v1.0"
    is_active: bool = True
    regions: list[str] = Field(default_factory=list)
    chunk_type: Literal["section", "summary"] = "section"
    source_file: str = ""
    client_segments: list[str] = Field(default_factory=list)


class ChunkRecord(BaseModel):
    """Full chunk record ready for vector store upsert."""

    id: UUID = Field(default_factory=uuid4)
    doc_id: str
    entity_name: str
    product_suite: str
    section_title: str
    chunk_index: int
    content: str
    metadata: dict[str, Any]
    embedding: list[float]
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class RetrievedChunk(BaseModel):
    """Chunk returned from local or per-entity vector search."""

    id: UUID
    doc_id: str
    entity_name: str
    product_suite: str
    section_title: str
    chunk_index: int
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    similarity: float = 0.0

    @property
    def citation(self) -> str:
        """Return canonical [Product - Section] citation label."""
        return f"[{self.entity_name} - {self.section_title}]"


class IngestRequest(BaseModel):
    """Optional parameters for triggering document ingestion."""

    docs_dir: Optional[str] = None
    doc_version: str = "v1.0"
    replace_existing: bool = True


class IngestResponse(BaseModel):
    """Summary returned by POST /ingest."""

    status: str
    documents_processed: int
    chunks_upserted: int
    doc_version: str
    entities: list[str]


class QueryRequest(BaseModel):
    """Payload accepted by POST /query."""

    query: str = Field(..., min_length=2, max_length=2000)
    k_local: int = Field(default=6, ge=1, le=20)
    k_per_entity: int = Field(default=2, ge=1, le=6)


class QueryResponse(BaseModel):
    """Grounded response returned by POST /query."""

    query: str
    route: RoutePlan
    answer: str
    citations: list[str] = Field(default_factory=list)
    profiles: list[ProductProfile] = Field(default_factory=list)
    retrieved_chunks_count: int = 0


class HealthResponse(BaseModel):
    """Status payload returned by GET /health."""

    status: str
    db_backend: str
    llm_backend: str
    active_chunks: int
    indexed_entities: list[str]
