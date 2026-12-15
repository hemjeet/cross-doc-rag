# NovaGate — Technical & Commercial Specification

- **Document ID:** `doc-novagate-v1`
- **Product Name:** NovaGate
- **Product Suite:** Merchant Checkout Suite
- **Document Version:** v1.0
- **Status:** Active

## 1. Executive Overview & Key Value Proposition

NovaGate is an enterprise-grade gateway and batch-clearing platform in the **Merchant Checkout Suite**, designed for high-ticket digital software vendors and structured B2B commerce workflows that prioritize predictable cost structures, deep ERP reconciliation, and strict compliance controls over sub-second payout velocity.

By decoupling transaction capture from end-of-day clearing batches, NovaGate minimizes per-transaction interchange leakage and provides clean multi-line invoice matching for finance operations teams. Its architecture focuses on high-value card acceptance with disciplined risk review gates.

## 2. Core Capabilities & Technical Architecture

NovaGate provides strongly typed JSON **REST APIs** (`/v1/transactions`, `/v1/batches`, `/v1/invoices`) secured with mutual TLS (mTLS) and HMAC request signatures. All asynchronous lifecycle updates—such as batch settlement confirmation, chargeback intake, and manual adjustment approvals—are emitted via **Webhook events** to registered HTTPS endpoints.

Transaction processing executes over standard **Visa/Mastercard rails** with Level 2 and Level 3 commercial card data enrichment to qualify B2B merchants for lower commercial interchange tiers. NovaGate natively enforces **3DS2** authentication (`EMV 3-D Secure v2.2`) with configurable risk-threshold rules and issuer exemption flags.

Unlike real-time checkout gateways, NovaGate does **not** support **automated partial refunds** via API. Full transaction voids are permitted programmatically prior to the daily clearing cut-off, whereas any partial refund after capture is **manual-only**: finance operators must submit a structured adjustment request through the NovaGate Operations Portal, triggering a mandatory dual-control compliance review before clearing in the next settlement cycle.

| Capability | Support Status | Technical Specification |
| :--- | :--- | :--- |
| REST APIs | Supported | JSON REST API with mTLS + idempotency tokens |
| Webhook events | Supported | At-least-once webhook events with replay endpoint |
| Visa/Mastercard rails | Supported | Commercial Level 2/3 card clearing |
| 3DS2 authentication | Supported | EMV 3DS 2.2 with B2B exemption routing |
| Automated partial refunds | Not Supported (Manual-Only) | Operations Portal ticket + dual-control approval required |
| Real-time processing | Not Supported (Batch Only) | End-of-day batch clearing, `T+2` settlement |

## 3. Settlement & Processing Speed

NovaGate operates strictly on a **batch processing and `T+2` settlement model** and does **not** support real-time processing or instant `T+0` settlement. Authorized payments are held in an open authorization queue and swept into a single daily clearing batch at 22:00 UTC. Funds settle to the merchant's designated bank account two business days after batch close (`T+2`), excluding bank holidays.

| Rail / Flow | Processing Mode | Settlement Window | Cut-Off Constraints |
| :--- | :--- | :--- | :--- |
| Card Authorization & Capture | Batch Clearing | `T+2` business days | 22:00 UTC daily clearing cut-off |
| Merchant Payout | Scheduled ACH / Wire | `T+2` (no `T+0` instant) | Bank holidays shift payout to `T+3` |
| Partial Refund | Manual Portal Workflow | `T+3` to `T+4` total | Requires ops ticket approval before 17:00 UTC¹ |

## 4. Regional & Market Availability

In `v1.0`, NovaGate is commercially available only in the **US** and **LATAM** markets. Regional acquiring in EU, UK, and APAC was deprecated or remains unavailable in this release.

| Region / Market | Availability | Settlement Currencies | Local Rail & Regulatory Notes |
| :--- | :--- | :--- | :--- |
| **US** | Supported | USD | Domestic ACH & Fedwire clearing; Level 2/3 interchange |
| **EU** | Not Supported | — | EU onboarding deprecated in v1.0² |
| **UK** | Not Supported | — | UK onboarding deprecated in v1.0² |
| **APAC** | Not Supported | — | Not offered |
| **LATAM** | Supported | USD, MXN, BRL | Partner clearing bank integration³ |

## 5. Target Client Segments & Commercial Packaging

NovaGate primarily targets **Mid-Size B2B SaaS Providers** billing annual or multi-quarter enterprise contracts via commercial credit cards, where Level 2/3 data enrichment meaningfully lowers effective processing cost. Its secondary client segment is **Multi-Vendor Marketplaces** managing controlled vendor payouts with built-in finance review gates.

Pricing is structured as flat-rate commercial acquiring (`IC + 12 bps + $0.25`) with included Level 2/3 data enrichment and zero charge for batch ERP export files.

## 6. SLA, Rate Limits & Policy Footnotes

- **Uptime SLA:** 99.95% monthly gateway availability for authorization intake; batch settlement jobs run within a guaranteed 2-hour overnight window.
- **API Rate Limits:** 600 requests/second per merchant account; bulk batch status queries capped at 50 requests/minute.
- **Known Limitations & Footnotes:**
  1. Partial refunds cannot be automated via `POST /v1/refunds`; attempting a partial amount on a captured charge returns HTTP `422 PARTIAL_REFUND_MANUAL_REQUIRED`. Operators must log a manual portal request.
  2. Existing legacy EU/UK merchants were migrated off NovaGate prior to `v1.0`; new EU, UK, and APAC entity onboarding is disabled.
  3. LATAM settlement in BRL and MXN is routed through partner clearing banks and settles on `T+2` local business days subject to central bank FX reporting cut-offs.
