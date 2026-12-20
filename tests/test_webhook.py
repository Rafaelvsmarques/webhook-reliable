import json
import http.client
import socket
from contextlib import contextmanager
from unittest.mock import patch
from pathlib import Path
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from webhook_reliable.core import Ledger, LabError, sign
from webhook_reliable.server import LabServer

SECRET = b"test-synthetic-secret"
BODY = b'{"event_type":"order.created","mode":"transient","ref":"demo-order1"}'


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.now = 1000
        self.path = Path(self.temp.name) / "lab.db"
        self.ledger = Ledger(self.path, SECRET, clock=lambda: self.now)

    def intake(self, id="event1", body=BODY, timestamp=None, sig=None):
        timestamp = str(self.now) if timestamp is None else timestamp
        return self.ledger.intake(id, timestamp, sig or sign(SECRET, id, timestamp, body), body)

    def test_accept_and_duplicate(self):
        self.assertEqual(self.intake()[0], 202)
        status, result = self.intake()
        self.assertEqual(status, 200)
        self.assertTrue(result["duplicate"])
        self.assertEqual(self.ledger.metrics()["queued"], 1)

    def test_conflicting_id(self):
        self.intake()
        with self.assertRaises(LabError) as error:
            self.intake(body=BODY.replace(b"transient", b"healthy"))
        self.assertEqual(error.exception.status, 409)

    def test_invalid_signature(self):
        with self.assertRaises(LabError) as error:
            self.intake(sig="v1=" + "0"*64)
        self.assertEqual(error.exception.status, 401)
        self.assertEqual(self.ledger.list_events(), [])

    def test_freshness(self):
        for stale in ("699", "1301"):
            with self.subTest(stale=stale), self.assertRaises(LabError) as error:
                self.intake(timestamp=stale)
            self.assertEqual(error.exception.status, 401)

    def test_tampered_body(self):
        sig = sign(SECRET, "event1", "1000", BODY)
        with self.assertRaises(LabError) as error:
            self.intake(body=BODY.replace(b"transient", b"healthy"), sig=sig)
        self.assertEqual(error.exception.status, 401)

    def test_retries_and_recovery(self):
        self.intake()
        self.assertEqual(self.ledger.process_due()[0]["state"], "retry")
        self.assertEqual(self.ledger.process_due(), [])
        self.now += 1
        self.assertEqual(self.ledger.process_due()[0]["state"], "processed")
        self.assertEqual(self.ledger.trace("event1")["attempts"], 2)
        self.assertEqual(self.ledger.metrics()["processed"], 1)
        self.assertEqual(self.ledger.process_due(), [])

    def test_dead_letter_and_terminal_state(self):
        self.intake(body=BODY.replace(b"transient", b"permanent"))
        self.ledger.process_due()
        self.now += 1
        self.ledger.process_due()
        self.now += 1
        self.assertEqual(self.ledger.process_due(), [])
        self.now += 1
        self.assertEqual(self.ledger.process_due()[0]["state"], "dead-letter")
        self.assertEqual(len(self.ledger.trace("event1")["trace"]), 3)
        self.now += 100
        self.assertEqual(self.ledger.process_due(), [])

    def test_persistence(self):
        self.intake()
        self.ledger.process_due()
        self.now += 1
        another = Ledger(self.path, SECRET, clock=lambda: self.now)
        self.assertEqual(another.process_due()[0]["state"], "processed")
        self.assertEqual(len(another.trace("event1")["trace"]), 2)

    def test_strict_event_validation(self):
        for data in (b'[]', b'{"mode":"bad"}', BODY.replace(b"demo-order1", b"real-user"), BODY.replace(b"transient", b"unrecognized")):
            with self.subTest(data=data), self.assertRaises(LabError) as error:
                self.intake(body=data)
            self.assertEqual(error.exception.status, 400)

    def test_concurrent_duplicate_intake(self):
        with ThreadPoolExecutor(max_workers=4) as ex:
            statuses = list(ex.map(lambda _: self.intake()[0], range(8)))
        self.assertEqual(statuses.count(202), 1)
        self.assertEqual(statuses.count(200), 7)

    def test_concurrent_processing(self):
        self.intake(body=BODY.replace(b"transient", b"healthy"))
        with ThreadPoolExecutor(max_workers=4) as ex:
            results = list(ex.map(lambda _: self.ledger.process_due(), range(4)))
        self.assertEqual(sum(map(len, results)), 1)
        self.assertEqual(len(self.ledger.trace("event1")["trace"]), 1)

    def test_backoff_starts_after_acquiring_write_lock(self):
        self.intake()
        real_connection = self.ledger.connection

        @contextmanager
        def delayed_connection():
            with real_connection() as db:
                # Simula dois segundos de espera pelo bloqueio do SQLite.
                self.now += 2
                yield db

        with patch.object(self.ledger, "connection", delayed_connection):
            self.assertEqual(self.ledger.process_due()[0]["state"], "retry")
        detail = self.ledger.trace("event1")
        self.assertEqual(detail["trace"][0]["attempted_at"], 1002)
        self.assertEqual(detail["next_attempt"], 1003)
        self.assertEqual(self.ledger.process_due(), [])

    def test_batch_limit(self):
        for i in range(22):
            self.intake(id=f"id{i}")
        self.assertEqual(len(self.ledger.process_due()), 20)
        self.assertEqual(self.ledger.metrics()["queued"], 2)


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.ledger = Ledger(Path(self.temp.name) / "lab.db", SECRET, clock=lambda: 1000)
        self.server = LabServer(("127.0.0.1", 0), self.ledger)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def call(self, path, body=None, headers=None):
        headers = dict(headers or {})
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            with urlopen(Request(self.base + path, data=body, headers=headers), timeout=5) as response:
                return response.status, json.loads(response.read())
        except HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_http_intake_signature_and_duplicates(self):
        headers = {"X-Webhook-Id":"event1","X-Webhook-Timestamp":"1000","X-Webhook-Signature":sign(SECRET,"event1","1000",BODY)}
        self.assertEqual(self.call("/webhooks", BODY, headers)[0], 202)
        self.assertEqual(self.call("/webhooks", BODY, headers)[0], 200)
        self.assertEqual(self.call("/webhooks", BODY.replace(b"transient",b"healthy"),headers)[0], 401)
        self.assertEqual(self.call("/api/events")[1][0]["id"], "event1")

    def test_demo_process_and_detail(self):
        status, result = self.call("/api/demo", b'{"event_type":"ticket.opened","mode":"healthy"}')
        self.assertEqual(status, 202)
        self.assertEqual(self.call("/api/process", b'{}')[0], 200)
        status, detail = self.call("/api/events/" + result["id"])
        self.assertEqual((status, detail["state"], len(detail["trace"])), (200, "processed", 1))

    def test_truncated_request_body_does_not_intake_event(self):
        host = f"127.0.0.1:{self.server.server_port}"
        with socket.create_connection(("127.0.0.1", self.server.server_port), timeout=3) as client:
            headers = (f"POST /webhooks HTTP/1.0\r\nHost: {host}\r\n"
                       f"Content-Type: application/json\r\nContent-Length: {len(BODY) + 5}\r\n"
                       f"X-Webhook-Id: event1\r\nX-Webhook-Timestamp: 1000\r\n"
                       f"X-Webhook-Signature: {sign(SECRET, 'event1', '1000', BODY)}\r\n\r\n")
            client.sendall(headers.encode("ascii") + BODY)
            client.shutdown(socket.SHUT_WR)
            response = http.client.HTTPResponse(client)
            response.begin()
            try:
                self.assertEqual(response.status, 400)
            finally:
                response.close()
        self.assertEqual(self.ledger.metrics()["queued"], 0)

    def test_process_accepts_equivalent_empty_json_object(self):
        status, data = self.call("/api/process", b"{ \n }")
        self.assertEqual((status, data), (200, {"results": []}))
        self.assertEqual(self.call("/api/process", b"[]")[0], 400)

    def test_host_and_origin_validation(self):
        self.assertEqual(self.call("/health", headers={"Host":"unknown.invalid"})[0], 400)
        self.assertEqual(self.call("/api/process", b'{}', {"Origin":"https://other.invalid"})[0], 403)

    def test_size_limit(self):
        self.assertEqual(self.call("/webhooks", b"x"*4097)[0], 413)

    def test_dashboard(self):
        with urlopen(self.base, timeout=5) as response:
            self.assertEqual(response.status, 200)
            self.assertIn(b"Delivery operations", response.read())
        self.assertEqual(self.call("/health"), (200, {"status":"ok"}))


if __name__ == "__main__":
    unittest.main()
