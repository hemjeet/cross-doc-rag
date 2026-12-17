from __future__ import annotations

import json
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

import gradio as gr
from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse, StreamingResponse

from app.config import Settings, get_settings
from app.ingestion import ingest_directory
from app.llm import LLMClient, build_llm_client
from app.models import (
    HealthResponse,
    IngestRequest,
    IngestResponse,
    QueryRequest,
    QueryResponse,
)
from app.retrievers import VectorStore, build_vector_store
from app.router import decide_route
from app.synthesizer import run_global_map, stream_local, synthesize_global, synthesize_local
from app.ui import CUSTOM_CSS, build_gradio_blocks


def create_app(custom_settings: Optional[Settings] = None) -> FastAPI:
    """Create and configure the FastAPI RAG application."""

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        settings = custom_settings or get_settings()
        application.state.settings = settings
        application.state.llm_client = build_llm_client(settings)
        application.state.vector_store = build_vector_store(settings)
        yield

    application = FastAPI(
        title="Cross-Document & Local Hybrid RAG",
        version="0.1.0",
        description=(
            "Dynamic Local vs. Cross-Document Global RAG backed by Supabase pgvector "
            "and schema-guided parallel Map-Reduce synthesis."
        ),
        lifespan=lifespan,
    )

    @application.get("/livez", include_in_schema=False)
    async def livez() -> dict[str, str]:
        return {"status": "alive"}

    @application.get("/health", response_model=HealthResponse)
    async def health(request: Request) -> HealthResponse:
        settings: Settings = request.app.state.settings
        vector_store: VectorStore = request.app.state.vector_store
        active_chunks, entities = await vector_store.stats()
        db_backend = (
            "mock"
            if settings.use_mock_db
            else ("postgres_pgvector" if settings.postgres_uri else "supabase_pgvector")
        )
        return HealthResponse(
            status="ok",
            db_backend=db_backend,
            llm_backend="mock" if settings.use_mock_llm else f"openai:{settings.openai_chat_model}",
            active_chunks=active_chunks,
            indexed_entities=entities,
        )

    @application.post("/ingest", response_model=IngestResponse)
    async def ingest(
        request: Request,
        payload: Optional[IngestRequest] = Body(default=None),
    ) -> IngestResponse:
        settings: Settings = request.app.state.settings
        llm_client: LLMClient = request.app.state.llm_client
        vector_store: VectorStore = request.app.state.vector_store

        req = payload or IngestRequest()
        docs_dir = Path(req.docs_dir) if req.docs_dir else settings.docs_dir
        if not docs_dir.exists():
            raise HTTPException(status_code=404, detail=f"Docs directory not found: {docs_dir}")

        return await ingest_directory(
            docs_dir=docs_dir,
            vector_store=vector_store,
            llm_client=llm_client,
            doc_version=req.doc_version,
            replace_existing=req.replace_existing,
        )

    @application.post("/query", response_model=QueryResponse)
    async def query_rag(request: Request, payload: QueryRequest) -> QueryResponse:
        llm_client: LLMClient = request.app.state.llm_client
        vector_store: VectorStore = request.app.state.vector_store

        route = await decide_route(payload.query, llm_client)
        query_embedding = await llm_client.embed_query(payload.query)

        if route.mode == "local":
            chunks = await vector_store.retrieve_local(
                query_embedding=query_embedding,
                match_count=payload.k_local,
                filter_entity=route.target_entity,
                filter_suite=route.target_suite,
                only_active=True,
            )
            answer, citations = await synthesize_local(payload.query, chunks, llm_client)
            return QueryResponse(
                query=payload.query,
                route=route,
                answer=answer,
                citations=citations,
                profiles=[],
                retrieved_chunks_count=len(chunks),
            )

        grouped_chunks = await vector_store.retrieve_global_per_entity(
            query_embedding=query_embedding,
            k_per_entity=payload.k_per_entity,
            filter_suite=route.target_suite,
            only_active=True,
        )
        answer, profiles, citations = await synthesize_global(
            query=payload.query,
            route_plan=route,
            grouped_chunks=grouped_chunks,
            llm_client=llm_client,
        )
        total_chunks = sum(len(items) for items in grouped_chunks.values())
        return QueryResponse(
            query=payload.query,
            route=route,
            answer=answer,
            citations=citations,
            profiles=profiles,
            retrieved_chunks_count=total_chunks,
        )

    @application.post("/query/stream")
    async def query_rag_stream(request: Request, payload: QueryRequest) -> StreamingResponse:
        """Stream route metadata, extracted profiles, and answer tokens as Server-Sent Events."""
        llm_client: LLMClient = request.app.state.llm_client
        vector_store: VectorStore = request.app.state.vector_store

        def _sse(event: str, data: dict) -> str:
            return f"event: {event}\ndata: {json.dumps(data)}\n\n"

        async def event_generator() -> AsyncIterator[str]:
            route = await decide_route(payload.query, llm_client)
            query_embedding = await llm_client.embed_query(payload.query)

            if route.mode == "local":
                chunks = await vector_store.retrieve_local(
                    query_embedding=query_embedding,
                    match_count=payload.k_local,
                    filter_entity=route.target_entity,
                    filter_suite=route.target_suite,
                    only_active=True,
                )
                citations = list(dict.fromkeys(c.citation for c in chunks))
                yield _sse(
                    "route",
                    {
                        "route": route.model_dump(),
                        "retrieved_chunks_count": len(chunks),
                        "citations": citations,
                    },
                )
                full_answer = []
                async for token in stream_local(payload.query, chunks, llm_client):
                    full_answer.append(token)
                    yield _sse("token", {"token": token})
                yield _sse("done", {"answer": "".join(full_answer).strip(), "citations": citations})
                return

            grouped_chunks = await vector_store.retrieve_global_per_entity(
                query_embedding=query_embedding,
                k_per_entity=payload.k_per_entity,
                filter_suite=route.target_suite,
                only_active=True,
            )
            total_chunks = sum(len(items) for items in grouped_chunks.values())
            yield _sse(
                "route",
                {
                    "route": route.model_dump(),
                    "retrieved_chunks_count": total_chunks,
                },
            )
            if not grouped_chunks:
                msg = "No matching active product documents were retrieved for synthesis."
                yield _sse("token", {"token": msg})
                yield _sse("done", {"answer": msg, "citations": []})
                return

            profiles, citations, reduce_system_prompt, user_prompt = await run_global_map(
                query=payload.query,
                route_plan=route,
                grouped_chunks=grouped_chunks,
                llm_client=llm_client,
            )
            yield _sse(
                "profiles",
                {
                    "profiles": [p.model_dump() for p in profiles],
                    "citations": citations,
                },
            )
            full_answer = []
            async for token in llm_client.stream_text(reduce_system_prompt, user_prompt):
                full_answer.append(token)
                yield _sse("token", {"token": token})
            yield _sse("done", {"answer": "".join(full_answer).strip(), "citations": citations})

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @application.get("/", include_in_schema=False)
    async def root_redirect() -> RedirectResponse:
        return RedirectResponse(url="/ui")

    def _get_app_state() -> tuple[Settings, LLMClient, VectorStore]:
        return (
            application.state.settings,
            application.state.llm_client,
            application.state.vector_store,
        )

    gradio_blocks = build_gradio_blocks(_get_app_state)
    gr.mount_gradio_app(
        application,
        gradio_blocks,
        path="/ui",
        theme=gr.themes.Soft(),
        css=CUSTOM_CSS,
    )

    return application


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
