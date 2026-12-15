from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Optional, Protocol
from uuid import UUID

import numpy as np
import psycopg
from psycopg.rows import dict_row

from app.config import Settings
from app.models import ChunkRecord, RetrievedChunk


class VectorStore(Protocol):
    """Storage abstraction implemented by both MockVectorStore and SupabaseVectorStore."""

    async def prepare_doc_reingestion(
        self,
        doc_id: str,
        doc_version: str,
        replace_existing: bool = True,
    ) -> None: ...

    async def upsert_chunks(self, records: list[ChunkRecord]) -> int: ...

    async def match_chunks_local(
        self,
        query_embedding: list[float],
        match_count: int = 6,
        filter_entity: Optional[str] = None,
        filter_suite: Optional[str] = None,
        only_active: bool = True,
    ) -> list[RetrievedChunk]: ...

    async def match_chunks_per_entity(
        self,
        query_embedding: list[float],
        k_per_entity: int = 2,
        filter_suite: Optional[str] = None,
        only_active: bool = True,
    ) -> list[RetrievedChunk]: ...

    async def get_summary_chunks(
        self,
        filter_suite: Optional[str] = None,
        only_active: bool = True,
    ) -> list[RetrievedChunk]: ...

    async def retrieve_local(
        self,
        query_embedding: list[float],
        match_count: int = 6,
        filter_entity: Optional[str] = None,
        filter_suite: Optional[str] = None,
        only_active: bool = True,
    ) -> list[RetrievedChunk]: ...

    async def retrieve_global_per_entity(
        self,
        query_embedding: list[float],
        k_per_entity: int = 2,
        filter_suite: Optional[str] = None,
        only_active: bool = True,
    ) -> dict[str, list[RetrievedChunk]]: ...

    async def stats(self) -> tuple[int, list[str]]: ...


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    a = np.asarray(vec_a, dtype=np.float32)
    b = np.asarray(vec_b, dtype=np.float32)
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)


def _merge_per_entity_with_summaries(
    per_entity_chunks: list[RetrievedChunk],
    summary_chunks: list[RetrievedChunk],
) -> dict[str, list[RetrievedChunk]]:
    """Group per-entity top-k chunks and append each product's summary chunk without duplicates."""
    grouped: dict[str, list[RetrievedChunk]] = {}
    seen_ids: set[UUID] = set()

    for chunk in per_entity_chunks:
        grouped.setdefault(chunk.entity_name, []).append(chunk)
        seen_ids.add(chunk.id)

    for summary in summary_chunks:
        if summary.id not in seen_ids:
            grouped.setdefault(summary.entity_name, []).append(summary)
            seen_ids.add(summary.id)

    return dict(sorted(grouped.items(), key=lambda kv: kv[0]))


class MockVectorStore:
    """In-memory pgvector emulator mirroring match_chunks_local and match_chunks_per_entity RPCs."""

    def __init__(self) -> None:
        self._rows: list[ChunkRecord] = []

    async def prepare_doc_reingestion(
        self,
        doc_id: str,
        doc_version: str,
        replace_existing: bool = True,
    ) -> None:
        if replace_existing:
            self._rows = [
                row
                for row in self._rows
                if not (row.doc_id == doc_id and row.metadata.get("doc_version") == doc_version)
            ]
        for row in self._rows:
            if row.doc_id == doc_id and (not replace_existing or row.metadata.get("doc_version") != doc_version):
                row.metadata["is_active"] = False

    async def upsert_chunks(self, records: list[ChunkRecord]) -> int:
        existing_by_id = {row.id: idx for idx, row in enumerate(self._rows)}
        for record in records:
            if record.id in existing_by_id:
                self._rows[existing_by_id[record.id]] = record
            else:
                self._rows.append(record)
        return len(records)

    def _matches_filters(
        self,
        row: ChunkRecord,
        filter_entity: Optional[str],
        filter_suite: Optional[str],
        only_active: bool,
    ) -> bool:
        if filter_entity and row.entity_name.lower() != filter_entity.lower():
            return False
        if filter_suite and row.product_suite.lower() != filter_suite.lower():
            return False
        if only_active and not bool(row.metadata.get("is_active", True)):
            return False
        return True

    def _to_retrieved(self, row: ChunkRecord, similarity: float) -> RetrievedChunk:
        return RetrievedChunk(
            id=row.id,
            doc_id=row.doc_id,
            entity_name=row.entity_name,
            product_suite=row.product_suite,
            section_title=row.section_title,
            chunk_index=row.chunk_index,
            content=row.content,
            metadata=dict(row.metadata),
            similarity=similarity,
        )

    async def match_chunks_local(
        self,
        query_embedding: list[float],
        match_count: int = 6,
        filter_entity: Optional[str] = None,
        filter_suite: Optional[str] = None,
        only_active: bool = True,
    ) -> list[RetrievedChunk]:
        scored = [
            self._to_retrieved(row, _cosine_similarity(query_embedding, row.embedding))
            for row in self._rows
            if self._matches_filters(row, filter_entity, filter_suite, only_active)
        ]
        scored.sort(key=lambda c: c.similarity, reverse=True)
        return scored[: max(match_count, 1)]

    async def match_chunks_per_entity(
        self,
        query_embedding: list[float],
        k_per_entity: int = 2,
        filter_suite: Optional[str] = None,
        only_active: bool = True,
    ) -> list[RetrievedChunk]:
        by_entity: dict[str, list[RetrievedChunk]] = {}
        for row in self._rows:
            if not self._matches_filters(row, None, filter_suite, only_active):
                continue
            sim = _cosine_similarity(query_embedding, row.embedding)
            by_entity.setdefault(row.entity_name, []).append(self._to_retrieved(row, sim))

        result: list[RetrievedChunk] = []
        limit = max(k_per_entity, 1)
        for entity_name in sorted(by_entity):
            ranked = sorted(by_entity[entity_name], key=lambda c: c.similarity, reverse=True)
            result.extend(ranked[:limit])
        return result

    async def get_summary_chunks(
        self,
        filter_suite: Optional[str] = None,
        only_active: bool = True,
    ) -> list[RetrievedChunk]:
        summaries: list[RetrievedChunk] = []
        for row in self._rows:
            if not self._matches_filters(row, None, filter_suite, only_active):
                continue
            if row.metadata.get("chunk_type") == "summary":
                summaries.append(self._to_retrieved(row, 1.0))
        return summaries

    async def retrieve_local(
        self,
        query_embedding: list[float],
        match_count: int = 6,
        filter_entity: Optional[str] = None,
        filter_suite: Optional[str] = None,
        only_active: bool = True,
    ) -> list[RetrievedChunk]:
        return await self.match_chunks_local(
            query_embedding=query_embedding,
            match_count=match_count,
            filter_entity=filter_entity,
            filter_suite=filter_suite,
            only_active=only_active,
        )

    async def retrieve_global_per_entity(
        self,
        query_embedding: list[float],
        k_per_entity: int = 2,
        filter_suite: Optional[str] = None,
        only_active: bool = True,
    ) -> dict[str, list[RetrievedChunk]]:
        top_k = await self.match_chunks_per_entity(
            query_embedding=query_embedding,
            k_per_entity=k_per_entity,
            filter_suite=filter_suite,
            only_active=only_active,
        )
        summaries = await self.get_summary_chunks(
            filter_suite=filter_suite,
            only_active=only_active,
        )
        return _merge_per_entity_with_summaries(top_k, summaries)

    async def stats(self) -> tuple[int, list[str]]:
        active = [r for r in self._rows if bool(r.metadata.get("is_active", True))]
        entities = sorted({r.entity_name for r in active})
        return len(active), entities


class SupabaseVectorStore:
    """Supabase pgvector store calling match_chunks_local and match_chunks_per_entity SQL RPCs."""

    def __init__(self, supabase_url: str, supabase_key: str) -> None:
        self._url = supabase_url
        self._key = supabase_key
        self._client: Any = None

    async def _get_client(self) -> Any:
        if self._client is None:
            from supabase import acreate_client

            self._client = await acreate_client(self._url, self._key)
        return self._client

    async def prepare_doc_reingestion(
        self,
        doc_id: str,
        doc_version: str,
        replace_existing: bool = True,
    ) -> None:
        client = await self._get_client()
        if replace_existing:
            await (
                client.table("document_chunks")
                .delete()
                .eq("doc_id", doc_id)
                .eq("metadata->>doc_version", doc_version)
                .execute()
            )
            older = (
                await client.table("document_chunks")
                .select("id, metadata")
                .eq("doc_id", doc_id)
                .neq("metadata->>doc_version", doc_version)
                .execute()
            )
            for row in older.data or []:
                meta = dict(row.get("metadata") or {})
                meta["is_active"] = False
                await (
                    client.table("document_chunks")
                    .update({"metadata": meta})
                    .eq("id", row["id"])
                    .execute()
                )
        else:
            existing = (
                await client.table("document_chunks")
                .select("id, metadata")
                .eq("doc_id", doc_id)
                .execute()
            )
            for row in existing.data or []:
                meta = dict(row.get("metadata") or {})
                meta["is_active"] = False
                await (
                    client.table("document_chunks")
                    .update({"metadata": meta})
                    .eq("id", row["id"])
                    .execute()
                )

    async def upsert_chunks(self, records: list[ChunkRecord]) -> int:
        if not records:
            return 0
        client = await self._get_client()
        payload = [
            {
                "id": str(r.id),
                "doc_id": r.doc_id,
                "entity_name": r.entity_name,
                "product_suite": r.product_suite,
                "section_title": r.section_title,
                "chunk_index": r.chunk_index,
                "content": r.content,
                "metadata": r.metadata,
                "embedding": r.embedding,
                "created_at": r.created_at.isoformat(),
            }
            for r in records
        ]
        await client.table("document_chunks").upsert(payload).execute()
        return len(records)

    def _row_to_retrieved(self, row: dict[str, Any]) -> RetrievedChunk:
        meta = row.get("metadata") or {}
        if isinstance(meta, str):
            meta = json.loads(meta)
        return RetrievedChunk(
            id=UUID(str(row["id"])),
            doc_id=row["doc_id"],
            entity_name=row["entity_name"],
            product_suite=row["product_suite"],
            section_title=row["section_title"],
            chunk_index=int(row["chunk_index"]),
            content=row["content"],
            metadata=meta,
            similarity=float(row.get("similarity", 1.0)),
        )

    async def match_chunks_local(
        self,
        query_embedding: list[float],
        match_count: int = 6,
        filter_entity: Optional[str] = None,
        filter_suite: Optional[str] = None,
        only_active: bool = True,
    ) -> list[RetrievedChunk]:
        client = await self._get_client()
        resp = await client.rpc(
            "match_chunks_local",
            {
                "query_embedding": query_embedding,
                "match_count": match_count,
                "filter_entity": filter_entity,
                "filter_suite": filter_suite,
                "only_active": only_active,
            },
        ).execute()
        return [self._row_to_retrieved(row) for row in (resp.data or [])]

    async def match_chunks_per_entity(
        self,
        query_embedding: list[float],
        k_per_entity: int = 2,
        filter_suite: Optional[str] = None,
        only_active: bool = True,
    ) -> list[RetrievedChunk]:
        client = await self._get_client()
        resp = await client.rpc(
            "match_chunks_per_entity",
            {
                "query_embedding": query_embedding,
                "k_per_entity": k_per_entity,
                "filter_suite": filter_suite,
                "only_active": only_active,
            },
        ).execute()
        return [self._row_to_retrieved(row) for row in (resp.data or [])]

    async def get_summary_chunks(
        self,
        filter_suite: Optional[str] = None,
        only_active: bool = True,
    ) -> list[RetrievedChunk]:
        client = await self._get_client()
        query = (
            client.table("document_chunks")
            .select("id, doc_id, entity_name, product_suite, section_title, chunk_index, content, metadata")
            .eq("metadata->>chunk_type", "summary")
        )
        if filter_suite:
            query = query.ilike("product_suite", filter_suite)
        if only_active:
            query = query.eq("metadata->>is_active", "true")
        resp = await query.execute()
        return [self._row_to_retrieved(row) for row in (resp.data or [])]

    async def retrieve_local(
        self,
        query_embedding: list[float],
        match_count: int = 6,
        filter_entity: Optional[str] = None,
        filter_suite: Optional[str] = None,
        only_active: bool = True,
    ) -> list[RetrievedChunk]:
        return await self.match_chunks_local(
            query_embedding=query_embedding,
            match_count=match_count,
            filter_entity=filter_entity,
            filter_suite=filter_suite,
            only_active=only_active,
        )

    async def retrieve_global_per_entity(
        self,
        query_embedding: list[float],
        k_per_entity: int = 2,
        filter_suite: Optional[str] = None,
        only_active: bool = True,
    ) -> dict[str, list[RetrievedChunk]]:
        top_k = await self.match_chunks_per_entity(
            query_embedding=query_embedding,
            k_per_entity=k_per_entity,
            filter_suite=filter_suite,
            only_active=only_active,
        )
        summaries = await self.get_summary_chunks(
            filter_suite=filter_suite,
            only_active=only_active,
        )
        return _merge_per_entity_with_summaries(top_k, summaries)

    async def stats(self) -> tuple[int, list[str]]:
        client = await self._get_client()
        resp = (
            await client.table("document_chunks")
            .select("entity_name, metadata")
            .eq("metadata->>is_active", "true")
            .execute()
        )
        rows = resp.data or []
        entities = sorted({r["entity_name"] for r in rows})
        return len(rows), entities


def _vector_literal(embedding: list[float]) -> str:
    return "[" + ",".join(f"{val:.8f}" for val in embedding) + "]"


class PostgresVectorStore:
    """Direct psycopg Postgres + pgvector store (compatible with Supabase Postgres URI / pooler)."""

    def __init__(self, postgres_uri: str) -> None:
        self._dsn = postgres_uri

    def _connect_sync(self) -> psycopg.Connection[dict[str, Any]]:
        return psycopg.connect(
            self._dsn,
            row_factory=dict_row,
            prepare_threshold=None,
        )

    def _ensure_schema_sync(self, schema_path: Optional[Path] = None) -> None:
        path = schema_path or (Path(__file__).resolve().parent.parent / "db" / "schema.sql")
        sql_text = path.read_text(encoding="utf-8")
        with self._connect_sync() as conn:
            with conn.cursor() as cur:
                cur.execute(sql_text)
            conn.commit()

    async def ensure_schema(self, schema_path: Optional[Path] = None) -> None:
        """Apply db/schema.sql idempotently if needed."""
        await asyncio.to_thread(self._ensure_schema_sync, schema_path)

    def _prepare_doc_reingestion_sync(
        self,
        doc_id: str,
        doc_version: str,
        replace_existing: bool,
    ) -> None:
        with self._connect_sync() as conn:
            with conn.cursor() as cur:
                if replace_existing:
                    cur.execute(
                        """
                        DELETE FROM public.document_chunks
                        WHERE doc_id = %s
                          AND metadata->>'doc_version' = %s
                        """,
                        (doc_id, doc_version),
                    )
                    cur.execute(
                        """
                        UPDATE public.document_chunks
                        SET metadata = jsonb_set(metadata, '{is_active}', 'false'::jsonb, true)
                        WHERE doc_id = %s
                          AND COALESCE(metadata->>'doc_version', '') <> %s
                        """,
                        (doc_id, doc_version),
                    )
                else:
                    cur.execute(
                        """
                        UPDATE public.document_chunks
                        SET metadata = jsonb_set(metadata, '{is_active}', 'false'::jsonb, true)
                        WHERE doc_id = %s
                        """,
                        (doc_id,),
                    )
            conn.commit()

    async def prepare_doc_reingestion(
        self,
        doc_id: str,
        doc_version: str,
        replace_existing: bool = True,
    ) -> None:
        await asyncio.to_thread(
            self._prepare_doc_reingestion_sync,
            doc_id,
            doc_version,
            replace_existing,
        )

    def _upsert_chunks_sync(self, records: list[ChunkRecord]) -> int:
        with self._connect_sync() as conn:
            with conn.cursor() as cur:
                for r in records:
                    cur.execute(
                        """
                        INSERT INTO public.document_chunks (
                            id, doc_id, entity_name, product_suite, section_title,
                            chunk_index, content, metadata, embedding, created_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::vector(1536), %s)
                        ON CONFLICT (id) DO UPDATE SET
                            doc_id = EXCLUDED.doc_id,
                            entity_name = EXCLUDED.entity_name,
                            product_suite = EXCLUDED.product_suite,
                            section_title = EXCLUDED.section_title,
                            chunk_index = EXCLUDED.chunk_index,
                            content = EXCLUDED.content,
                            metadata = EXCLUDED.metadata,
                            embedding = EXCLUDED.embedding
                        """,
                        (
                            str(r.id),
                            r.doc_id,
                            r.entity_name,
                            r.product_suite,
                            r.section_title,
                            r.chunk_index,
                            r.content,
                            json.dumps(r.metadata),
                            _vector_literal(r.embedding),
                            r.created_at,
                        ),
                    )
            conn.commit()
        return len(records)

    async def upsert_chunks(self, records: list[ChunkRecord]) -> int:
        if not records:
            return 0
        return await asyncio.to_thread(self._upsert_chunks_sync, records)

    def _row_to_retrieved(self, row: dict[str, Any]) -> RetrievedChunk:
        meta = row.get("metadata") or {}
        if isinstance(meta, str):
            meta = json.loads(meta)
        return RetrievedChunk(
            id=UUID(str(row["id"])),
            doc_id=row["doc_id"],
            entity_name=row["entity_name"],
            product_suite=row["product_suite"],
            section_title=row["section_title"],
            chunk_index=int(row["chunk_index"]),
            content=row["content"],
            metadata=meta,
            similarity=float(row.get("similarity", 1.0)),
        )

    def _query_rows_sync(self, sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        with self._connect_sync() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return list(cur.fetchall())

    async def match_chunks_local(
        self,
        query_embedding: list[float],
        match_count: int = 6,
        filter_entity: Optional[str] = None,
        filter_suite: Optional[str] = None,
        only_active: bool = True,
    ) -> list[RetrievedChunk]:
        vec = _vector_literal(query_embedding)
        rows = await asyncio.to_thread(
            self._query_rows_sync,
            """
            SELECT id, doc_id, entity_name, product_suite, section_title,
                   chunk_index, content, metadata, similarity
            FROM public.match_chunks_local(%s::vector(1536), %s, %s, %s, %s)
            """,
            (vec, match_count, filter_entity, filter_suite, only_active),
        )
        return [self._row_to_retrieved(row) for row in rows]

    async def match_chunks_per_entity(
        self,
        query_embedding: list[float],
        k_per_entity: int = 2,
        filter_suite: Optional[str] = None,
        only_active: bool = True,
    ) -> list[RetrievedChunk]:
        vec = _vector_literal(query_embedding)
        rows = await asyncio.to_thread(
            self._query_rows_sync,
            """
            SELECT id, doc_id, entity_name, product_suite, section_title,
                   chunk_index, content, metadata, similarity
            FROM public.match_chunks_per_entity(%s::vector(1536), %s, %s, %s)
            """,
            (vec, k_per_entity, filter_suite, only_active),
        )
        return [self._row_to_retrieved(row) for row in rows]

    async def get_summary_chunks(
        self,
        filter_suite: Optional[str] = None,
        only_active: bool = True,
    ) -> list[RetrievedChunk]:
        rows = await asyncio.to_thread(
            self._query_rows_sync,
            """
            SELECT id, doc_id, entity_name, product_suite, section_title,
                   chunk_index, content, metadata, 1.0::float AS similarity
            FROM public.document_chunks
            WHERE metadata->>'chunk_type' = 'summary'
              AND (%s::text IS NULL OR LOWER(product_suite) = LOWER(%s))
              AND (NOT %s OR COALESCE((metadata->>'is_active')::boolean, true) = true)
            ORDER BY entity_name ASC
            """,
            (filter_suite, filter_suite, only_active),
        )
        return [self._row_to_retrieved(row) for row in rows]

    async def retrieve_local(
        self,
        query_embedding: list[float],
        match_count: int = 6,
        filter_entity: Optional[str] = None,
        filter_suite: Optional[str] = None,
        only_active: bool = True,
    ) -> list[RetrievedChunk]:
        return await self.match_chunks_local(
            query_embedding=query_embedding,
            match_count=match_count,
            filter_entity=filter_entity,
            filter_suite=filter_suite,
            only_active=only_active,
        )

    async def retrieve_global_per_entity(
        self,
        query_embedding: list[float],
        k_per_entity: int = 2,
        filter_suite: Optional[str] = None,
        only_active: bool = True,
    ) -> dict[str, list[RetrievedChunk]]:
        top_k = await self.match_chunks_per_entity(
            query_embedding=query_embedding,
            k_per_entity=k_per_entity,
            filter_suite=filter_suite,
            only_active=only_active,
        )
        summaries = await self.get_summary_chunks(
            filter_suite=filter_suite,
            only_active=only_active,
        )
        return _merge_per_entity_with_summaries(top_k, summaries)

    async def stats(self) -> tuple[int, list[str]]:
        rows = await asyncio.to_thread(
            self._query_rows_sync,
            """
            SELECT COUNT(*) AS cnt,
                   ARRAY_AGG(DISTINCT entity_name ORDER BY entity_name) AS entities
            FROM public.document_chunks
            WHERE COALESCE((metadata->>'is_active')::boolean, true) = true
            """,
            (),
        )
        if not rows:
            return 0, []
        row = rows[0]
        return int(row["cnt"] or 0), list(row["entities"] or [])


def build_vector_store(settings: Settings) -> VectorStore:
    """Instantiate MockVectorStore, PostgresVectorStore, or SupabaseVectorStore from settings."""
    if settings.use_mock_db:
        return MockVectorStore()
    if settings.postgres_uri:
        return PostgresVectorStore(settings.postgres_uri)
    if settings.supabase_url and settings.supabase_key:
        return SupabaseVectorStore(
            supabase_url=settings.supabase_url,
            supabase_key=settings.supabase_key,
        )
    raise ValueError(
        "Either POSTGRES_URI or (SUPABASE_URL and SUPABASE_KEY) must be set when USE_MOCK_DB=false. "
        "Set USE_MOCK_DB=true for in-memory testing."
    )
