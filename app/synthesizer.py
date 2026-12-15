from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Optional

from app.llm import LLMClient
from app.models import GlobalSubtype, ProductProfile, RetrievedChunk, RoutePlan

LOCAL_QA_SYSTEM_PROMPT = """LOCAL_QA
You are a precise technical and commercial specification assistant.
Answer the user's question strictly using the provided retrieved chunks.
Rules:
1. Cite every factual claim inline using the exact [Product - Section] tag from the chunk header.
2. If a capability is explicitly unsupported or absent in the retrieved chunks, state that explicitly.
3. Never invent facts not present in the context."""

MAP_PROFILE_SYSTEM_PROMPT = """You extract a structured ProductProfile JSON object strictly from the provided product specification chunks.
Rules:
1. Extract only facts explicitly stated in the chunks.
2. Put every [Product - Section] citation you observed into `citations`.
3. Set `supports_realtime` to true ONLY if the product supports real-time processing or instant T+0 settlement; set false if it is batch-only (T+2/T+3).
4. Record explicit non-support (e.g., unsupported 3DS2, manual-only partial refunds, unsupported regions) in `explicit_limitations`."""

REDUCE_PROMPTS: dict[GlobalSubtype, str] = {
    "common_intersection": """GLOBAL_REDUCE:common_intersection
Synthesize the common capabilities across the extracted ProductProfile objects.
Rules:
1. Strictly distinguish 100% UNIVERSAL features (supported by N/N products) from MAJORITY / NEAR-UNIVERSAL features (e.g., 5/6 or 4/6 products).
2. For every majority feature, explicitly name the exception product(s) and their limitation.
3. Cite supporting products using [Product - Section] citations.""",
    "filtered_discovery": """GLOBAL_REDUCE:filtered_discovery
Evaluate the user's filtering or availability criteria across ALL provided ProductProfile objects.
Rules:
1. Explicitly evaluate EVERY product individually as Supported or Not Supported with its [Product - Section] citation before giving the summary list.
2. When markets/regions are queried, provide exact product counts per market (e.g., 5/6 in US) and clearly identify any excluded products and reasons.
3. Do not omit batch-only or excluded products from the evaluation table/list.""",
    "suite_summary": """GLOBAL_REDUCE:suite_summary
Synthesize a cohesive executive summary of the target product suite's unified value proposition and key benefits.
Rules:
1. Cover every product in the suite with per-product [Product - Section] citations.
2. Highlight complementary differences across the suite (e.g., real-time vs batch governance, regional coverage).
3. Ground every claim strictly in the provided ProductProfile objects.""",
    "cross_cutting_pattern": """GLOBAL_REDUCE:cross_cutting_pattern
Identify and aggregate cross-cutting patterns (such as target client segments) across all provided ProductProfile objects.
Rules:
1. Normalize synonymous labels (e.g., group 'Large-cap Corporate Treasury Teams', 'Enterprise Treasury Departments', and 'Multinational Corporate Treasuries' under 'Enterprise Treasury'; 'Mid-Market SaaS Platforms' and 'Mid-Size B2B SaaS Providers' under 'Mid-Market SaaS'; 'Small & Medium Online Retailers' and 'Scaling Direct-to-Consumer E-Commerce' under 'SMB E-Commerce'; 'Multi-Sided Online Marketplaces' and 'Platform Marketplaces' under 'Marketplaces').
2. Order normalized groups by frequency across products (e.g., 3/6 products).
3. Cite every contributing product and its original phrasing with [Product - Section] citations.""",
}


def _dedupe_citations(chunks: list[RetrievedChunk]) -> list[str]:
    return list(dict.fromkeys(chunk.citation for chunk in chunks))


def build_local_prompt(query: str, chunks: list[RetrievedChunk]) -> str:
    """Format retrieved chunks into the grounded local QA prompt."""
    context_blocks = [f"{chunk.citation}\n{chunk.content}" for chunk in chunks]
    return "Context:\n\n" + "\n\n---\n\n".join(context_blocks) + f"\n\nQuestion: {query}"


async def synthesize_local(
    query: str,
    chunks: list[RetrievedChunk],
    llm_client: LLMClient,
) -> tuple[str, list[str]]:
    """Answer a narrow single-entity lookup strictly from retrieved chunks."""
    if not chunks:
        return "No relevant active documentation chunks were found to answer this question.", []

    user_prompt = build_local_prompt(query, chunks)
    answer = await llm_client.generate_text(
        system_prompt=LOCAL_QA_SYSTEM_PROMPT,
        user_prompt=user_prompt,
    )
    return answer, _dedupe_citations(chunks)


async def stream_local(
    query: str,
    chunks: list[RetrievedChunk],
    llm_client: LLMClient,
) -> AsyncIterator[str]:
    """Stream local QA answer tokens from retrieved chunks."""
    if not chunks:
        yield "No relevant active documentation chunks were found to answer this question."
        return

    user_prompt = build_local_prompt(query, chunks)
    async for token in llm_client.stream_text(
        system_prompt=LOCAL_QA_SYSTEM_PROMPT,
        user_prompt=user_prompt,
    ):
        yield token


async def _extract_single_profile(
    entity_name: str,
    chunks: list[RetrievedChunk],
    llm_client: LLMClient,
) -> ProductProfile:
    """Map step: extract one ProductProfile from a single product's retrieved chunks."""
    suite = chunks[0].product_suite if chunks else "Unknown Suite"
    formatted_chunks = "\n\n".join(f"{c.citation}\n{c.content}" for c in chunks)
    user_prompt = (
        f"Product: {entity_name}\n"
        f"Suite: {suite}\n\n"
        f"Chunks:\n{formatted_chunks}"
    )
    profile = await llm_client.parse_structured(
        system_prompt=MAP_PROFILE_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        response_model=ProductProfile,
    )
    if not profile.citations:
        profile.citations = _dedupe_citations(chunks)
    return profile


async def run_global_map(
    query: str,
    route_plan: RoutePlan,
    grouped_chunks: dict[str, list[RetrievedChunk]],
    llm_client: LLMClient,
) -> tuple[list[ProductProfile], list[str], str, str]:
    """Run parallel Map extraction and build the subtype-tailored Reduce prompts."""
    map_tasks = [
        _extract_single_profile(entity_name, chunks, llm_client)
        for entity_name, chunks in grouped_chunks.items()
    ]
    profiles: list[ProductProfile] = await asyncio.gather(*map_tasks)

    subtype: GlobalSubtype = route_plan.global_subtype or "common_intersection"
    reduce_system_prompt = REDUCE_PROMPTS[subtype]
    profiles_json = json.dumps([p.model_dump() for p in profiles], indent=2)
    user_prompt = (
        f"User Query: {query}\n"
        f"Target Suite Scope: {route_plan.target_suite or 'All Products'}\n\n"
        f"PROFILES_JSON:\n{profiles_json}"
    )

    all_citations: list[str] = []
    for p in profiles:
        for c in p.citations:
            if c not in all_citations:
                all_citations.append(c)

    return profiles, all_citations, reduce_system_prompt, user_prompt


async def synthesize_global(
    query: str,
    route_plan: RoutePlan,
    grouped_chunks: dict[str, list[RetrievedChunk]],
    llm_client: LLMClient,
) -> tuple[str, list[ProductProfile], list[str]]:
    """Schema-guided parallel Map-Reduce cross-document synthesizer."""
    if not grouped_chunks:
        return "No matching active product documents were retrieved for synthesis.", [], []

    profiles, all_citations, reduce_system_prompt, user_prompt = await run_global_map(
        query=query,
        route_plan=route_plan,
        grouped_chunks=grouped_chunks,
        llm_client=llm_client,
    )
    answer = await llm_client.generate_text(
        system_prompt=reduce_system_prompt,
        user_prompt=user_prompt,
    )
    return answer, profiles, all_citations
