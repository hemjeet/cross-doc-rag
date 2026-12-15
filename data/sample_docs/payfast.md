# PayFast — Technical & Commercial Specification

- **Document ID:** `doc-payfast-v1`
- **Product Name:** PayFast
- **Product Suite:** Merchant Checkout Suite
- **Document Version:** v1.0
- **Status:** Active

## 1. Executive Overview & Key Value Proposition

PayFast is a high-throughput unified checkout and acquiring engine within the **Merchant Checkout Suite**, built for digital businesses that demand sub-second authorization, predictable conversion uplift, and immediate working-capital liquidity. Rather than stitching together separate gateway, risk, and payout vendors, PayFast consolidates card acceptance, intelligent network tokenization, and instant merchant settlement behind a single developer-first API surface.

PayFast's core commercial differentiation lies in pairing conversion-optimized checkout orchestration with true `T+0` real-time funds availability. Merchants eliminate two-to-three-day reserve delays while gaining granular programmatic control over authorization retries, partial captures, and automated post-purchase adjustments.

## 2. Core Capabilities & Technical Architecture

PayFast exposes versioned JSON **REST APIs** (`/v2/payments`, `/v2/captures`, `/v2/refunds`) authenticated via OAuth 2.0 client credentials and per-request `Idempotency-Key` headers. Asynchronous state transitions—covering authorization approval, capture completion, dispute notifications, and payout disbursements—are delivered over HMAC-SHA256-signed **Webhook events** with automatic exponential backoff retries for up to 72 hours.

Card acceptance runs natively on direct **Visa/Mastercard rails** with real-time network token provisioning and automated PAN lifecycle updates. To satisfy Strong Customer Authentication (SCA) mandates and reduce issuer false declines, PayFast includes native **3DS2** authentication (`EMV 3-D Secure v2.2.0`), supporting frictionless risk-based exemptions alongside device-fingerprinted challenge flows.

Post-transaction servicing supports **automated partial refunds** directly through the REST API (`POST /v2/refunds` with partial line-item or amount payloads) as well as rule-driven automated refund triggers for subscription prorations and split-shipment cancellations.

| Capability | Support Status | Technical Specification |
| :--- | :--- | :--- |
| REST APIs | Supported | JSON over HTTPS, TLS 1.3, idempotent mutations |
| Webhook events | Supported | Signed HMAC-SHA256 webhooks, <500ms p95 dispatch |
| Visa/Mastercard rails | Supported | Direct acquiring + network tokenization |
| 3DS2 authentication | Supported | EMV 3DS 2.2.0 frictionless & challenge flows |
| Automated partial refunds | Supported | Programmatic API + split-order proration |
| Real-time processing | Supported | Instant authorization & `T+0` settlement |

## 3. Settlement & Processing Speed

PayFast operates a continuous real-time clearing pipeline with **real-time processing and instant settlement (`T+0`)**. Approved transactions are authorized within 280ms p95 and netted into the merchant's available balance immediately upon capture. Merchants can trigger on-demand instant payouts 24/7/365 via RTP, FedNow, Faster Payments, or SEPA Instant, or configure scheduled end-of-day sweeps at zero extra API overhead.

| Rail / Flow | Authorization Latency (p95) | Settlement Window | Cut-Off Constraints |
| :--- | :--- | :--- | :--- |
| Card Authorization | 280 ms | Real-time (`T+0`) | None (24/7/365 continuous) |
| Instant Merchant Payout | < 15 sec | `T+0` instant settlement | Subject to regional instant-rail caps¹ |
| Automated Partial Refund | 420 ms | Same-day ledger credit | Within 180 days of original capture |

## 4. Regional & Market Availability

PayFast supports live commercial processing across **US**, **EU**, **UK**, and **LATAM** markets. APAC expansion is not available in the v1.0 release.

| Region / Market | Availability | Settlement Currencies | Local Rail & Regulatory Notes |
| :--- | :--- | :--- | :--- |
| **US** | Supported | USD | Direct domestic acquiring; FedNow & RTP instant payouts |
| **EU** | Supported | EUR | EEA passported acquiring; full PSD2 3DS2 SCA compliance |
| **UK** | Supported | GBP | UK FCA-authorized acquiring; Faster Payments `T+0` |
| **APAC** | Not Supported | — | Not offered in v1.0; planned for future release |
| **LATAM** | Supported | BRL, MXN | Available via licensed local acquiring partner² |

## 5. Target Client Segments & Commercial Packaging

PayFast is engineered primarily for **Mid-Market SaaS Platforms** (handling recurring upgrades, usage-based billing, and automated partial-refund prorations) and **Multi-Sided Online Marketplaces** requiring split settlement and instant seller payouts. As a secondary segment, PayFast serves **Scaling Direct-to-Consumer E-Commerce Merchants** seeking higher card authorization rates without building custom 3DS2 orchestration.

Commercial packaging uses transparent interchange-plus pricing (`IC++ + 18 bps + $0.10`) for Mid-Market SaaS and volume-tiered marketplace bundles, with zero monthly platform minimums above $250,000 monthly processed volume.

## 6. SLA, Rate Limits & Policy Footnotes

- **Uptime SLA:** 99.99% monthly API availability backed by active-active multi-region failover and 15% service credit tiers.
- **API Rate Limits:** 2,500 requests/second burst per merchant tenant; 500 concurrent webhook delivery workers.
- **Known Limitations & Footnotes:**
  1. Instant `T+0` payouts in the US and UK are capped at $1,000,000 per single RTP/Faster Payments instruction; amounts exceeding this cap automatically split into sequential instructions.
  2. LATAM coverage (`BRL` and `MXN`) requires merchant-of-record onboarding with PayFast's designated local acquiring partner and incurs a 4-hour FX lock window before `T+0` local disbursement.
  3. APAC domestic acquiring is explicitly unsupported in `v1.0`.
