from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_DOCS_DIR, Settings
from app.ingestion import chunk_markdown_sections, ingest_directory
from app.llm import build_llm_client
from app.main import create_app
from app.retrievers import MockVectorStore, build_vector_store


def _make_test_settings() -> Settings:
    """Use live credentials if RUN_LIVE_RAG_TESTS=true; otherwise default to mock mode."""
    if os.getenv("RUN_LIVE_RAG_TESTS", "").lower() == "true":
        live = Settings(use_mock_llm=False)
        if live.openai_api_key:
            return live
    return Settings(
        use_mock_db=True,
        use_mock_llm=True,
    )


def test_section_chunker_preserves_markdown_tables() -> None:
    """Ensure Markdown tables are never split mid-row across chunks."""
    for md_path in sorted(DEFAULT_DOCS_DIR.glob("*.md")):
        raw = md_path.read_text(encoding="utf-8")
        chunks = chunk_markdown_sections(raw, max_chars=700)
        assert chunks, f"Expected non-empty chunks for {md_path.name}"

        for chunk in chunks:
            table_lines = [
                line.strip()
                for line in chunk.content.splitlines()
                if line.strip().startswith("|") and line.strip().endswith("|")
            ]
            if table_lines:
                # Every table chunk must retain its header separator row `| :--- |`
                assert any("---" in line for line in table_lines), (
                    f"Table split mid-table in {md_path.name}, section {chunk.section_title}"
                )


@pytest.mark.asyncio
async def test_idempotent_reingestion_and_per_entity_partitioning() -> None:
    """Verify idempotent re-ingestion, version deactivation, and per-entity window retrieval."""
    settings = Settings(use_mock_db=True, use_mock_llm=True)
    llm_client = build_llm_client(settings)
    store = MockVectorStore()

    first = await ingest_directory(DEFAULT_DOCS_DIR, store, llm_client, doc_version="v1.0")
    assert first.documents_processed == 6
    count_after_first, entities_first = await store.stats()
    assert len(entities_first) == 6

    # Re-ingest same version with replace_existing=True -> identical active chunk count
    second = await ingest_directory(DEFAULT_DOCS_DIR, store, llm_client, doc_version="v1.0", replace_existing=True)
    assert second.chunks_upserted == first.chunks_upserted
    count_after_second, _ = await store.stats()
    assert count_after_second == count_after_first

    # Ingest v2.0 -> v1.0 deactivated, active count stays consistent
    await ingest_directory(DEFAULT_DOCS_DIR, store, llm_client, doc_version="v2.0", replace_existing=True)
    count_after_v2, _ = await store.stats()
    assert count_after_v2 == count_after_first

    # Verify per-entity partitioning returns k_per_entity per product and respects suite filter
    q_vec = await llm_client.embed_query("real-time settlement and supported markets")
    all_grouped = await store.retrieve_global_per_entity(q_vec, k_per_entity=2)
    assert set(all_grouped.keys()) == {
        "PayFast",
        "SwiftPay",
        "NovaGate",
        "QuickLink",
        "VaultPay",
        "OmniSettle",
    }
    for entity, chunks in all_grouped.items():
        assert any(c.metadata.get("chunk_type") == "summary" for c in chunks), (
            f"Summary chunk missing for {entity}"
        )

    suite_grouped = await store.retrieve_global_per_entity(
        q_vec,
        k_per_entity=2,
        filter_suite="Liquidity Management Suite",
    )
    assert set(suite_grouped.keys()) == {"SwiftPay", "VaultPay", "OmniSettle"}


def test_e2e_rag_routing_and_synthesis() -> None:
    """End-to-end API evaluation covering local lookup + all 4 global synthesis patterns."""
    settings = _make_test_settings()
    app = create_app(settings)

    with TestClient(app) as client:
        # Liveness probe before ingest
        livez_resp = client.get("/livez")
        assert livez_resp.status_code == 200
        assert livez_resp.json() == {"status": "alive"}

        # Health before ingest
        health_pre = client.get("/health")
        assert health_pre.status_code == 200

        # Gradio UI mounted at /ui
        ui_resp = client.get("/ui/")
        assert ui_resp.status_code == 200

        # Ingest sample documents
        ingest_resp = client.post("/ingest", json={})
        assert ingest_resp.status_code == 200
        ingest_data = ingest_resp.json()
        assert ingest_data["documents_processed"] == 6
        assert len(ingest_data["entities"]) == 6

        # Health after ingest
        health_post = client.get("/health")
        assert health_post.status_code == 200
        assert health_post.json()["active_chunks"] > 0
        assert len(health_post.json()["indexed_entities"]) == 6

        # 1. Local Lookup
        q1 = client.post(
            "/query",
            json={"query": "What is QuickLink's settlement window and does it support 3DS2?"},
        )
        assert q1.status_code == 200
        d1 = q1.json()
        assert d1["route"]["mode"] == "local"
        assert d1["route"]["target_entity"] == "QuickLink"
        assert d1["route"]["global_subtype"] is None
        ans1 = d1["answer"].lower()
        assert "t+0" in ans1 or "real-time" in ans1
        assert "not support" in ans1 or "unsupported" in ans1
        assert "3ds2" in ans1
        assert any(c.startswith("[QuickLink - ") for c in d1["citations"])

        # 2. Global: common_intersection
        q2 = client.post(
            "/query",
            json={"query": "What are the common features across all payment products?"},
        )
        assert q2.status_code == 200
        d2 = q2.json()
        assert d2["route"]["mode"] == "global"
        assert d2["route"]["global_subtype"] == "common_intersection"
        assert len(d2["profiles"]) == 6
        ans2 = d2["answer"].lower()
        assert "rest api" in ans2
        assert "webhook" in ans2
        assert "visa/mastercard" in ans2
        assert "quicklink" in ans2  # 3DS2 exception
        assert "novagate" in ans2   # Automated partial refunds exception

        # 3. Global: filtered_discovery
        q3 = client.post(
            "/query",
            json={
                "query": "Which products support real-time processing, and which products are offered in the US market?"
            },
        )
        assert q3.status_code == 200
        d3 = q3.json()
        assert d3["route"]["mode"] == "global"
        assert d3["route"]["global_subtype"] == "filtered_discovery"
        assert len(d3["profiles"]) == 6
        rt_products = {p["product_name"] for p in d3["profiles"] if p["supports_realtime"]}
        assert rt_products == {"PayFast", "SwiftPay", "QuickLink", "OmniSettle"}
        us_products = {p["product_name"] for p in d3["profiles"] if "US" in p["supported_markets"]}
        assert us_products == {"PayFast", "SwiftPay", "NovaGate", "QuickLink", "VaultPay"}
        ans3 = d3["answer"].lower()
        assert "omnisettle" in ans3
        assert "not supported" in ans3

        # 4. Global: suite_summary
        q4 = client.post(
            "/query",
            json={"query": "Summarize the key benefits of our Liquidity Management Suite."},
        )
        assert q4.status_code == 200
        d4 = q4.json()
        assert d4["route"]["mode"] == "global"
        assert d4["route"]["global_subtype"] == "suite_summary"
        assert d4["route"]["target_suite"] == "Liquidity Management Suite"
        suite_entities = {p["product_name"] for p in d4["profiles"]}
        assert suite_entities == {"SwiftPay", "VaultPay", "OmniSettle"}
        ans4 = d4["answer"].lower()
        assert "swiftpay" in ans4 and "vaultpay" in ans4 and "omnisettle" in ans4

        # 5. Global: cross_cutting_pattern
        q5 = client.post(
            "/query",
            json={"query": "What are the primary client segments across all our products?"},
        )
        assert q5.status_code == 200
        d5 = q5.json()
        assert d5["route"]["mode"] == "global"
        assert d5["route"]["global_subtype"] == "cross_cutting_pattern"
        assert len(d5["profiles"]) == 6
        ans5 = d5["answer"].lower()
        assert "enterprise treasury" in ans5
        assert "mid-market saas" in ans5
        assert "smb e-commerce" in ans5
        assert "marketplaces" in ans5

        # 6. Local lookup for NovaGate automated partial refunds
        q6 = client.post(
            "/query",
            json={"query": "Does NovaGate support automated partial refunds?"},
        )
        assert q6.status_code == 200
        d6 = q6.json()
        assert d6["route"]["mode"] == "local"
        assert d6["route"]["target_entity"] == "NovaGate"
        assert "manual" in d6["answer"].lower() or "not" in d6["answer"].lower()
        assert any(c.startswith("[NovaGate - ") for c in d6["citations"])

        # 7. Global suite_summary for Merchant Checkout Suite
        q7 = client.post(
            "/query",
            json={"query": "Summarize the Merchant Checkout Suite benefits."},
        )
        assert q7.status_code == 200
        d7 = q7.json()
        assert d7["route"]["mode"] == "global"
        assert d7["route"]["global_subtype"] == "suite_summary"
        assert d7["route"]["target_suite"] == "Merchant Checkout Suite"
        assert {p["product_name"] for p in d7["profiles"]} == {
            "PayFast",
            "NovaGate",
            "QuickLink",
        }

        # 8. Streaming SSE endpoint (/query/stream) for Global query
        with client.stream(
            "POST",
            "/query/stream",
            json={"query": "What are the common features across all payment products?"},
        ) as stream_resp:
            assert stream_resp.status_code == 200
            body = "".join(stream_resp.iter_text())
        assert "event: route" in body
        assert "event: profiles" in body
        assert body.count("event: token") > 3
        assert "event: done" in body

        # 9. Streaming SSE endpoint (/query/stream) for Local query
        with client.stream(
            "POST",
            "/query/stream",
            json={"query": "What is QuickLink's settlement window and does it support 3DS2?"},
        ) as local_stream_resp:
            assert local_stream_resp.status_code == 200
            local_body = "".join(local_stream_resp.iter_text())
        assert "event: route" in local_body
        assert local_body.count("event: token") > 1
        assert "event: done" in local_body
