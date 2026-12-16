"""Service A: owns bookings and exposes REST, SOAP and WebSocket APIs."""
import asyncio
import logging
import os
import uuid
from contextlib import asynccontextmanager

import grpc
import jwt
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.security import HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

from common.auth import secret, verify_header
from common.config import CONFIG, MAX_SEATS
from booking_service import soap, ws
from booking_service.capacity_client import CapacityClient

log = logging.getLogger("booking")
bookings: dict[str, dict] = {}
write_lock = asyncio.Lock()  # one booking change at a time (single replica)


class BookingInput(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={
        "examples": [{"resourceId": "4142-R1", "seats": 2, "customerName": "Demo User"}]})
    resourceId: StrictStr = Field(min_length=1, max_length=40)
    seats: StrictInt = Field(ge=1, le=MAX_SEATS, description=f"At most {MAX_SEATS} seats per booking")
    customerName: StrictStr = Field(min_length=1, max_length=80, pattern=r"\S")


class Booking(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "id": "3f0b8c1e9a7d4b52a1c6e2f4d8b90a11", "resourceId": "4142-R1", "seats": 2,
        "customerName": "Demo User", "status": "active", "remainingCapacity": 4160}]})
    id: str
    resourceId: str
    seats: int
    customerName: str
    status: str
    remainingCapacity: int = Field(description="Seats left on the resource right after the last change")


bearer = HTTPBearer(auto_error=False, description="JWT from scripts/generate_token.py")


def current_user(request: Request, _=Depends(bearer)) -> dict:
    try:
        return verify_header(request.headers.get("authorization"))
    except jwt.InvalidTokenError as error:
        raise HTTPException(401, str(error), headers={"WWW-Authenticate": "Bearer"})


def admin(user: dict = Depends(current_user)) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(403, "Administrator role required")
    return user


GRPC_TO_HTTP = {
    grpc.StatusCode.INVALID_ARGUMENT: 422,
    grpc.StatusCode.NOT_FOUND: 404,
    grpc.StatusCode.ALREADY_EXISTS: 409,
    grpc.StatusCode.RESOURCE_EXHAUSTED: 409,
    grpc.StatusCode.FAILED_PRECONDITION: 409,
}


def http_error(error: grpc.aio.AioRpcError) -> HTTPException:
    status = GRPC_TO_HTTP.get(error.code())
    if status is None:
        log.error("gRPC failure: %s %s", error.code(), error.details())
        return HTTPException(503, "Capacity service unavailable")
    return HTTPException(status, error.details())


def outcome_unknown(error: grpc.aio.AioRpcError) -> bool:
    """A timeout or broken connection may happen after Service B applied the change."""
    return error.code() not in GRPC_TO_HTTP


async def compensate(call):
    try:
        await call
    except grpc.aio.AioRpcError as error:
        log.warning("compensation not applied: %s", error.code())


@asynccontextmanager
async def lifespan(app: FastAPI):
    secret()  # fail fast if the secret is missing
    app.state.capacity = CapacityClient(os.getenv("CAPACITY_GRPC_TARGET", "localhost:50051"))
    yield
    await app.state.capacity.close()


app = FastAPI(title="SCM-4142 Booking API", version="1.0.0", lifespan=lifespan)
app.include_router(soap.router)
app.include_router(ws.router)

AUTH_ERRORS = {401: {"description": "Missing or invalid token"}}
WRITE_ERRORS = {**AUTH_ERRORS, 404: {"description": "Unknown booking or resource"},
                409: {"description": "Insufficient capacity or booking cancelled"},
                503: {"description": "Capacity service unavailable"}}
ADMIN_ERRORS = {**WRITE_ERRORS, 403: {"description": "Administrator role required"}}


def find(booking_id: str) -> dict:
    if booking_id not in bookings:
        raise HTTPException(404, "Booking not found")
    return bookings[booking_id]


@app.get("/health", include_in_schema=False)
async def health():
    return {"status": "ok"}


@app.post("/bookings", status_code=201, response_model=Booking, responses=WRITE_ERRORS,
          dependencies=[Depends(current_user)])
async def create_booking(data: BookingInput, response: Response):
    async with write_lock:
        booking_id = uuid.uuid4().hex
        client = app.state.capacity
        try:
            reply = await client.reserve(booking_id, data.resourceId, data.seats)
        except grpc.aio.AioRpcError as error:
            if outcome_unknown(error):
                await compensate(client.release(booking_id))
            raise http_error(error)
        booking = {"id": booking_id, **data.model_dump(), "status": "active",
                   "remainingCapacity": reply.current.remaining_capacity}
        bookings[booking_id] = booking
    await ws.publish("booking.created", booking_id, data.resourceId, reply.current.remaining_capacity)
    response.headers["Location"] = f"/bookings/{booking_id}"
    return booking


@app.get("/bookings/{booking_id}", response_model=Booking,
         responses={**AUTH_ERRORS, 404: {"description": "Booking not found"}},
         dependencies=[Depends(current_user)])
async def get_booking(booking_id: str):
    return find(booking_id)


@app.put("/bookings/{booking_id}", response_model=Booking, responses=ADMIN_ERRORS,
         dependencies=[Depends(admin)])
async def update_booking(booking_id: str, data: BookingInput):
    async with write_lock:
        booking = find(booking_id)
        if booking["status"] != "active":
            raise HTTPException(409, "Booking is cancelled")
        client = app.state.capacity
        try:
            reply = await client.adjust(booking_id, data.resourceId, data.seats)
        except grpc.aio.AioRpcError as error:
            if outcome_unknown(error):
                await compensate(client.adjust(booking_id, booking["resourceId"], booking["seats"]))
            raise http_error(error)
        booking.update(data.model_dump(), remainingCapacity=reply.current.remaining_capacity)
        result = dict(booking)
    await ws.publish("booking.updated", booking_id, data.resourceId, reply.current.remaining_capacity)
    if reply.HasField("previous"):
        await ws.publish("booking.updated", booking_id, reply.previous.resource_id,
                         reply.previous.remaining_capacity)
    return result


@app.delete("/bookings/{booking_id}", response_model=Booking, responses=ADMIN_ERRORS,
            dependencies=[Depends(admin)])
async def cancel_booking(booking_id: str):
    async with write_lock:
        booking = find(booking_id)
        if booking["status"] != "active":
            raise HTTPException(409, "Booking is already cancelled")
        try:
            reply = await app.state.capacity.release(booking_id)
            remaining = reply.current.remaining_capacity
        except grpc.aio.AioRpcError as error:
            if error.code() != grpc.StatusCode.FAILED_PRECONDITION:
                raise http_error(error)
            # An earlier release reached Service B but its reply was lost.
            try:
                remaining = (await app.state.capacity.availability(booking["resourceId"])).remaining_capacity
            except grpc.aio.AioRpcError as lookup_error:
                raise http_error(lookup_error)
        booking.update(status="cancelled", remainingCapacity=remaining)
        result = dict(booking)
    await ws.publish("booking.cancelled", booking_id, result["resourceId"], remaining)
    return result


@app.post("/admin/reset", responses=ADMIN_ERRORS, dependencies=[Depends(admin)])
async def reset_data():
    """Restore the initial seed data in both services."""
    async with write_lock:
        try:
            reply = await app.state.capacity.reset()
        except grpc.aio.AioRpcError as error:
            raise http_error(error)
        bookings.clear()
        return {"resources": {r.resource_id: r.remaining_capacity for r in reply.resources},
                "project": CONFIG["project"]}
