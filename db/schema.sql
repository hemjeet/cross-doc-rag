-- Supabase pgvector schema and RPC functions for Hybrid Local & Cross-Document Global RAG
-- Safe to run idempotently in the Supabase SQL Editor.

-- 1. Enable pgvector extension
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- 2. Main chunk storage table
CREATE TABLE IF NOT EXISTS public.document_chunks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    doc_id text NOT NULL,
    entity_name text NOT NULL,
    product_suite text NOT NULL,
    section_title text NOT NULL,
    chunk_index int NOT NULL,
    content text NOT NULL,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    embedding vector(1536) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- 3. Indexes for metadata filtering, per-entity grouping, and vector similarity
CREATE INDEX IF NOT EXISTS idx_document_chunks_entity_name
    ON public.document_chunks (entity_name);

CREATE INDEX IF NOT EXISTS idx_document_chunks_product_suite
    ON public.document_chunks (product_suite);

CREATE INDEX IF NOT EXISTS idx_document_chunks_doc_id
    ON public.document_chunks (doc_id);

CREATE INDEX IF NOT EXISTS idx_document_chunks_metadata_gin
    ON public.document_chunks USING gin (metadata);

CREATE INDEX IF NOT EXISTS idx_document_chunks_embedding_hnsw
    ON public.document_chunks USING hnsw (embedding vector_cosine_ops);

-- 4. RPC: Local metadata-filtered similarity search
CREATE OR REPLACE FUNCTION public.match_chunks_local(
    query_embedding vector(1536),
    match_count int DEFAULT 6,
    filter_entity text DEFAULT NULL,
    filter_suite text DEFAULT NULL,
    only_active boolean DEFAULT true
)
RETURNS TABLE (
    id uuid,
    doc_id text,
    entity_name text,
    product_suite text,
    section_title text,
    chunk_index int,
    content text,
    metadata jsonb,
    similarity float
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        dc.id,
        dc.doc_id,
        dc.entity_name,
        dc.product_suite,
        dc.section_title,
        dc.chunk_index,
        dc.content,
        dc.metadata,
        1 - (dc.embedding <=> query_embedding) AS similarity
    FROM public.document_chunks AS dc
    WHERE
        (filter_entity IS NULL OR LOWER(dc.entity_name) = LOWER(filter_entity))
        AND (filter_suite IS NULL OR LOWER(dc.product_suite) = LOWER(filter_suite))
        AND (
            NOT only_active
            OR COALESCE((dc.metadata->>'is_active')::boolean, true) = true
        )
    ORDER BY dc.embedding <=> query_embedding
    LIMIT GREATEST(match_count, 1);
$$;

-- 5. RPC: Global per-entity windowed similarity search (prevents single-doc crowding)
CREATE OR REPLACE FUNCTION public.match_chunks_per_entity(
    query_embedding vector(1536),
    k_per_entity int DEFAULT 2,
    filter_suite text DEFAULT NULL,
    only_active boolean DEFAULT true
)
RETURNS TABLE (
    id uuid,
    doc_id text,
    entity_name text,
    product_suite text,
    section_title text,
    chunk_index int,
    content text,
    metadata jsonb,
    similarity float
)
LANGUAGE sql
STABLE
AS $$
    WITH ranked_chunks AS (
        SELECT
            dc.id,
            dc.doc_id,
            dc.entity_name,
            dc.product_suite,
            dc.section_title,
            dc.chunk_index,
            dc.content,
            dc.metadata,
            1 - (dc.embedding <=> query_embedding) AS similarity,
            ROW_NUMBER() OVER (
                PARTITION BY dc.entity_name
                ORDER BY dc.embedding <=> query_embedding
            ) AS rn
        FROM public.document_chunks AS dc
        WHERE
            (filter_suite IS NULL OR LOWER(dc.product_suite) = LOWER(filter_suite))
            AND (
                NOT only_active
                OR COALESCE((dc.metadata->>'is_active')::boolean, true) = true
            )
    )
    SELECT
        rc.id,
        rc.doc_id,
        rc.entity_name,
        rc.product_suite,
        rc.section_title,
        rc.chunk_index,
        rc.content,
        rc.metadata,
        rc.similarity
    FROM ranked_chunks AS rc
    WHERE rc.rn <= GREATEST(k_per_entity, 1)
    ORDER BY rc.entity_name ASC, rc.similarity DESC;
$$;
