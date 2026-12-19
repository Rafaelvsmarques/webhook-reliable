# Webhook Reliable

**Laboratório de entrega confiável de eventos / Reliable webhook delivery lab**

Local, dependency-free Python + SQLite portfolio MVP for synthetic webhook intake, signature verification, idempotency, retry scheduling and dead-letter handling. It processes simulated handler outcomes; it does not connect to business systems.

## Run / Executar

Requirements: Python 3.10+; no additional packages, accounts or services.

```bash
python -m webhook_reliable --port 8090
```

Open [http://127.0.0.1:8090](http://127.0.0.1:8090). Windows users may substitute `py` for `python`. A local SQLite file `webhook-lab.db` is created. To isolate an exercise, use `--db exercise.db`. Stop with Ctrl+C.

### Dashboard exercise / Exercício pelo painel

1. Select a synthetic event and simulated handler outcome.
2. Select **Sign and enqueue event**. The event is signed server-side and passed through the same verification/storage logic used by the receiver.
3. Select **Process due events** to process the queue. The transient example fails once and becomes eligible again after one second. A persistent failure waits another two seconds before the third (final) attempt, then moves to dead-letter.
4. Inspect the delivery to see its attempt history. Refresh and process again only when an event is due.

The worker is deliberately manual: no scheduler daemon. Each click processes at most 20 eligible records and never retries terminal deliveries automatically. State and traces survive normal server restarts.

### Real signed HTTP exercise / Envio HTTP assinado

Start the server above and run this in another terminal from the repository:

```bash
python -m webhook_reliable.send --id exercise-001 --mode transient
```

Run the same command again: the first request receives HTTP 202, the duplicate receives HTTP 200 without inserting or processing a second delivery. Change `--mode` while reusing the same ID: the authenticated but conflicting body receives HTTP 409. Use a new ID for another event. The sender makes a real loopback HTTP POST.

The default is a known, synthetic demonstration signing key. To practice using a more private lab key, set the same lab-only value in both shells via the `WEBHOOK_LAB_SECRET` environment variable (at least 16 bytes), before running either process. Do not use real or production credentials. Neither the signed headers nor raw request body is stored in SQLite.

## Português

### Problema empresarial

Sistemas de pedidos, faturamento e atendimento dependem de webhooks. Entregas repetidas, falhas transitórias e ausência de controle de identidade podem causar processamento duplicado ou perda de tarefas. O objetivo deste laboratório é praticar recepção autenticada, confirmação de recebimento antes do processamento, reprocessamento controlado e rastreabilidade.

### Implementado

- Receptor REST com assinatura HMAC-SHA256 e janela de frescor de 5 minutos.
- Idempotência pelo ID de entrega, comparação de hash do corpo e rejeição de conflitos.
- Fila SQLite persistente, processamento transacional e concorrência serializada.
- Três resultados de handler sintético: saudável, temporariamente indisponível e falha persistente.
- Retentativas agendadas (1s e 2s), máximo de três tentativas, estado dead-letter inspecionável.
- Painel responsivo e cliente de envio HTTP assinado por linha de comando.
- Testes automatizados sem Internet.

Não se trata de uma plataforma distribuída nem integração de produção. O handler só simula alterações locais e não há integração com sistemas externos.

## English

Webhook consumers need to distinguish duplicate deliveries from conflicting payloads, avoid repeating side effects, recover transient failures, and safely quarantine terminal failures. This project demonstrates those concerns using local authenticated intake, SQLite transactions, bounded retry scheduling and auditable attempt traces.

The receiver accepts a strict set of synthetic events, verifies signatures before JSON parsing, enqueues accepted delivery IDs, and uses an atomic synthetic worker to process due items. It intentionally excludes integrations, secret management, high-availability messaging and actual downstream effects.

## API contract

| Method | Route | Description |
|---|---|---|
| GET | /health | Process health |
| POST | /webhooks | Receive signed event |
| POST | /api/demo | Generate and enqueue a signed synthetic event |
| POST | /api/process | Process up to 20 eligible events; body empty JSON object |
| GET | /api/events | Latest 100 deliveries |
| GET | /api/events/{id} | Delivery and its attempt trace |
| GET | /api/metrics | Counts by state across the local database |

Signed POST requires Content-Type: application/json, X-Webhook-Id (1–64 letters/digits/underscore/hyphen), X-Webhook-Timestamp (Unix seconds), and X-Webhook-Signature. Signature format: v1= followed by lowercase hexadecimal HMAC-SHA256 over ASCII v1:<timestamp>:<id>: plus the **exact raw body bytes**. This is a custom lab protocol, not a standard provider signing scheme.

A valid example body:

```json
{"event_type":"order.created","mode":"transient","ref":"demo-order-1"}
```

Allowed event types: order.created, invoice.paid, ticket.opened. Modes: healthy, transient, permanent. The ref is a synthetic demo-prefixed identifier. Responses: 202 accepted, 200 duplicate, 400 invalid event, 401 signature/freshness failure, 409 conflicting ID, 413 body limit, 429 database at lab capacity. HMAC authenticates the message but does not encrypt it.

## Architecture / Arquitetura

```mermaid
flowchart LR
    Client[Signed HTTP sender] --> Verify[HMAC and freshness check]
    Dashboard -->|Synthetic event| Verify
    Verify -->|Authenticated body and ID| Intake[Idempotent transactional intake]
    Intake --> Queue[(SQLite deliveries)]
    Dashboard -->|Manual process due| Worker
    Queue --> Worker[Transactional synthetic handler]
    Worker --> Queue
    Worker --> Trace[(Attempt trace)]
    Dashboard -->|Inspect| Trace
```

SQLite's unique delivery key plus an immediate write transaction prevents concurrent duplicate insertion and simulates atomic processing. The body digest compares exact bytes, not semantic JSON identity. A future real handler must guarantee operation-level idempotency or use a transactional outbox; this prototype cannot guarantee exactly-once effects on external systems.

### Test and verify

```bash
python -m unittest discover -v
```

Local validation: **17 automated tests passed** using genuine loopback HTTP, temporary SQLite transactions and concurrent test calls. See tests/test_webhook.py for reproducible cases. CI workflow is included; remote CI completion is not asserted. Browser rendering/E2E was not tested.

## Limits and next steps

- Local-only, synthetic data; strict 4 KiB body and 1,000 stored deliveries. Dashboard lists the latest 100 and all statuses are counted.
- Idempotency keys retained until the lab database is replaced. No automatic dead-letter replay or deletion controls.
- No real outbound delivery, isolated tenant identity, TLS, production-grade HTTP process, global worker resource limits, background scheduler, or high availability.
- Prioritize browser E2E, retention policy, automated scheduling, rate/worker limits, real secret rotation, and adapters tested against provider-specific signed fixtures. Extend with a transactional outbox and external idempotency only after reviewing side effects.
- Docker omitted to preserve the deliberately loopback-only local runtime; no paid services needed.

See [security](SECURITY.md), [AI usage](AI_USAGE.md) and [interview guide](INTERVIEW_GUIDE.md). MIT license.
