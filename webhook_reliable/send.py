"""Send a signed synthetic event to this lab (loopback only)."""
import argparse
import json
import os
import time
from urllib.error import HTTPError
from urllib.request import Request, ProxyHandler, HTTPRedirectHandler, build_opener
from .core import sign, DEMO_SECRET, MODES, TYPES, ID_PATTERN


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--id", default="delivery-demo-1")
    parser.add_argument("--mode", choices=sorted(MODES), default="transient")
    parser.add_argument("--event-type", choices=sorted(TYPES), default="order.created")
    args = parser.parse_args()
    if not ID_PATTERN.fullmatch(args.id) or not 1 <= args.port <= 65535:
        parser.error("Invalid event ID or port")
    timestamp = str(int(time.time()))
    body = json.dumps({"event_type": args.event_type, "mode": args.mode, "ref": "demo-order-1"}, sort_keys=True).encode()
    sig = sign(os.getenv("WEBHOOK_LAB_SECRET", DEMO_SECRET).encode(), args.id, timestamp, body)
    request = Request(f"http://127.0.0.1:{args.port}/webhooks", data=body, headers={
        "Content-Type": "application/json", "X-Webhook-Id": args.id,
        "X-Webhook-Timestamp": timestamp, "X-Webhook-Signature": sig,
    })
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=5) as response:
            print(response.status, response.read().decode())
    except HTTPError as exc:
        print(exc.code, exc.read().decode())
        raise SystemExit(1)


if __name__ == "__main__":
    main()
