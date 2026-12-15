# SwiftPay — Technical & Commercial Specification

- **Document ID:** `doc-swiftpay-v1`
- **Product Name:** SwiftPay
- **Product Suite:** Liquidity Management Suite
- **Document Version:** v1.0
- **Status:** Active

## 1. Executive Overview & Key Value Proposition

SwiftPay is the real-time treasury disbursement and liquidity mobilization engine within the **Liquidity Management Suite**. Engineered for complex enterprise cash operations, SwiftPay unifies high-value instant bank rails, commercial card funding, and automated multi-entity liquidity sweeps into a single programmable control plane.

SwiftPay's core value proposition is **eliminating idle trapped cash** across regional subsidiaries. By executing `T+0` real-time transfers and instant card-rail disbursements across major financial centers, corporate treasurers gain real-time intraday cash visibility and reduce reliance on expensive short-term credit lines.

## 2. Core Capabilities & Technical Architecture

SwiftPay provides enterprise **REST APIs** (`/v2/transfers`, `/v2/liquidity-sweeps`, `/v2/reversals`) secured via OAuth 2.0, mTLS certificates, and cryptographic payload signing. Every state change—including intraday sweep execution, bank rail acknowledgment, FX lock, and partial reversal—fires deterministic **Webhook events** compliant with ISO 20022 status codes.

In addition to real-time bank clearing, SwiftPay connects to **Visa/Mastercard rails** (including Visa Direct and Mastercard Send commercial corridors) to fund corporate cards and settle supplier disbursements instantaneously. Commercial card funding transactions are protected by **3DS2** (`EMV 3DS 2.2` with Delegated Authentication support for enterprise treasury portals).

SwiftPay fully supports **automated partial refunds** and partial treasury reversals through `POST /v2/reversals`, enabling automated reconciliation when supplier invoices are short-paid or multi-entity funding orders are partially canceled.

| Capability | Support Status | Technical Specification |
| :--- | :--- | :--- |
| REST APIs | Supported | ISO 20022-mapped JSON REST API with mTLS |
| Webhook events | Supported | Real-time signed event stream + dead-letter queue |
| Visa/Mastercard rails | Supported | Commercial card rails + Visa Direct / MC Send |
| 3DS2 authentication | Supported | EMV 3DS 2.2 + enterprise Delegated Auth |
| Automated partial refunds | Supported | Programmatic partial reversal & ledger auto-match |
| Real-time processing | Supported | Continuous `T+0` instant liquidity movement |

## 3. Settlement & Processing Speed

SwiftPay delivers **real-time processing and instant settlement (`T+0`)** 24 hours a day across supported instant payment networks (FedNow/RTP in the US, SEPA Instant in the EU, and FAST/NPP in APAC). Intraday cash concentration sweeps complete within 12 seconds p95, giving treasury teams live consolidated balances without waiting for end-of-day batch windows.

| Rail / Flow | Processing Mode | Settlement Window | Cut-Off Constraints |
| :--- | :--- | :--- | :--- |
| Intercompany Liquidity Sweep | Real-Time | `T+0` (< 12 sec p95) | 24/7/365; no EOD cut-off |
| Card-Rail Commercial Disbursement | Real-Time | `T+0` (< 30 sec) | Per-rail ticket caps apply¹ |
| Automated Partial Reversal | Real-Time API | `T+0` intraday ledger | Supported on all settled card/instant rails |

## 4. Regional & Market Availability

SwiftPay operates across **US**, **EU**, and **APAC** liquidity hubs. UK and LATAM corridors are not active in `v1.0`.

| Region / Market | Availability | Settlement Currencies | Local Rail & Regulatory Notes |
| :--- | :--- | :--- | :--- |
| **US** | Supported | USD | FedNow, The Clearing House RTP, Visa Direct |
| **EU** | Supported | EUR | SEPA Instant Credit Transfer; PSD2 3DS2 compliant |
| **UK** | Not Supported | — | Pending FCA safeguarding migration² |
| **APAC** | Supported | SGD, AUD | Singapore FAST & Australia NPP instant clearing |
| **LATAM** | Not Supported | — | Not offered in v1.0 |

## 5. Target Client Segments & Commercial Packaging

SwiftPay is built primarily for **Large-cap Corporate Treasury Teams** managing high-frequency working capital across regional operating subsidiaries. Its secondary target segment is **Global Multi-Entity CFO Organizations** seeking automated intraday cash pooling, real-time ERP synchronization (SAP, Oracle NetSuite, Workday), and instant supplier settlement.

Commercial terms combine an enterprise platform license with tiered per-transfer fees ($0.35–$1.20 per instant sweep) and volume-discounted commercial card funding rates.

## 6. SLA, Rate Limits & Policy Footnotes

- **Uptime SLA:** 99.995% availability SLA with dual active-region failover and dedicated treasury TAM support.
- **API Rate Limits:** 1,500 requests/second per enterprise organization; batch sweep initiation endpoints support up to 10,000 instructions per asynchronous job.
- **Known Limitations & Footnotes:**
  1. Single-instruction real-time `T+0` limits depend on regional scheme ceilings (e.g., $1,000,000 for US RTP, EUR 100,000 for SEPA Instant); SwiftPay automatically splits larger sweeps into parallel instructions when `auto_split=true`.
  2. UK Faster Payments connectivity is paused in `v1.0` pending UK FCA safeguarding entity migration; UK liquidity must currently route via EU SEPA or VaultPay.
