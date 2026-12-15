# OmniSettle — Technical & Commercial Specification

- **Document ID:** `doc-omnisettle-v1`
- **Product Name:** OmniSettle
- **Product Suite:** Liquidity Management Suite
- **Document Version:** v1.0
- **Status:** Active

## 1. Executive Overview & Key Value Proposition

OmniSettle is a cross-border multi-currency clearing and atomic liquidity orchestration product in the **Liquidity Management Suite**. It enables international treasuries and payment platforms to net incoming card and bank inflows across Europe, the United Kingdom, and Asia-Pacific and settle obligations instantaneously in local currencies without maintaining idle prefunded nostro accounts in every corridor.

OmniSettle delivers three core benefits: atomic `T+0` multi-currency settlement, automated FX spread compression via live liquidity netting, and unified programmable post-settlement adjustments across borders.

## 2. Core Capabilities & Technical Architecture

OmniSettle provides high-throughput **REST APIs** (`/v2/fx-quotes`, `/v2/net-settlements`, `/v2/refunds`) secured with OAuth 2.0, mTLS, and strict idempotency enforcement. Every FX quote lock, cross-border net settlement, and adjustment triggers real-time **Webhook events** signed with Ed25519 signatures.

Card-funded cross-border inflows execute across **Visa/Mastercard rails** with dynamic multi-currency pricing and like-for-like settlement currencies (EUR, GBP, SGD, AUD, JPY). OmniSettle integrates **3DS2** authentication (`EMV 3-D Secure v2.2`) across all card-acceptance endpoints to comply with EEA, UK, and APAC risk frameworks.

OmniSettle also supports **automated partial refunds** via `POST /v2/refunds`, automatically calculating proportional FX adjustments and posting partial credit reversals to the original funding rail without manual back-office intervention.

| Capability | Support Status | Technical Specification |
| :--- | :--- | :--- |
| REST APIs | Supported | Multi-currency JSON REST API + Ed25519 auth |
| Webhook events | Supported | Real-time settlement & FX quote webhooks |
| Visa/Mastercard rails | Supported | Cross-border card rails + like-for-like settlement |
| 3DS2 authentication | Supported | EMV 3DS 2.2 cross-border risk scoring |
| Automated partial refunds | Supported | API-driven partial refunds with proportional FX |
| Real-time processing | Supported | Atomic `T+0` cross-border net settlement |

## 3. Settlement & Processing Speed

OmniSettle operates a **real-time processing and instant settlement (`T+0`)** engine across its supported EMEA and APAC corridors. Multi-currency netting executes continuously using locked 60-second FX quotes, settling net balances to local accounts within seconds (`T+0`) via SEPA Instant, UK Faster Payments, Singapore FAST, and Australia NPP.

| Rail / Flow | Processing Mode | Settlement Window | Cut-Off Constraints |
| :--- | :--- | :--- | :--- |
| Cross-Border Net Settlement | Real-Time Atomic | `T+0` (< 20 sec p95) | 24/7/365 across EUR/GBP/SGD/AUD |
| Card Inflow to Local Liquidity | Real-Time | `T+0` instant credit | Subject to 3DS2 approval |
| Automated Partial Refund | Real-Time API | `T+0` proportional FX | FX spread locked at refund time¹ |

## 4. Regional & Market Availability

OmniSettle is active across **EU**, **UK**, and **APAC**. Notably, **the US market is NOT supported** in `v1.0` due to state-by-state US money-transmitter licensing exclusions, and LATAM is also unavailable.

| Region / Market | Availability | Settlement Currencies | Local Rail & Regulatory Notes |
| :--- | :--- | :--- | :--- |
| **US** | **Not Supported** | — | Excluded due to US money-transmitter licensing² |
| **EU** | Supported | EUR | SEPA Instant; licensed EU EMI entity |
| **UK** | Supported | GBP | UK Faster Payments; FCA-authorized EMI |
| **APAC** | Supported | SGD, AUD, JPY | MAS & ASIC licensed cross-border settlement |
| **LATAM** | Not Supported | — | Not offered in v1.0 |

## 5. Target Client Segments & Commercial Packaging

OmniSettle's primary client segment is **Multinational Corporate Treasuries** operating regional hubs across EMEA and APAC that require instant cross-border liquidity rebalancing without prefunding local nostro accounts. Its secondary client segment includes **Cross-Border PSPs & Platform Marketplaces** needing instant multi-currency merchant payouts outside the Americas.

Pricing uses a blended FX-plus-settlement basis-point schedule (`8–15 bps` over mid-market spot depending on monthly cross-border volume) with zero fixed per-corridor setup fees.

## 6. SLA, Rate Limits & Policy Footnotes

- **Uptime SLA:** 99.99% availability SLA across EU, UK, and APAC processing clusters.
- **API Rate Limits:** 2,000 requests/second per tenant; FX quote streaming capped at 250 quotes/second.
- **Known Limitations & Footnotes:**
  1. Automated partial refunds settle at the live spot-locked FX rate at the time of refund initiation unless the merchant opts into a 24-hour guaranteed-rate add-on.
  2. **US Exclusion:** OmniSettle cannot onboard US-domiciled legal entities or settle into US domestic bank accounts (`USD` FedNow/ACH) in `v1.0` due to state-by-state US money-transmitter licensing exclusions. US-based corporations must contract through a qualifying EU, UK, or Singapore subsidiary.
