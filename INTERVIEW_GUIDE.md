# Learning and interview guide

This project is AI-assisted. Personally run the lab and modify the tests before presenting it as evidence of knowledge.

## Demonstration

- Send a signed event with the command-line tool, then repeat it. Explain the difference between HTTP 202 and 200 and why a duplicate response is not processing twice.
- Modify the mode but retain the ID. Explain how ID conflicts differ from HMAC verification failure.
- Use the transient and permanent options in the dashboard. Explain due timestamps and terminal state. Restart with the same database file and inspect old attempts.
- Read the Ledger code: explain how the transaction serializes writes, and identify why real external effects need a different strategy.

## Interview questions

1. **Why sign raw bytes?** Parsing and re-serializing JSON can change bytes and invalidate the expected signature.
2. **Why HMAC instead of a bare SHA-256 digest?** HMAC uses a shared signing key to authenticate message integrity; bare hashing alone does not authenticate origin.
3. **Why include ID and timestamp?** The signature binds identity and freshness to the body, so neither can be changed independently.
4. **What is idempotency?** Repeating the same operation does not add another effect. Here the delivery ID key prevents duplicate local queue insertion.
5. **What is dead-letter?** A terminal record of a delivery that exhausted retries, available for investigation rather than endless automatic processing.
6. **Does this guarantee exactly-once?** No; local processing and trace update share one database transaction, but a real external effect could occur before a crash or retry.
7. **How would it scale?** Provider-specific signatures, authenticated receiver, durable queue/outbox, monitoring, retention, concurrency budgets and idempotent downstream handlers.

## Exercises

- Write tests around the freshness window boundary and reject a signature generated for a different delivery ID.
- Extend the schema with a new fake event type and update both sender and UI.
- Add controlled manual dead-letter requeue only after defining identity, audit, authorization and retry semantics.
- Compare hypothetical at-least-once transport to this local atomic handling model. Document a real failure scenario involving an external downstream effect.

## Business case (hypothesis, not a client deployment)

A billing-to-support integration receives duplicate notifications during retries. A queue and trace could help technicians determine which event was accepted, what failed, and when processing is due. The lab tests the fundamentals, not actual billing behavior.

Potential audience: integration developers, support analysts, QA and automation trainees. Competing approaches include message brokers, webhook services and provider-specific integration tools. The lab is narrow and self-hosted; its value as a product needs user feedback and production architecture. No customers, revenue, scalability, or performance claims are made.

Suggested truthful profile text: "AI-assisted local webhook reliability lab with HMAC verification, SQLite-backed idempotency, scheduled retry and dead-letter simulation, tested using loopback HTTP and concurrent test cases."
