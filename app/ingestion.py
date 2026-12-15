from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from app.llm import LLMClient
from app.models import ChunkMetadata, ChunkRecord, IngestResponse

if TYPE_CHECKING:
    from app.retrievers import VectorStore


@dataclass
class ParsedDocument:
    """Parsed metadata and raw markdown content of a product specification."""

    doc_id: str
    entity_name: str
    product_suite: str
    doc_version: str
    regions: list[str]
    client_segments: list[str]
    source_file: str
    raw_text: str


@dataclass
class SectionChunk:
    """Intermediate chunk produced before embedding."""

    section_title: str
    chunk_index: int
    content: str
    chunk_type: str = "section"


def parse_document_metadata(raw_text: str, source_file: str, default_version: str = "v1.0") -> ParsedDocument:
    """Extract structured document-level metadata from markdown headers and tables."""
    doc_id_m = re.search(r"\*\*Document ID:\*\*\s*`?([^`\n]+)`?", raw_text)
    name_m = re.search(r"\*\*Product Name:\*\*\s*(.+)", raw_text)
    suite_m = re.search(r"\*\*Product Suite:\*\*\s*(.+)", raw_text)
    ver_m = re.search(r"\*\*Document Version:\*\*\s*(.+)", raw_text)

    entity_name = name_m.group(1).strip() if name_m else Path(source_file).stem.title()
    doc_id = doc_id_m.group(1).strip() if doc_id_m else f"doc-{entity_name.lower()}-{default_version}"
    product_suite = suite_m.group(1).strip() if suite_m else "General Suite"
    doc_version = ver_m.group(1).strip() if ver_m else default_version

    regions: list[str] = []
    for region in ("US", "EU", "UK", "APAC", "LATAM"):
        if re.search(rf"\|\s*\*\*{region}\*\*\s*\|\s*Supported\b", raw_text, re.IGNORECASE):
            regions.append(region)

    client_segments = _extract_client_segments(raw_text)

    return ParsedDocument(
        doc_id=doc_id,
        entity_name=entity_name,
        product_suite=product_suite,
        doc_version=doc_version,
        regions=regions,
        client_segments=client_segments,
        source_file=source_file,
        raw_text=raw_text,
    )


def _extract_client_segments(raw_text: str) -> list[str]:
    """Extract client segment labels from the Client Segments section."""
    sec_match = re.search(
        r"^##\s+\d*\.?\s*Target Client Segments.*?(?=^##\s|\Z)",
        raw_text,
        re.MULTILINE | re.DOTALL,
    )
    scope = sec_match.group(0) if sec_match else raw_text
    segments: list[str] = []
    for bold in re.findall(r"\*\*([^*]{4,80})\*\*", scope):
        cleaned = bold.strip().rstrip(".,:")
        if cleaned not in segments:
            segments.append(cleaned)
    return segments


def _split_section_into_blocks(section_body: str) -> list[str]:
    """Split a section body into paragraphs while keeping Markdown tables intact."""
    lines = section_body.splitlines()
    blocks: list[str] = []
    current_lines: list[str] = []
    in_table = False

    def flush() -> None:
        nonlocal current_lines
        text = "\n".join(current_lines).strip()
        if text:
            blocks.append(text)
        current_lines = []

    for line in lines:
        stripped = line.strip()
        is_table_line = stripped.startswith("|") and stripped.endswith("|")

        if is_table_line:
            if not in_table and current_lines:
                flush()
            in_table = True
            current_lines.append(line)
        else:
            if in_table:
                flush()
                in_table = False
            if not stripped:
                if current_lines:
                    flush()
            else:
                current_lines.append(line)

    if current_lines:
        flush()
    return blocks


def chunk_markdown_sections(
    raw_text: str,
    max_chars: int = 1600,
) -> list[SectionChunk]:
    """Section-aware Markdown chunker that preserves headings and never splits Markdown tables mid-row."""
    lines = raw_text.splitlines()
    sections: list[tuple[str, list[str]]] = []
    current_title = "Overview & Metadata"
    current_lines: list[str] = []

    for line in lines:
        heading_match = re.match(r"^(#{1,3})\s+(.+)$", line.strip())
        if heading_match:
            level = len(heading_match.group(1))
            title_text = heading_match.group(2).strip()
            if level == 1:
                current_title = "Overview & Metadata"
                current_lines.append(line)
                continue
            if current_lines:
                sections.append((current_title, current_lines))
            current_title = title_text
            current_lines = []
        else:
            current_lines.append(line)

    if current_lines:
        sections.append((current_title, current_lines))

    chunks: list[SectionChunk] = []
    chunk_idx = 0

    for title, body_lines in sections:
        body = "\n".join(body_lines).strip()
        if not body:
            continue

        blocks = _split_section_into_blocks(body)
        buffer: list[str] = []
        buffer_len = 0

        for block in blocks:
            block_len = len(block)
            if buffer and (buffer_len + block_len + 2 > max_chars):
                chunks.append(
                    SectionChunk(
                        section_title=title,
                        chunk_index=chunk_idx,
                        content=f"## {title}\n\n" + "\n\n".join(buffer),
                        chunk_type="section",
                    )
                )
                chunk_idx += 1
                buffer = [block]
                buffer_len = block_len
            else:
                buffer.append(block)
                buffer_len += block_len + (2 if len(buffer) > 1 else 0)

        if buffer:
            chunks.append(
                SectionChunk(
                    section_title=title,
                    chunk_index=chunk_idx,
                    content=f"## {title}\n\n" + "\n\n".join(buffer),
                    chunk_type="section",
                )
            )
            chunk_idx += 1

    return chunks


def build_summary_chunk(doc: ParsedDocument, chunk_index: int) -> SectionChunk:
    """Create a structured ingestion-time overview chunk capturing key commercial & technical facts."""
    text_lower = doc.raw_text.lower()

    features: list[str] = []
    for label, pattern in (
        ("REST APIs: Supported", r"rest apis?"),
        ("Webhook events: Supported", r"webhook events?"),
        ("Visa/Mastercard rails: Supported", r"visa/mastercard rails?"),
    ):
        if re.search(pattern, text_lower):
            features.append(label)

    if "explicitly does **not** support `3ds2`" in text_lower or "3ds2 authentication | **not supported**" in text_lower:
        features.append("3DS2: Not Supported (explicitly unsupported)")
    elif "3ds2" in text_lower:
        features.append("3DS2: Supported")

    if "automated partial refunds | not supported" in text_lower or "does **not** support **automated partial refunds**" in text_lower:
        features.append("Automated partial refunds: Not Supported (manual-only)")
    elif "automated partial refunds" in text_lower:
        features.append("Automated partial refunds: Supported")

    if "real-time processing | not supported" in text_lower or "real-time processing | **not supported" in text_lower:
        speed = "Batch clearing only (T+2 to T+3); real-time processing: Not Supported"
        features.append("Real-time processing: Not Supported")
    else:
        speed = "Real-time processing & instant settlement (T+0)"
        features.append("Real-time processing (T+0): Supported")

    overview_sec = re.search(
        r"^##\s+1\.\s+Executive Overview.*?(?=^##\s|\Z)",
        doc.raw_text,
        re.MULTILINE | re.DOTALL,
    )
    benefits_line = "Unified enterprise payment/liquidity orchestration."
    if overview_sec:
        paras = [p.strip() for p in overview_sec.group(0).splitlines()[1:] if p.strip()]
        if paras:
            benefits_line = "; ".join(paras[:2])

    summary_text = "\n".join(
        [
            f"Product: {doc.entity_name}",
            f"Suite: {doc.product_suite}",
            f"Document Version: {doc.doc_version}",
            f"Core Features: {'; '.join(features)}",
            f"Processing Speed: {speed}",
            f"Supported Markets: {', '.join(doc.regions) if doc.regions else 'None'}",
            f"Client Segments: {'; '.join(doc.client_segments) if doc.client_segments else 'General'}",
            f"Key Benefits: {benefits_line}",
        ]
    )

    return SectionChunk(
        section_title="Product Summary",
        chunk_index=chunk_index,
        content=summary_text,
        chunk_type="summary",
    )


async def ingest_directory(
    docs_dir: Path,
    vector_store: VectorStore,
    llm_client: LLMClient,
    doc_version: Optional[str] = None,
    replace_existing: bool = True,
) -> IngestResponse:
    """Read Markdown specs from docs_dir, chunk, embed, and idempotently upsert into vector_store."""
    md_files = sorted(docs_dir.glob("*.md"))
    if not md_files:
        raise FileNotFoundError(f"No Markdown files found in {docs_dir}")

    if hasattr(vector_store, "ensure_schema"):
        await vector_store.ensure_schema()

    total_chunks = 0
    entities: list[str] = []
    effective_version = doc_version or "v1.0"

    for md_file in md_files:
        raw_text = md_file.read_text(encoding="utf-8")
        parsed = parse_document_metadata(
            raw_text=raw_text,
            source_file=md_file.name,
            default_version=effective_version,
        )
        if doc_version:
            parsed.doc_version = doc_version

        section_chunks = chunk_markdown_sections(raw_text)
        summary_chunk = build_summary_chunk(parsed, chunk_index=len(section_chunks))
        all_chunks = section_chunks + [summary_chunk]

        embeddings = await llm_client.embed_texts([c.content for c in all_chunks])

        await vector_store.prepare_doc_reingestion(
            doc_id=parsed.doc_id,
            doc_version=parsed.doc_version,
            replace_existing=replace_existing,
        )

        records: list[ChunkRecord] = []
        for chunk, embedding in zip(all_chunks, embeddings):
            meta = ChunkMetadata(
                doc_version=parsed.doc_version,
                is_active=True,
                regions=parsed.regions,
                chunk_type="summary" if chunk.chunk_type == "summary" else "section",
                source_file=parsed.source_file,
                client_segments=parsed.client_segments,
            )
            records.append(
                ChunkRecord(
                    doc_id=parsed.doc_id,
                    entity_name=parsed.entity_name,
                    product_suite=parsed.product_suite,
                    section_title=chunk.section_title,
                    chunk_index=chunk.chunk_index,
                    content=chunk.content,
                    metadata=meta.model_dump(),
                    embedding=embedding,
                )
            )

        upserted = await vector_store.upsert_chunks(records)
        total_chunks += upserted
        entities.append(parsed.entity_name)

    return IngestResponse(
        status="ok",
        documents_processed=len(md_files),
        chunks_upserted=total_chunks,
        doc_version=effective_version,
        entities=entities,
    )
