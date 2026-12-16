import json
import time

import grpc
import httpx
import pytest
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect
from zeep import Client
from zeep.exceptions import Fault

from conftest import auth
import capacity_pb2 as pb
import capacity_pb2_grpc as pb_grpc

R1, R2 = "4142-R1", "4142-R2"


def body(seats=2, resource=R1):
    return {"resourceId": resource, "seats": seats, "customerName": "Test User"}


def remaining(system, resource=R1):
    return Client(f"{system.url}/soap?wsdl").service.GetAvailability(resourceId=resource).remainingCapacity


def stub(system):
    return pb_grpc.CapacityServiceStub(grpc.insecure_channel(f"127.0.0.1:{system.grpc_port}"))


# ---------- REST ----------
def test_seed_data(system, api):
    assert [remaining(system, f"4142-R{i}") for i in (1, 2, 3)] == [4162, 4167, 4172]


def test_crud(system, api):
    created = api.post("/bookings", json=body(2))
    assert created.status_code == 201
    url = created.headers["Location"]
    assert created.json()["remainingCapacity"] == 4160
    assert api.get(url).json()["seats"] == 2
    updated = api.put(url, json=body(3))
    assert updated.status_code == 200 and updated.json()["remainingCapacity"] == 4159
    cancelled = api.delete(url)
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert remaining(system) == 4162


def test_move_booking_between_resources(system, api):
    url = api.post("/bookings", json=body(3)).headers["Location"]
    assert api.put(url, json=body(1, R2)).status_code == 200
    assert (remaining(system), remaining(system, R2)) == (4162, 4166)


# ---------- business rule and validation ----------
@pytest.mark.parametrize("seats,status", [(0, 422), (1, 201), (3, 201), (4, 422), (-1, 422),
                                          ("2", 422), (2.5, 422), (True, 422)])
def test_seat_limit_on_create(system, api, seats, status):
    assert api.post("/bookings", json=body(seats)).status_code == status
    assert remaining(system) == 4162 - (seats if status == 201 else 0)


def test_seat_limit_on_update_keeps_state(system, api):
    url = api.post("/bookings", json=body(2)).headers["Location"]
    before = api.get(url).json()
    assert api.put(url, json=body(4)).status_code == 422
    assert api.get(url).json() == before and remaining(system) == 4160


def test_bad_requests(system, api):
    assert api.post("/bookings", json={"seats": 1}).status_code == 422
    assert api.post("/bookings", json={**body(), "extra": 1}).status_code == 422
    assert api.post("/bookings", content=b"{bad").status_code == 422
    assert api.post("/bookings", json=body(1, "nope")).status_code == 404
    assert api.get("/bookings/nope").status_code == 404
    assert remaining(system) == 4162


# ---------- capacity and gRPC ----------
def test_insufficient_capacity_leaves_state_unchanged(system, api):
    url = api.post("/bookings", json=body(1)).headers["Location"]
    stub(system).Reserve(pb.ReservationRequest(reservation_id="filler", resource_id=R1, quantity=4160))
    assert api.post("/bookings", json=body(2)).status_code == 409
    assert api.put(url, json=body(3)).status_code == 409
    assert api.get(url).json()["seats"] == 1 and remaining(system) == 1
    assert api.post("/bookings", json=body(1)).status_code == 201  # exactly the last seat
    assert remaining(system) == 0


def test_duplicate_release_is_rejected(system, api):
    url = api.post("/bookings", json=body(2)).headers["Location"]
    assert api.delete(url).status_code == 200
    assert api.delete(url).status_code == 409
    assert api.put(url, json=body(1)).status_code == 409
    with pytest.raises(grpc.RpcError) as error:
        stub(system).Release(pb.ReleaseRequest(reservation_id=url.rsplit("/", 1)[1]))
    assert error.value.code() == grpc.StatusCode.FAILED_PRECONDITION
    assert remaining(system) == 4162


@pytest.mark.parametrize("quantity,resource,code", [
    (0, R1, grpc.StatusCode.INVALID_ARGUMENT), (-5, R1, grpc.StatusCode.INVALID_ARGUMENT),
    (1, "nope", grpc.StatusCode.NOT_FOUND), (5000, R1, grpc.StatusCode.RESOURCE_EXHAUSTED)])
def test_grpc_rejects_invalid_requests(system, api, quantity, resource, code):
    with pytest.raises(grpc.RpcError) as error:
        stub(system).Reserve(pb.ReservationRequest(reservation_id="x", resource_id=resource, quantity=quantity))
    assert error.value.code() == code
    assert remaining(system) == 4162


def test_grpc_failure_returns_503_and_keeps_state(system, api):
    url = api.post("/bookings", json=body(2)).headers["Location"]
    before = api.get(url).json()
    system.stop_b()
    try:
        assert api.post("/bookings", json=body(1)).status_code == 503
        assert api.put(url, json=body(3)).status_code == 503
        assert api.delete(url).status_code == 503
        assert api.get(url).json() == before
        with pytest.raises(Fault) as soap_fault:
            remaining(system)
        assert "unavailable" in soap_fault.value.message
    finally:
        system.start_b()  # in-memory data is re-seeded
        deadline = time.time() + 15  # Service A reconnects with a short backoff
        while api.post("/admin/reset").status_code != 200:
            assert time.time() < deadline, "Service A did not reconnect"
            time.sleep(0.2)


# ---------- SOAP ----------
def test_soap_reflects_rest_and_faults(system, api):
    api.post("/bookings", json=body(3))
    assert remaining(system) == 4159
    with pytest.raises(Fault) as error:
        remaining(system, "bad-id")
    assert error.value.code.endswith("Client")
    raw = httpx.post(f"{system.url}/soap", content=b"<not-soap/>")
    assert raw.status_code == 500 and "Fault" in raw.text


# ---------- WebSocket ----------
def read(socket):
    return json.loads(socket.recv(timeout=5))


def test_websocket_events_on_one_connection(system, api):
    with connect(system.ws_url, additional_headers=auth("user")) as socket:
        socket.send("not json")
        assert read(socket)["type"] == "error"
        socket.send(json.dumps({"action": "subscribe", "resourceId": "bad"}))
        assert read(socket)["type"] == "error"
        socket.send(json.dumps({"action": "subscribe", "resourceId": R1}))
        assert read(socket)["type"] == "ack"

        booking = api.post("/bookings", json=body(2)).json()
        event = read(socket)
        assert event == {"type": "event", "eventType": "booking.created", "transactionId": booking["id"],
                         "resourceId": R1, "remainingCapacity": 4160}
        api.put(f"/bookings/{booking['id']}", json=body(3))
        assert (read(socket)["eventType"]) == "booking.updated"
        api.delete(f"/bookings/{booking['id']}")
        event = read(socket)
        assert (event["eventType"], event["remainingCapacity"]) == ("booking.cancelled", 4162)

        api.post("/bookings", json=body(1, R2))  # not subscribed
        with pytest.raises(TimeoutError):
            socket.recv(timeout=0.5)


# ---------- security ----------
BAD_TOKENS = {
    "missing": {},
    "garbage": {"Authorization": "Bearer abc.def.ghi"},
    "signature": auth(key="another-secret-that-is-long-enough-123456"),
    "expired": auth(ttl=-10),
    "issuer": auth(issuer="someone-else"),
    "audience": auth(audience="other-api"),
}


@pytest.mark.parametrize("headers", BAD_TOKENS.values(), ids=BAD_TOKENS.keys())
def test_rejected_tokens(system, api, headers):
    assert httpx.post(f"{system.url}/bookings", json=body(), headers=headers).status_code == 401
    assert httpx.get(f"{system.url}/bookings/x", headers=headers).status_code == 401
    with pytest.raises(InvalidStatus) as error:
        connect(system.ws_url, additional_headers=headers)
    assert error.value.response.status_code == 401
    assert remaining(system) == 4162


def test_put_and_delete_require_admin(system, api):
    url = api.post("/bookings", json=body(2), headers=auth("user")).headers["Location"]
    assert api.get(url, headers=auth("user")).status_code == 200
    assert api.put(url, json=body(3), headers=auth("user")).status_code == 403
    assert api.delete(url, headers=auth("user")).status_code == 403
    assert api.post("/admin/reset", headers=auth("user")).status_code == 403
    assert api.get(url).json()["seats"] == 2 and remaining(system) == 4160
