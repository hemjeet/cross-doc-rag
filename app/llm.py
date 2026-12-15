from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
from collections import Counter
from collections.abc import AsyncIterator
from typing import Any, Protocol, TypeVar

from openai import AsyncOpenAI
from pydantic import BaseModel

from app.config import KNOWN_PRODUCTS, KNOWN_SUITES, Settings
from app.models import ProductProfile, RoutePlan

T = TypeVar("T", bound=BaseModel)


class LLMClient(Protocol):
    """Protocol for async embedding, structured parsing, and text generation."""

    async def embed_texts(self, texts: list[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...

    async def parse_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
    ) -> T: ...

    async def generate_text(self, system_prompt: str, user_prompt: str) -> str: ...

    def stream_text(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]: ...


class OpenAILLMClient:
    """Production OpenAI async client using text-embedding-3-small and structured outputs."""

    def __init__(
        self,
        api_key: str,
        chat_model: str = "gpt-4o-mini",
        embedding_model: str = "text-embedding-3-small",
    ) -> None:
        self._client = AsyncOpenAI(api_key=api_key)
        self._chat_model = chat_model
        self._embedding_model = embedding_model

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        response = await self._client.embeddings.create(
            model=self._embedding_model,
            input=texts,
        )
        return [item.embedding for item in response.data]

    async def embed_query(self, text: str) -> list[float]:
        vectors = await self.embed_texts([text])
        return vectors[0]

    async def parse_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
    ) -> T:
        completion = await self._client.beta.chat.completions.parse(
            model=self._chat_model,
            temperature=0.0,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            response_format=response_model,
        )
        parsed = completion.choices[0].message.parsed
        if parsed is None:
            raise ValueError(f"Model failed to parse structured response for {response_model.__name__}")
        return parsed

    async def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        completion = await self._client.chat.completions.create(
            model=self._chat_model,
            temperature=0.0,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        )
        return (completion.choices[0].message.content or "").strip()

    async def stream_text(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
        stream = await self._client.chat.completions.create(
            model=self._chat_model,
            temperature=0.0,
            stream=True,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        )
        async for chunk in stream:
            if chunk.choices:
                delta = chunk.choices[0].delta.content
                if delta:
                    yield delta


class MockLLMClient:
    """Deterministic offline LLM & embedding test double grounded strictly in supplied context."""

    def __init__(self, dimensions: int = 1536) -> None:
        self._dimensions = dimensions

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [self._hash_embed(text) for text in texts]

    async def embed_query(self, text: str) -> list[float]:
        return self._hash_embed(text)

    def _hash_embed(self, text: str) -> list[float]:
        vec = [0.0] * self._dimensions
        tokens = re.findall(r"[a-z0-9_+]+", text.lower())
        if not tokens:
            vec[0] = 1.0
            return vec

        grams = list(tokens) + [f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1)]
        for gram in grams:
            digest = hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "big") % self._dimensions
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign

        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    async def parse_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
    ) -> T:
        if response_model is RoutePlan:
            return self._mock_route_plan(user_prompt)  # type: ignore[return-value]
        if response_model is ProductProfile:
            return self._mock_product_profile(user_prompt)  # type: ignore[return-value]
        raise NotImplementedError(f"MockLLMClient does not implement {response_model.__name__}")

    async def generate_text(self, system_prompt: str, user_prompt: str) -> str:
        if "LOCAL_QA" in system_prompt:
            return self._mock_local_qa(user_prompt)
        if "GLOBAL_REDUCE:" in system_prompt:
            return self._mock_global_reduce(system_prompt, user_prompt)
        return "Grounded response generated from available context."

    async def stream_text(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
        full_text = await self.generate_text(system_prompt, user_prompt)
        for token in re.findall(r"\S+\s*|\n+", full_text):
            yield token
            await asyncio.sleep(0)

    def _mock_route_plan(self, user_prompt: str) -> RoutePlan:
        q = user_prompt.lower()
        matched_products = [p for p in KNOWN_PRODUCTS if p.lower() in q]
        matched_suite = next((s for s in KNOWN_SUITES if s.lower() in q), None)

        if matched_suite or ("suite" in q and ("benefit" in q or "summarize" in q or "summary" in q)):
            return RoutePlan(
                mode="global",
                global_subtype="suite_summary",
                target_entity=None,
                target_suite=matched_suite,
                reasoning="Mock LLM detected suite-level summary query.",
            )
        if any(kw in q for kw in ("segment", "segments", "pattern", "across all", "target audience")):
            if "feature" in q or "common" in q:
                return RoutePlan(
                    mode="global",
                    global_subtype="common_intersection",
                    target_entity=None,
                    target_suite=matched_suite,
                    reasoning="Mock LLM detected feature intersection across products.",
                )
            return RoutePlan(
                mode="global",
                global_subtype="cross_cutting_pattern",
                target_entity=None,
                target_suite=matched_suite,
                reasoning="Mock LLM detected cross-cutting segment/pattern query.",
            )
        if any(kw in q for kw in ("which products", "support real-time", "offered in", "market", "most common")):
            return RoutePlan(
                mode="global",
                global_subtype="filtered_discovery",
                target_entity=None,
                target_suite=matched_suite,
                reasoning="Mock LLM detected filtered product/market discovery query.",
            )
        if len(matched_products) == 1:
            return RoutePlan(
                mode="local",
                global_subtype=None,
                target_entity=matched_products[0],
                target_suite=None,
                reasoning=f"Mock LLM routed single-entity query to {matched_products[0]}.",
            )
        return RoutePlan(
            mode="global",
            global_subtype="common_intersection",
            target_entity=None,
            target_suite=matched_suite,
            reasoning="Mock LLM defaulted multi-entity query to global intersection.",
        )

    def _mock_product_profile(self, user_prompt: str) -> ProductProfile:
        """Extract a ProductProfile purely from the chunk text passed in user_prompt."""
        entity_match = re.search(r"Product:\s*(.+)", user_prompt)
        product_name = entity_match.group(1).strip() if entity_match else "Unknown"
        suite_match = re.search(r"Suite:\s*(.+)", user_prompt)
        suite = suite_match.group(1).strip() if suite_match else "Unknown Suite"

        citations = sorted(set(re.findall(r"\[[^\[\]]+\s-\s[^\[\]]+\]", user_prompt)))
        text_lower = user_prompt.lower()

        core_features: list[str] = []
        explicit_limitations: list[str] = []

        if "rest api" in text_lower:
            core_features.append("REST APIs")
        if "webhook" in text_lower:
            core_features.append("Webhook events")
        if "visa/mastercard" in text_lower:
            core_features.append("Visa/Mastercard rails")

        if "explicitly does **not** support `3ds2`" in text_lower or "3ds2 authentication | **not supported**" in text_lower or "`3ds2` (`emv 3-d secure v2`) is explicitly unsupported" in text_lower or "3ds2: not supported" in text_lower:
            explicit_limitations.append("3DS2 authentication is not supported")
        elif "3ds2" in text_lower:
            core_features.append("3DS2 authentication")

        if "does **not** support **automated partial refunds**" in text_lower or "automated partial refunds | not supported (manual-only)" in text_lower or "partial_refund_manual_required" in text_lower or "automated partial refunds: not supported" in text_lower:
            explicit_limitations.append("Automated partial refunds are not supported (manual-only)")
        elif "automated partial refund" in text_lower or "automated partial refunds" in text_lower:
            core_features.append("Automated partial refunds")

        supports_realtime = True
        if (
            "real-time processing | not supported (batch only)" in text_lower
            or "real-time processing | **not supported (batch only)**" in text_lower
            or "does **not** support real-time processing" in text_lower
            or "real-time processing: not supported" in text_lower
        ):
            supports_realtime = False
            if "t+2` to `t+3" in text_lower or "t+2 to t+3" in text_lower:
                processing_speed = "Batch clearing only (T+2 domestic / T+3 cross-currency)"
            else:
                processing_speed = "Batch clearing only (T+2 business days)"
            explicit_limitations.append(f"No real-time / T+0 settlement ({processing_speed})")
        else:
            processing_speed = "Real-time processing & instant settlement (T+0)"
            core_features.append("Real-time processing (T+0)")

        supported_markets: list[str] = []
        for region in ("US", "EU", "UK", "APAC", "LATAM"):
            table_supported = re.search(
                rf"\|\s*\*\*{region}\*\*\s*\|\s*Supported\b",
                user_prompt,
                re.IGNORECASE,
            )
            summary_supported = re.search(
                rf"Supported Markets:\s*[^\n]*\b{region}\b",
                user_prompt,
                re.IGNORECASE,
            )
            if table_supported or summary_supported:
                supported_markets.append(region)
            else:
                if re.search(rf"\|\s*\*\*{region}\*\*\s*\|\s*\*?\*?Not Supported", user_prompt, re.IGNORECASE):
                    explicit_limitations.append(f"{region} market is not supported")

        client_segments = self._extract_segments(user_prompt)
        key_benefits = self._extract_benefits(user_prompt)

        return ProductProfile(
            product_name=product_name,
            suite=suite,
            core_features=core_features,
            processing_speed=processing_speed,
            supports_realtime=supports_realtime,
            supported_markets=supported_markets,
            client_segments=client_segments,
            key_benefits=key_benefits,
            explicit_limitations=explicit_limitations,
            citations=citations,
        )

    def _extract_segments(self, text: str) -> list[str]:
        segments: list[str] = []
        summary_match = re.search(r"Client Segments:\s*(.+)", text)
        if summary_match:
            raw = summary_match.group(1)
            segments.extend([s.strip() for s in re.split(r"[;|,]", raw) if s.strip()])
        for bold in re.findall(r"\*\*([^*]{4,70})\*\*", text):
            lower = bold.lower()
            if any(
                kw in lower
                for kw in (
                    "saas",
                    "marketplace",
                    "e-commerce",
                    "retailer",
                    "treasury",
                    "treasuries",
                    "cfo",
                    "cash management",
                    "social commerce",
                    "psp",
                )
            ):
                if bold not in segments:
                    segments.append(bold)
        return segments

    def _extract_benefits(self, text: str) -> list[str]:
        benefits: list[str] = []
        summary_match = re.search(r"Key Benefits:\s*(.+)", text)
        if summary_match:
            benefits.extend([b.strip() for b in summary_match.group(1).split(";") if b.strip()])
        if not benefits:
            for line in text.splitlines():
                if "value proposition" in line.lower() or "delivers" in line.lower() or "eliminating" in line.lower():
                    cleaned = line.strip("- ").strip()
                    if len(cleaned) > 20:
                        benefits.append(cleaned[:220])
        return benefits[:4]

    def _mock_local_qa(self, user_prompt: str) -> str:
        chunks = re.findall(r"(\[[^\[\]]+\s-\s[^\[\]]+\])\n(.*?)(?=\n\[[^\[\]]+\s-\s[^\[\]]+\]\n|\Z)", user_prompt, re.S)
        if not chunks:
            return "Insufficient grounded context to answer the query."

        query_match = re.search(r"Question:\s*(.+)", user_prompt)
        question = (query_match.group(1) if query_match else user_prompt).lower()
        lines: list[str] = []

        for citation, body in chunks:
            body_lower = body.lower()
            if ("settlement" in question or "window" in question) and (
                "t+0" in body_lower or "t+2" in body_lower or "settlement" in body_lower
            ):
                for sent in re.split(r"(?<=[.!?])\s+", body.strip()):
                    if any(k in sent.lower() for k in ("t+0", "t+2", "t+3", "settlement", "real-time", "batch")):
                        lines.append(f"- {sent.strip()} {citation}")
                        break
            if "3ds2" in question and "3ds2" in body_lower:
                for sent in re.split(r"(?<=[.!?])\s+", body.strip()):
                    if "3ds2" in sent.lower():
                        lines.append(f"- {sent.strip()} {citation}")
                        break

        if not lines:
            for citation, body in chunks[:3]:
                snippet = body.strip().splitlines()[0][:240]
                lines.append(f"- {snippet} {citation}")

        return "\n".join(dict.fromkeys(lines))

    def _mock_global_reduce(self, system_prompt: str, user_prompt: str) -> str:
        profiles_match = re.search(r"PROFILES_JSON:\s*(\[.*\])", user_prompt, re.S)
        if not profiles_match:
            return "No product profiles available for global synthesis."
        raw_profiles: list[dict[str, Any]] = json.loads(profiles_match.group(1))
        profiles = [ProductProfile(**item) for item in raw_profiles]
        total = len(profiles)

        if "common_intersection" in system_prompt:
            return self._reduce_common_intersection(profiles, total)
        if "filtered_discovery" in system_prompt:
            return self._reduce_filtered_discovery(profiles, user_prompt)
        if "suite_summary" in system_prompt:
            return self._reduce_suite_summary(profiles)
        if "cross_cutting_pattern" in system_prompt:
            return self._reduce_cross_cutting_pattern(profiles)
        return "Completed global reduction."

    def _reduce_common_intersection(self, profiles: list[ProductProfile], total: int) -> str:
        feature_map: dict[str, list[ProductProfile]] = {}
        for p in profiles:
            for feat in p.core_features:
                feature_map.setdefault(feat, []).append(p)

        universal: list[str] = []
        majority: list[str] = []
        for feat, owners in sorted(feature_map.items(), key=lambda x: (-len(x[1]), x[0])):
            cites = ", ".join(p.citations[0] if p.citations else f"[{p.product_name}]" for p in owners)
            if len(owners) == total:
                universal.append(f"- **{feat}** ({total}/{total} products): supported across all products ({cites}).")
            else:
                missing = [p for p in profiles if p not in owners]
                exceptions = "; ".join(
                    f"{m.product_name} ({'; '.join(m.explicit_limitations) or 'unsupported'})"
                    for m in missing
                )
                majority.append(
                    f"- **{feat}** ({len(owners)}/{total} products): supported by {', '.join(p.product_name for p in owners)}; "
                    f"**Exceptions:** {exceptions} ({cites})."
                )

        parts = ["### Universal Features (100% / All Products)"]
        parts.extend(universal or ["- None found across 100% of products."])
        parts.append("\n### Majority / Near-Universal Features (With Exceptions)")
        parts.extend(majority or ["- None."])
        return "\n".join(parts)

    def _reduce_filtered_discovery(self, profiles: list[ProductProfile], user_prompt: str) -> str:
        rt_lines: list[str] = ["### Real-Time Processing (`T+0`) Evaluation"]
        rt_supported: list[str] = []
        for p in profiles:
            cite = p.citations[0] if p.citations else f"[{p.product_name}]"
            status = "Supported" if p.supports_realtime else "Not Supported"
            if p.supports_realtime:
                rt_supported.append(p.product_name)
            rt_lines.append(f"- **{p.product_name}**: **{status}** — {p.processing_speed} {cite}")
        rt_lines.append(
            f"**Summary:** {len(rt_supported)}/{len(profiles)} products support real-time processing: {', '.join(rt_supported)}."
        )

        market_counts: Counter[str] = Counter()
        market_products: dict[str, list[str]] = {}
        for p in profiles:
            for m in p.supported_markets:
                market_counts[m] += 1
                market_products.setdefault(m, []).append(p.product_name)

        us_lines = ["\n### Market Coverage & US Availability Evaluation"]
        us_supported: list[str] = []
        for p in profiles:
            cite = p.citations[0] if p.citations else f"[{p.product_name}]"
            has_us = "US" in p.supported_markets
            status = "Supported" if has_us else "Not Supported"
            if has_us:
                us_supported.append(p.product_name)
            us_lines.append(
                f"- **{p.product_name}**: US **{status}** (Markets: {', '.join(p.supported_markets)}) {cite}"
            )
        us_lines.append(
            f"**US Market Summary:** {len(us_supported)}/{len(profiles)} products offered in US: {', '.join(us_supported)}."
        )
        ranked_markets = ", ".join(f"{m} ({c}/{len(profiles)})" for m, c in market_counts.most_common())
        us_lines.append(f"**Market Frequency Ranking:** {ranked_markets}.")
        return "\n".join(rt_lines + us_lines)

    def _reduce_suite_summary(self, profiles: list[ProductProfile]) -> str:
        suites = sorted({p.suite for p in profiles})
        lines = [f"### Suite Summary: {', '.join(suites)} ({len(profiles)} Products)"]
        for p in profiles:
            cite = p.citations[0] if p.citations else f"[{p.product_name}]"
            benefits = "; ".join(p.key_benefits) if p.key_benefits else p.processing_speed
            lines.append(
                f"- **{p.product_name}** ({p.processing_speed}; Markets: {', '.join(p.supported_markets)}): {benefits} {cite}"
            )
        return "\n".join(lines)

    def _reduce_cross_cutting_pattern(self, profiles: list[ProductProfile]) -> str:
        canonical_map: dict[str, list[tuple[str, str]]] = {}
        for p in profiles:
            cite = p.citations[0] if p.citations else f"[{p.product_name}]"
            seen_for_product: set[str] = set()
            for raw_seg in p.client_segments:
                canon = _normalize_segment(raw_seg)
                if canon not in seen_for_product:
                    seen_for_product.add(canon)
                    canonical_map.setdefault(canon, []).append((p.product_name, f"{raw_seg} {cite}"))

        lines = ["### Normalized Client Segments Across Products"]
        for canon, entries in sorted(canonical_map.items(), key=lambda x: (-len(x[1]), x[0])):
            details = "; ".join(f"{prod} ({desc})" for prod, desc in entries)
            lines.append(f"- **{canon}** ({len(entries)}/{len(profiles)} products): {details}")
        return "\n".join(lines)


def _normalize_segment(raw: str) -> str:
    lower = raw.lower()
    if "treasury" in lower or "treasuries" in lower or "cfo" in lower or "cash management" in lower:
        return "Enterprise Treasury"
    if "saas" in lower:
        return "Mid-Market SaaS"
    if "smb" in lower or "small & medium" in lower or "e-commerce" in lower or "social commerce" in lower or "creator" in lower:
        return "SMB E-Commerce"
    if "marketplace" in lower or "psp" in lower:
        return "Marketplaces"
    return raw.strip()


def build_llm_client(settings: Settings) -> LLMClient:
    """Instantiate either MockLLMClient or OpenAILLMClient from settings."""
    if settings.use_mock_llm:
        return MockLLMClient(dimensions=settings.embedding_dimensions)
    if not settings.openai_api_key:
        raise ValueError(
            "OPENAI_API_KEY must be set when USE_MOCK_LLM=false. "
            "Set USE_MOCK_LLM=true for offline testing."
        )
    return OpenAILLMClient(
        api_key=settings.openai_api_key,
        chat_model=settings.openai_chat_model,
        embedding_model=settings.openai_embedding_model,
    )
