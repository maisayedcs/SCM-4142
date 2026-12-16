"""Labelled end-to-end evidence against a running system.
Usage: python scripts/demo.py [baseUrl]   (needs the same JWT_SECRET as Service A)"""
import json
import sys
from pathlib import Path

import httpx
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect
from zeep import Client
from zeep.exceptions import Fault

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.auth import create_token  # noqa: E402

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
WS = BASE.replace("http", "ws", 1) + "/ws"


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


ADMIN, USER = bearer(create_token("admin")), bearer(create_token("user"))
BODY = {"resourceId": "4142-R1", "seats": 2, "customerName": "Demo User"}


def show(label, method, path, expected, **options):
    response = httpx.request(method, BASE + path, trust_env=False, **options)
    print(f"[{label}] {method} {path} -> {response.status_code} {response.text}")
    if response.status_code != expected:
        sys.exit(f"FAILED: expected {expected}")
    return response


show("API reset", "POST", "/admin/reset", 200, headers=ADMIN)

print("\n== Security ==")
show("missing token", "POST", "/bookings", 401, json=BODY)
show("invalid token", "POST", "/bookings", 401, json=BODY, headers=bearer("not.a.token"))
show("expired token", "POST", "/bookings", 401, json=BODY, headers=bearer(create_token("admin", ttl=-10)))
try:
    connect(WS, proxy=None)
    sys.exit("FAILED: WebSocket accepted without a token")
except InvalidStatus as error:
    print(f"[WebSocket without token] handshake -> {error.response.status_code}")

with connect(WS, additional_headers=USER, proxy=None) as socket:
    print("\n== WebSocket (one open connection) ==")
    socket.send(json.dumps({"action": "subscribe", "resourceId": "4142-R1"}))
    print(socket.recv(timeout=5))

    print("\n== REST CRUD ==")
    booking = show("create (valid user token)", "POST", "/bookings", 201, json=BODY, headers=USER).json()
    path = f"/bookings/{booking['id']}"
    print(socket.recv(timeout=5))
    show("get", "GET", path, 200, headers=USER)
    show("non-admin PUT", "PUT", path, 403, json=BODY, headers=USER)
    show("non-admin DELETE", "DELETE", path, 403, headers=USER)
    show("seat limit", "PUT", path, 422, json={**BODY, "seats": 4}, headers=ADMIN)
    show("admin update", "PUT", path, 200, json={**BODY, "seats": 3}, headers=ADMIN)
    print(socket.recv(timeout=5))

    print("\n== SOAP (reflects the REST booking) ==")
    http_client = Client(f"{BASE}/soap?wsdl")
    http_client.transport.session.trust_env = False
    print(http_client.service.GetAvailability(resourceId="4142-R1"))
    try:
        http_client.service.GetAvailability(resourceId="invalid")
        sys.exit("FAILED: expected a SOAP Fault")
    except Fault as error:
        print(f"SOAP Fault: {error.code}: {error.message}")

    print("\n== Cancellation ==")
    show("admin delete", "DELETE", path, 200, headers=ADMIN)
    print(socket.recv(timeout=5))
    show("duplicate release", "DELETE", path, 409, headers=ADMIN)

show("API reset", "POST", "/admin/reset", 200, headers=ADMIN)
print("\nDEMO PASSED")
