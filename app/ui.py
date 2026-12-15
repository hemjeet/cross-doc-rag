from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from typing import Any, Callable

import gradio as gr

from app.config import Settings, get_settings
from app.ingestion import ingest_directory
from app.llm import LLMClient, build_llm_client
from app.retrievers import VectorStore, build_vector_store
from app.router import decide_route
from app.synthesizer import run_global_map, stream_local

StateProvider = Callable[[], tuple[Settings, LLMClient, VectorStore]]

EXAMPLE_PROMPTS: list[dict[str, str]] = [
    {
        "display_text": "Local: QuickLink settlement & 3DS2",
        "text": "What is QuickLink's settlement window and does it support 3DS2?",
    },
    {
        "display_text": "Global Intersection: Common features",
        "text": "What are the common features across all payment products?",
    },
    {
        "display_text": "Global Discovery: Real-time & US market",
        "text": "Which products support real-time processing, and which products are offered in the US market?",
    },
    {
        "display_text": "Suite Summary: Liquidity Management",
        "text": "Summarize the key benefits of our Liquidity Management Suite.",
    },
    {
        "display_text": "Cross-Cutting: Client segments",
        "text": "What are the primary client segments across all our products?",
    },
]

PROFILE_HEADERS: list[str] = [
    "Product",
    "Suite",
    "Real-Time (T+0)",
    "Markets",
    "Client Segments",
    "Limitations",
]

CUSTOM_CSS = """
.chat-shell { max-width: 1400px; margin: 0 auto; }
"""


def build_gradio_blocks(get_state: StateProvider) -> gr.Blocks:
    """Create a persistent ChatGPT-style Gradio UI wired to the Hybrid RAG pipeline."""

    def add_user_message(
        query: str,
        history: list[dict[str, Any]] | None,
    ) -> tuple[str, list[dict[str, Any]]]:
        history = list(history or [])
        cleaned = (query or "").strip()
        if not cleaned:
            return "", history
        history.append({"role": "user", "content": cleaned})
        return "", history

    def select_example(
        evt: gr.SelectData,
        history: list[dict[str, Any]] | None,
    ) -> list[dict[str, Any]]:
        history = list(history or [])
        val = evt.value
        text = val.get("text", "") if isinstance(val, dict) else str(val or "")
        cleaned = text.strip()
        if cleaned:
            history.append({"role": "user", "content": cleaned})
        return history

    async def respond_to_last_user(
        history: list[dict[str, Any]] | None,
        k_local: int,
        k_per_entity: int,
    ) -> AsyncIterator[tuple[list[dict[str, Any]], dict[str, Any], str, list[list[str]]]]:
        history = list(history or [])
        if not history or history[-1].get("role") != "user":
            yield history, {}, "", []
            return

        raw_content = history[-1].get("content", "")
        if isinstance(raw_content, list):
            query = " ".join(
                part.get("text", "") if isinstance(part, dict) else str(part)
                for part in raw_content
            ).strip()
        else:
            query = str(raw_content).strip()

        if not query:
            yield history, {}, "", []
            return

        t0 = time.perf_counter()
        _, llm_client, vector_store = get_state()

        history.append({"role": "assistant", "content": "_Routing query…_"})
        yield history, {}, "_Routing…_", []

        route, query_embedding = await asyncio.gather(
            decide_route(query, llm_client),
            llm_client.embed_query(query),
        )
        route_info = route.model_dump()
        history[-1] = {"role": "assistant", "content": "_Retrieving relevant chunks…_"}
        yield history, route_info, "_Retrieving…_", []

        if route.mode == "local":
            chunks = await vector_store.retrieve_local(
                query_embedding=query_embedding,
                match_count=int(k_local),
                filter_entity=route.target_entity,
                filter_suite=route.target_suite,
                only_active=True,
            )
            retrieved_count = len(chunks)
            citations = list(dict.fromkeys(c.citation for c in chunks))
            citations_md = (
                "\n".join(f"- `{c}`" for c in citations)
                if citations
                else "_No citations returned._"
            )
            profiles_rows: list[list[str]] = []
            route_info["retrieved_chunks_count"] = retrieved_count
            history[-1] = {"role": "assistant", "content": ""}
            yield history, route_info, citations_md, profiles_rows

            accumulated = ""
            async for delta in stream_local(query, chunks, llm_client):
                accumulated += delta
                history[-1] = {"role": "assistant", "content": accumulated}
                yield history, route_info, citations_md, profiles_rows
        else:
            grouped_chunks = await vector_store.retrieve_global_per_entity(
                query_embedding=query_embedding,
                k_per_entity=int(k_per_entity),
                filter_suite=route.target_suite,
                only_active=True,
            )
            retrieved_count = sum(len(v) for v in grouped_chunks.values())
            route_info["retrieved_chunks_count"] = retrieved_count

            if not grouped_chunks:
                accumulated = "No matching active product documents were retrieved for synthesis."
                citations_md = "_No citations returned._"
                profiles_rows = []
                history[-1] = {"role": "assistant", "content": accumulated}
                yield history, route_info, citations_md, profiles_rows
            else:
                history[-1] = {
                    "role": "assistant",
                    "content": f"_Extracting `ProductProfile` schemas across {len(grouped_chunks)} products in parallel…_",
                }
                yield history, route_info, "_Mapping profiles…_", []

                profiles, citations, reduce_system_prompt, user_prompt = await run_global_map(
                    query=query,
                    route_plan=route,
                    grouped_chunks=grouped_chunks,
                    llm_client=llm_client,
                )
                profiles_rows = [
                    [
                        p.product_name,
                        p.suite,
                        "Yes" if p.supports_realtime else "No (Batch)",
                        ", ".join(p.supported_markets),
                        "; ".join(p.client_segments),
                        "; ".join(p.explicit_limitations) or "None",
                    ]
                    for p in profiles
                ]
                citations_md = (
                    "\n".join(f"- `{c}`" for c in citations)
                    if citations
                    else "_No citations returned._"
                )
                history[-1] = {"role": "assistant", "content": ""}
                yield history, route_info, citations_md, profiles_rows

                accumulated = ""
                async for delta in llm_client.stream_text(reduce_system_prompt, user_prompt):
                    accumulated += delta
                    history[-1] = {"role": "assistant", "content": accumulated}
                    yield history, route_info, citations_md, profiles_rows

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        route_info["latency_ms"] = elapsed_ms
        history[-1] = {
            "role": "assistant",
            "content": accumulated.strip(),
        }
        yield history, route_info, citations_md, profiles_rows

    def clear_chat() -> tuple[list[dict[str, Any]], str, dict[str, Any], str, list[list[str]]]:
        return [], "", {}, "_No query executed yet._", []

    async def refresh_status() -> dict[str, Any]:
        settings, _, vector_store = get_state()
        active_chunks, entities = await vector_store.stats()
        db_backend = (
            "mock"
            if settings.use_mock_db
            else ("postgres_pgvector" if settings.postgres_uri else "supabase_pgvector")
        )
        return {
            "status": "ok",
            "db_backend": db_backend,
            "llm_backend": "mock" if settings.use_mock_llm else f"openai:{settings.openai_chat_model}",
            "active_chunks": active_chunks,
            "indexed_entities": entities,
        }

    async def run_ingest(doc_version: str, replace_existing: bool) -> tuple[dict[str, Any], dict[str, Any]]:
        settings, llm_client, vector_store = get_state()
        res = await ingest_directory(
            docs_dir=settings.docs_dir,
            vector_store=vector_store,
            llm_client=llm_client,
            doc_version=(doc_version or "v1.0").strip(),
            replace_existing=bool(replace_existing),
        )
        status = await refresh_status()
        return res.model_dump(), status

    with gr.Blocks(
        title="Cross-Document & Local Hybrid RAG",
        analytics_enabled=False,
    ) as demo:
        with gr.Column(elem_classes=["chat-shell"]):
            gr.Markdown(
                "## Cross-Document & Local Hybrid RAG Assistant\n"
                "Ask follow-ups or switch between single-product lookups (**Local RAG**) and "
                "cross-document synthesis (**Global Map-Reduce RAG**) — full conversation history stays visible."
            )

            with gr.Tab("Chat"):
                with gr.Row():
                    with gr.Column(scale=7):
                        chatbot = gr.Chatbot(
                            label="Conversation",
                            layout="bubble",
                            height=520,
                            autoscroll=True,
                            buttons=["copy", "copy_all"],
                            placeholder=(
                                "### Ask anything across your 6 enterprise payment products\n"
                                "Pick a starter prompt below or type your own question."
                            ),
                            examples=EXAMPLE_PROMPTS,
                        )
                        with gr.Row():
                            query_input = gr.Textbox(
                                show_label=False,
                                placeholder="Message Cross-Doc RAG (press Enter to send)...",
                                lines=1,
                                max_lines=4,
                                autofocus=True,
                                scale=8,
                            )
                            send_btn = gr.Button("Send", variant="primary", scale=1, min_width=90)
                            clear_btn = gr.Button("New Chat", variant="secondary", scale=1, min_width=100)

                        with gr.Accordion("Retrieval Parameters", open=False):
                            with gr.Row():
                                k_local_slider = gr.Slider(
                                    minimum=1,
                                    maximum=15,
                                    value=6,
                                    step=1,
                                    label="Local Top-K Chunks (match_chunks_local)",
                                )
                                k_per_entity_slider = gr.Slider(
                                    minimum=1,
                                    maximum=5,
                                    value=2,
                                    step=1,
                                    label="Global K per Product (match_chunks_per_entity + summary)",
                                )

                    with gr.Column(scale=4):
                        route_output = gr.JSON(label="Last Turn: RoutePlan & Telemetry")
                        with gr.Accordion("Last Turn: Citations", open=True):
                            citations_output = gr.Markdown("_No query executed yet._")

                with gr.Accordion("Last Turn: Extracted ProductProfiles (Map Step)", open=True):
                    profiles_output = gr.Dataframe(
                        headers=PROFILE_HEADERS,
                        interactive=False,
                        wrap=True,
                    )

                send_btn.click(
                    fn=add_user_message,
                    inputs=[query_input, chatbot],
                    outputs=[query_input, chatbot],
                    queue=False,
                ).then(
                    fn=respond_to_last_user,
                    inputs=[chatbot, k_local_slider, k_per_entity_slider],
                    outputs=[chatbot, route_output, citations_output, profiles_output],
                )

                query_input.submit(
                    fn=add_user_message,
                    inputs=[query_input, chatbot],
                    outputs=[query_input, chatbot],
                    queue=False,
                ).then(
                    fn=respond_to_last_user,
                    inputs=[chatbot, k_local_slider, k_per_entity_slider],
                    outputs=[chatbot, route_output, citations_output, profiles_output],
                )

                chatbot.example_select(
                    fn=select_example,
                    inputs=[chatbot],
                    outputs=[chatbot],
                    queue=False,
                ).then(
                    fn=respond_to_last_user,
                    inputs=[chatbot, k_local_slider, k_per_entity_slider],
                    outputs=[chatbot, route_output, citations_output, profiles_output],
                )

                clear_btn.click(
                    fn=clear_chat,
                    inputs=[],
                    outputs=[chatbot, query_input, route_output, citations_output, profiles_output],
                    queue=False,
                )

            with gr.Tab("Knowledge Base & Ingestion"):
                gr.Markdown(
                    "Inspect active chunks in the vector store or re-run section-aware Markdown chunking "
                    "and embedding over `data/sample_docs/`."
                )
                with gr.Row():
                    refresh_btn = gr.Button("Refresh DB Status", variant="secondary")
                    doc_version_input = gr.Textbox(label="Document Version", value="v1.0")
                    replace_chk = gr.Checkbox(label="Replace Existing Version", value=True)
                    ingest_btn = gr.Button("Re-Ingest Sample Docs", variant="primary")

                with gr.Row():
                    status_json = gr.JSON(label="Vector Store Status")
                    ingest_json = gr.JSON(label="Last Ingestion Result")

                refresh_btn.click(fn=refresh_status, inputs=[], outputs=[status_json])
                ingest_btn.click(
                    fn=run_ingest,
                    inputs=[doc_version_input, replace_chk],
                    outputs=[ingest_json, status_json],
                )
                demo.load(fn=refresh_status, inputs=[], outputs=[status_json])

    return demo


def _standalone_state_factory() -> StateProvider:
    settings = get_settings()
    llm_client = build_llm_client(settings)
    vector_store = build_vector_store(settings)
    return lambda: (settings, llm_client, vector_store)


if __name__ == "__main__":
    blocks = build_gradio_blocks(_standalone_state_factory())
    blocks.launch(
        server_name="127.0.0.1",
        server_port=7860,
        theme=gr.themes.Soft(),
        css=CUSTOM_CSS,
    )
