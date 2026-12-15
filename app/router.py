from __future__ import annotations

import re
from typing import Optional

from app.config import KNOWN_PRODUCTS, KNOWN_SUITES
from app.llm import LLMClient
from app.models import RoutePlan

ROUTER_SYSTEM_PROMPT = """You are a query router for an enterprise payments & treasury RAG system.
Known products: PayFast, SwiftPay, NovaGate, QuickLink, VaultPay, OmniSettle.
Known suites:
- Merchant Checkout Suite (PayFast, NovaGate, QuickLink)
- Liquidity Management Suite (SwiftPay, VaultPay, OmniSettle)

Route each query into a RoutePlan:
- mode = "local": Narrow lookup about a single specific product. Set target_entity to that exact product name, and global_subtype = null.
- mode = "global": Broad synthesis, comparison, counting, or suite summary across multiple products. Set target_entity = null and classify global_subtype as one of:
  1. "common_intersection": asking for common/shared/universal features across products.
  2. "filtered_discovery": asking which products support X, real-time processing, or market/region availability counts.
  3. "suite_summary": asking to summarize benefits/overview of a specific product suite (also set target_suite).
  4. "cross_cutting_pattern": asking for patterns, target client segments, or themes across all products.
"""

_MULTI_ENTITY_MARKERS = (
    "across all",
    "all products",
    "all payment products",
    "all our products",
    "common feature",
    "common features",
    "which products",
    "what products",
    "compare",
    "comparison",
    "most common",
    "suite",
    "every product",
    "client segments",
)


def _find_mentioned_products(query: str) -> list[str]:
    found: list[str] = []
    for product in KNOWN_PRODUCTS:
        if re.search(rf"\b{re.escape(product)}\b", query, re.IGNORECASE):
            found.append(product)
    return found


def _find_mentioned_suite(query: str) -> Optional[str]:
    q_lower = query.lower()
    for suite in KNOWN_SUITES:
        if suite.lower() in q_lower:
            return suite
    if "liquidity management" in q_lower:
        return "Liquidity Management Suite"
    if "merchant checkout" in q_lower:
        return "Merchant Checkout Suite"
    return None


def _normalize_plan(plan: RoutePlan) -> RoutePlan:
    """Enforce structural invariants on RoutePlan."""
    canonical_products = {p.lower(): p for p in KNOWN_PRODUCTS}
    canonical_suites = {s.lower(): s for s in KNOWN_SUITES}

    target_entity = (
        canonical_products.get(plan.target_entity.strip().lower())
        if plan.target_entity
        else None
    )
    target_suite = (
        canonical_suites.get(plan.target_suite.strip().lower())
        if plan.target_suite
        else None
    )

    if plan.mode == "local":
        if not target_entity:
            return RoutePlan(
                mode="global",
                global_subtype=plan.global_subtype or "filtered_discovery",
                target_entity=None,
                target_suite=target_suite,
                reasoning=plan.reasoning or "No single entity identified; escalated to global route.",
            )
        return RoutePlan(
            mode="local",
            global_subtype=None,
            target_entity=target_entity,
            target_suite=None,
            reasoning=plan.reasoning,
        )

    return RoutePlan(
        mode="global",
        global_subtype=plan.global_subtype or "common_intersection",
        target_entity=None,
        target_suite=target_suite,
        reasoning=plan.reasoning,
    )


async def decide_route(query: str, llm_client: LLMClient) -> RoutePlan:
    """Hybrid deterministic + LLM structured-output query router."""
    q_lower = query.lower()
    mentioned_products = _find_mentioned_products(query)
    mentioned_suite = _find_mentioned_suite(query)
    has_multi_marker = any(marker in q_lower for marker in _MULTI_ENTITY_MARKERS)

    # Fast deterministic path 1: unambiguous single-product lookup
    if len(mentioned_products) == 1 and not has_multi_marker and mentioned_suite is None:
        return RoutePlan(
            mode="local",
            global_subtype=None,
            target_entity=mentioned_products[0],
            target_suite=None,
            reasoning=f"Deterministic route: single product '{mentioned_products[0]}' lookup with no cross-document markers.",
        )

    # Fast deterministic path 2: explicit suite summary query
    if mentioned_suite and any(kw in q_lower for kw in ("summarize", "summary", "benefit", "benefits", "overview")):
        return RoutePlan(
            mode="global",
            global_subtype="suite_summary",
            target_entity=None,
            target_suite=mentioned_suite,
            reasoning=f"Deterministic route: suite-scoped summary for '{mentioned_suite}'.",
        )

    # Fallback: LLM Pydantic structured classification
    plan = await llm_client.parse_structured(
        system_prompt=ROUTER_SYSTEM_PROMPT,
        user_prompt=f"Classify this query:\n{query}",
        response_model=RoutePlan,
    )
    return _normalize_plan(plan)
