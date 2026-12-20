"""Authenticated intake and transactional retry queue for synthetic events."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import hmac
import json
import re
import sqlite3
import time

DEMO_SECRET = "synthetic-lab-key-not-for-use"
MAX_BODY = 4096
MAX_EVENTS = 1000
MAX_ATTEMPTS = 3
WINDOW = 300
ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,64}")
REF_PATTERN = re.compile(r"demo-[A-Za-z0-9_-]{1,40}")
MODES = {"healthy", "transient", "permanent"}
TYPES = {"order.created", "invoice.paid", "ticket.opened"}


class LabError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def sign(secret, event_id, timestamp, body):
    """Versioned, unambiguous signature over id, timestamp and raw body."""
    signed = f"v1:{timestamp}:{event_id}:".encode("ascii") + body
    return "v1=" + hmac.new(secret, signed, hashlib.sha256).hexdigest()


def validate_event(body):
    try:
        event = json.loads(body)
    except (ValueError, RecursionError):
        raise LabError(400, "Invalid JSON event.")
    if not isinstance(event, dict) or set(event) != {"event_type", "mode", "ref"}:
        raise LabError(400, "Expected event_type, mode and ref fields only.")
    if not isinstance(event["event_type"], str) or event["event_type"] not in TYPES:
        raise LabError(400, "Unsupported synthetic event type.")
    if not isinstance(event["mode"], str) or event["mode"] not in MODES:
        raise LabError(400, "Invalid synthetic processing mode.")
    if not isinstance(event["ref"], str) or not REF_PATTERN.fullmatch(event["ref"]):
        raise LabError(400, "ref must be a synthetic demo-* reference.")
    return event


class Ledger:
    def __init__(self, path, secret, clock=time.time):
        if len(secret) < 16:
            raise ValueError("Use a synthetic secret at least 16 bytes long.")
        self.path = str(path)
        self.secret = secret
        self.clock = clock
        with self.connection() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS deliveries (
                id TEXT PRIMARY KEY, digest TEXT NOT NULL,
                event_type TEXT NOT NULL, mode TEXT NOT NULL, ref TEXT NOT NULL,
                created REAL NOT NULL, state TEXT NOT NULL CHECK(state IN ('queued','retry','processed','dead-letter')),
                attempts INTEGER NOT NULL DEFAULT 0, next_attempt REAL, updated REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS attempts (
                delivery_id TEXT NOT NULL REFERENCES deliveries(id),
                number INTEGER NOT NULL, attempted_at REAL NOT NULL,
                result TEXT NOT NULL, PRIMARY KEY(delivery_id, number)
            );
            CREATE INDEX IF NOT EXISTS delivery_due ON deliveries(state, next_attempt);
            """)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    def intake(self, event_id, timestamp, signature, body):
        # Valide sintaxe e tamanho antes do HMAC; autentique antes de decodificar.
        if not isinstance(event_id, str) or not ID_PATTERN.fullmatch(event_id):
            raise LabError(400, "Missing or invalid X-Webhook-Id.")
        if not isinstance(timestamp, str) or not re.fullmatch(r"[0-9]{1,12}", timestamp):
            raise LabError(401, "Missing or invalid timestamp.")
        if not isinstance(signature, str) or not re.fullmatch(r"v1=[0-9a-f]{64}", signature):
            raise LabError(401, "Missing or invalid signature.")
        if not isinstance(body, bytes) or not 1 <= len(body) <= MAX_BODY:
            raise LabError(413, "Invalid body size.")
        now = self.clock()
        if abs(now - int(timestamp)) > WINDOW:
            raise LabError(401, "Timestamp outside freshness window.")
        if not hmac.compare_digest(signature, sign(self.secret, event_id, timestamp, body)):
            raise LabError(401, "Signature authentication failed.")
        event = validate_event(body)
        digest = hashlib.sha256(body).hexdigest()
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT * FROM deliveries WHERE id=?", (event_id,)).fetchone()
            if existing:
                if existing["digest"] != digest:
                    raise LabError(409, "Delivery ID has conflicting content.")
                return 200, {"id": event_id, "duplicate": True, "state": existing["state"]}
            if db.execute("SELECT COUNT(*) FROM deliveries").fetchone()[0] >= MAX_EVENTS:
                raise LabError(429, "Lab history capacity reached. Use a fresh local database.")
            db.execute("INSERT INTO deliveries VALUES (?,?,?,?,?,?,'queued',0,?,?)",
                       (event_id, digest, event["event_type"], event["mode"], event["ref"], now, now, now))
            return 202, {"id": event_id, "duplicate": False, "state": "queued"}

    def process_due(self):
        """Process at most 20 eligible deliveries with atomic local state changes.

        Handler outcomes are simulated, without real downstream side effects.
        BEGIN IMMEDIATE serializes concurrent process calls.
        """
        results = []
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            # O início da tentativa deve refletir a hora de aquisição da reserva.
            now = self.clock()
            rows = db.execute("""
                SELECT * FROM deliveries WHERE state IN ('queued','retry') AND next_attempt <= ?
                ORDER BY next_attempt, created, id LIMIT 20
            """, (now,)).fetchall()
            for row in rows:
                number = row["attempts"] + 1
                ok = row["mode"] == "healthy" or (row["mode"] == "transient" and number >= 2)
                state = "processed" if ok else ("dead-letter" if number >= MAX_ATTEMPTS else "retry")
                next_attempt = now + 2 ** (number - 1) if state == "retry" else None
                result = "success" if ok else "simulated_failure"
                db.execute("INSERT INTO attempts VALUES (?, ?, ?, ?)", (row["id"], number, now, result))
                db.execute("UPDATE deliveries SET state=?, attempts=?, next_attempt=?, updated=? WHERE id=?",
                           (state, number, next_attempt, now, row["id"]))
                results.append({"id": row["id"], "state": state, "attempt": number, "result": result})
        return results

    def list_events(self):
        with self.connection() as db:
            return [dict(row) for row in db.execute(
                "SELECT id,event_type,mode,ref,created,state,attempts,next_attempt,updated FROM deliveries ORDER BY created DESC, id LIMIT 100"
            )]

    def trace(self, event_id):
        with self.connection() as db:
            row = db.execute(
                "SELECT id,event_type,mode,ref,created,state,attempts,next_attempt,updated FROM deliveries WHERE id=?",
                (event_id,)
            ).fetchone()
            if not row:
                raise LabError(404, "Unknown delivery.")
            detail = dict(row)
            detail["trace"] = [
                dict(a) for a in db.execute("SELECT number,attempted_at,result FROM attempts WHERE delivery_id=? ORDER BY number", (event_id,))
            ]
            return detail

    def metrics(self):
        with self.connection() as db:
            counts = dict(db.execute("SELECT state,COUNT(*) FROM deliveries GROUP BY state"))
            return {state: counts.get(state, 0) for state in ("queued", "retry", "processed", "dead-letter")}
