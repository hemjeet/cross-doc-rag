# QuickLink — Technical & Commercial Specification

- **Document ID:** `doc-quicklink-v1`
- **Product Name:** QuickLink
- **Product Suite:** Merchant Checkout Suite
- **Document Version:** v1.0
- **Status:** Active

## 1. Executive Overview & Key Value Proposition

QuickLink is a lightweight, link-first checkout and instant payout product in the **Merchant Checkout Suite**, built for speed of integration and immediate cash flow. Merchants can generate hosted payment links or embed single-line checkout widgets in minutes without maintaining PCI-DSS Level 1 cardholder environments.

QuickLink optimizes for zero-friction mobile conversion and rapid merchant liquidity: funds settle in real time (`T+0`), enabling lean merchants to restock inventory and pay suppliers the same day a customer completes checkout.

## 2. Core Capabilities & Technical Architecture

QuickLink exposes streamlined **REST APIs** (`/v1/links`, `/v1/payments`, `/v1/refunds`) with bearer API keys and idempotency keys for safe mobile client retries. Every payment lifecycle event—link opened, payment authorized, instant settlement completed, or partial refund issued—triggers signed **Webhook events** delivered in JSON format.

All card transactions route directly over **Visa/Mastercard rails**, supporting one-tap digital wallet tokens and tokenized repeat buyer cards. QuickLink also includes full support for **automated partial refunds** via `POST /v1/refunds` as well as a one-click partial refund slider in the QuickLink Merchant Dashboard.

Crucially, QuickLink **explicitly does NOT support `3DS2` authentication** (`EMV 3-D Secure v2`). To maintain ultra-fast single-screen link checkout without external ACS iframe redirects, QuickLink relies on proprietary device-token risk scoring, CVV/AVS checks, and legacy 3DS1 fallback where required by non-EEA issuers. Consequently, QuickLink cannot be used in jurisdictions mandating 3DS2 Strong Customer Authentication.

| Capability | Support Status | Technical Specification |
| :--- | :--- | :--- |
| REST APIs | Supported | Developer-friendly JSON REST API + hosted link builder |
| Webhook events | Supported | HMAC-verified webhook notifications |
| Visa/Mastercard rails | Supported | Card-not-present acquiring + wallet tokenization |
| 3DS2 authentication | **Not Supported** | Explicitly unsupported; uses CVV/AVS + token risk checks¹ |
| Automated partial refunds | Supported | Full API & dashboard automated partial refund support |
| Real-time processing | Supported | Real-time authorization & `T+0` instant settlement |

## 3. Settlement & Processing Speed

QuickLink delivers **real-time processing and instant settlement (`T+0`)** by default for all verified merchants. Card authorizations complete in 310ms p95, and net proceeds are credited to the merchant's QuickLink balance within 15 minutes via continuous micro-batch instant ledgering, ready for `T+0` push-to-card (Visa Direct / Mastercard Send) or real-time bank rails.

| Rail / Flow | Processing Mode | Settlement Window | Cut-Off Constraints |
| :--- | :--- | :--- | :--- |
| Payment Link Checkout | Real-Time | `T+0` (15-min ledger credit) | Continuous 24/7 processing |
| Instant Bank / Push-to-Card | Real-Time | `T+0` (under 30 minutes) | $50,000 per instant transfer² |
| Automated Partial Refund | Real-Time API | Same-day debit from balance | Available immediately post-capture |

## 4. Regional & Market Availability

QuickLink is available exclusively in the **US** and **APAC** markets. EU, UK, and LATAM are unsupported in `v1.0` due to regulatory authentication and local acquiring constraints.

| Region / Market | Availability | Settlement Currencies | Local Rail & Regulatory Notes |
| :--- | :--- | :--- | :--- |
| **US** | Supported | USD | RTP, FedNow, and Visa Direct instant payouts |
| **EU** | Not Supported | — | Blocked due to PSD2 3DS2 SCA mandate¹ |
| **UK** | Not Supported | — | Blocked due to UK SCA 3DS2 mandate¹ |
| **APAC** | Supported | SGD, AUD, JPY | Singapore FAST, Australia NPP, Japan Zengin |
| **LATAM** | Not Supported | — | No local acquiring coverage in v1.0 |

## 5. Target Client Segments & Commercial Packaging

QuickLink is purpose-built for **Small & Medium Online Retailers (SMB E-Commerce)** that need plug-and-play checkout without dedicated engineering teams. Its secondary segment consists of **Social Commerce & Creator Storefronts** selling directly through messaging apps, QR codes, and bio links.

Commercial pricing is a simple blended rate (`2.7% + $0.25` in the US; `2.9% + local equivalent` in APAC) with zero setup fees, zero monthly minimums, and instant `T+0` settlement included at no extra surcharge.

## 6. SLA, Rate Limits & Policy Footnotes

- **Uptime SLA:** 99.95% monthly uptime guarantee for hosted payment links and REST API endpoints.
- **API Rate Limits:** 400 requests/second per merchant key; webhook retries up to 24 hours.
- **Known Limitations & Footnotes:**
  1. `3DS2` (`EMV 3-D Secure v2`) is explicitly unsupported in QuickLink `v1.0`. Because EEA/EU and UK regulations require 3DS2-capable Strong Customer Authentication for most card-not-present transactions, EU and UK merchants are ineligible for QuickLink.
  2. Instant `T+0` push-to-card payouts are capped at $50,000 per transfer; balances above $50,000 split automatically or route via same-day domestic rail.
