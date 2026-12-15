# VaultPay — Technical & Commercial Specification

- **Document ID:** `doc-vaultpay-v1`
- **Product Name:** VaultPay
- **Product Suite:** Liquidity Management Suite
- **Document Version:** v1.0
- **Status:** Active

## 1. Executive Overview & Key Value Proposition

VaultPay is an institutional-grade cash pooling, automated sweep, and multi-bank reconciliation platform within the **Liquidity Management Suite**. Designed for regulated enterprises with strict treasury governance, VaultPay prioritizes auditability, dual-authorization approval workflows, and high-value clearing certainty over instant settlement speed.

By consolidating fragmented bank accounts and commercial card receivables into structured end-of-day netting cycles, VaultPay reduces cross-account wire fees, enforces deterministic cash-concentration policies, and produces regulator-ready GL audit trails.

## 2. Core Capabilities & Technical Architecture

VaultPay offers versioned **REST APIs** (`/v1/pools`, `/v1/sweeps`, `/v1/reconciliations`) authenticated via hardware-backed mTLS certificates and scoped RBAC tokens. Long-running sweep approvals, batch clearing confirmations, and exception alerts are broadcast through cryptographically signed **Webhook events**.

To support corporate procurement card receivables and treasury funding, VaultPay integrates with **Visa/Mastercard rails** and enforces **3DS2** authentication (`EMV 3-D Secure v2.2`) with token binding on all card-funded treasury top-ups.

VaultPay includes full **automated partial refunds** and partial clawback capabilities via API (`POST /v1/adjustments/partial-refund`), allowing treasury systems to programmatically return partial overpayments or rebalance intercompany cost allocations without manual intervention.

| Capability | Support Status | Technical Specification |
| :--- | :--- | :--- |
| REST APIs | Supported | JSON REST API + OpenAPI 3.1 schema + mTLS |
| Webhook events | Supported | Signed HMAC-SHA512 lifecycle & audit webhooks |
| Visa/Mastercard rails | Supported | Corporate card funding & commercial clearing |
| 3DS2 authentication | Supported | EMV 3DS 2.2 with corporate token binding |
| Automated partial refunds | Supported | API-driven partial clawbacks & GL auto-tagging |
| Real-time processing | **Not Supported (Batch Only)** | Daily EOD sweep batching; `T+2` to `T+3` settlement |

## 3. Settlement & Processing Speed

VaultPay is strictly a **batch-oriented `T+2` to `T+3` settlement platform** and does **not** support real-time processing or instant `T+0` settlement. Payment instructions and cash-pooling requests queued throughout the day are validated against treasury policy rules and executed in a single daily clearing batch at 18:00 local market cut-off. Domestic sweeps settle at `T+2` business days, while cross-currency treasury sweeps settle at `T+3`.

| Rail / Flow | Processing Mode | Settlement Window | Cut-Off Constraints |
| :--- | :--- | :--- | :--- |
| Domestic Cash Pool Sweep | Batch Clearing | `T+2` business days | 18:00 local bank cut-off¹ |
| Cross-Currency Sweep | Batch Clearing | `T+3` business days | 16:00 UTC FX netting cut-off¹ |
| Automated Partial Refund | Queued API -> Next Batch | `T+2` from refund batch | Included in next 18:00 batch run |

## 4. Regional & Market Availability

VaultPay supports **US**, **EU**, and **UK** treasury jurisdictions. APAC and LATAM are not supported in `v1.0`.

| Region / Market | Availability | Settlement Currencies | Local Rail & Regulatory Notes |
| :--- | :--- | :--- | :--- |
| **US** | Supported | USD | ACH batch & Fedwire EOD concentration |
| **EU** | Supported | EUR | SEPA Credit Transfer batch & TARGET2 sweeps |
| **UK** | Supported | GBP | BACS & CHAPS end-of-day treasury clearing |
| **APAC** | Not Supported | — | Deferred to future treasury roadmap |
| **LATAM** | Not Supported | — | Not offered in v1.0 |

## 5. Target Client Segments & Commercial Packaging

VaultPay primarily serves **Enterprise Treasury Departments** operating multi-bank cash concentration structures that require strict SOX-compliant approval chains and predictable `T+2`/`T+3` GL reconciliation. Its secondary client segment is **Institutional Cash Management Desks** (including asset managers and insurance treasuries) executing high-value scheduled liquidity sweeps.

Commercial packaging is structured around an annual enterprise platform subscription plus flat per-batch-file clearing fees, optimizing unit economics for large-ticket transfers ($100,000+ average sweep size).

## 6. SLA, Rate Limits & Policy Footnotes

- **Uptime SLA:** 99.99% API intake availability; 100% batch cut-off reliability SLA for instructions submitted at least 15 minutes prior to daily cut-off.
- **API Rate Limits:** 800 requests/second per tenant; bulk reconciliation report downloads limited to 20 concurrent streams.
- **Known Limitations & Footnotes:**
  1. Real-time `T+0` settlement is intentionally unsupported in VaultPay `v1.0` so that dual-control treasury approvals and AML sanctions screening complete before funds leave institutional accounts. Clients needing `T+0` liquidity should pair VaultPay with SwiftPay.
  2. Instructions submitted after the 18:00 local cut-off automatically roll into the next business day's `T+2` (or `T+3` cross-currency) batch.
