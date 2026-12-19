# Security and risk model

This single-user synthetic lab is not suitable for public exposure or real secrets, events, customer data or production business operations. It binds only to 127.0.0.1, rejects non-local Host and cross-origin browser requests, limits JSON bodies to 4 KiB, accepts a fixed event schema, uses parameterized SQLite queries, and renders event details as text rather than raw HTML.

HMAC-SHA256 with constant-time comparison authenticates the exact raw body plus its ID and timestamp. Timestamps are checked against a ±5-minute freshness window. Replay with a valid signature and identical ID/body inside the window returns a duplicate result; a fresh signature with the same ID still cannot enqueue it twice. The body digest is byte-sensitive. Freshness depends on synchronized clocks. This is not a provider-specific verification protocol.

A known demonstration key is intentionally present in code. An optional environment value should be a lab-only key. Signing keys, raw body and headers are not written to the database. The dashboard demo and worker endpoints have no user authentication: local processes can call them. This is not an identity boundary.

| Risk | Lab mitigation | Remaining risk |
|---|---|---|
| Tampered messages | HMAC and signed timestamp/ID | Known default key unsuitable for any real information |
| Duplicate processing | Unique ID and transactional state/trace changes | Exactly-once external effects not addressed |
| Poisoned payloads | Bounded synthetic schema, parameterized SQL, text-only display | Schema cannot detect all sensitive content; submit only fake data |
| Permanent failure | Three attempts, terminal dead-letter state | Manual diagnosis; no authorized replay |
| Resource exhaustion | Body, batch and history capacity caps | No global thread cap or production rate limiter |
| Local data tampering | SQLite atomic transactions | Anyone with file access can modify lab data |
| Network exposure | Loopback only, loopback-only client | No TLS or multi-user auth |

No third-party security audit has been performed. Report issues privately to the repository owner without credentials or confidential information.
