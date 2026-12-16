"""WebSocket endpoint: authenticated subscriptions and booking events."""
import json
import logging
import time

import jwt
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

from common.auth import verify_header
from common.config import CONFIG

router = APIRouter()
log = logging.getLogger("booking.ws")
subscribers: dict[WebSocket, tuple[set, int]] = {}  # socket -> (resource ids, token expiry)


@router.websocket("/ws")
async def websocket_endpoint(socket: WebSocket):
    try:
        claims = verify_header(socket.headers.get("authorization"))
    except jwt.InvalidTokenError as error:
        await socket.send_denial_response(JSONResponse({"detail": str(error)}, status_code=401))
        return
    await socket.accept()
    subscribers[socket] = (set(), claims["exp"])
    try:
        while True:
            text = await socket.receive_text()
            if time.time() >= claims["exp"]:
                await socket.close(code=1008, reason="Token expired")
                return
            try:
                message = json.loads(text)
                action, resource_id = message["action"], message["resourceId"]
            except (ValueError, KeyError, TypeError):
                await socket.send_json({"type": "error",
                                        "message": 'Expected {"action":"subscribe","resourceId":"..."}'})
                continue
            if action != "subscribe":
                await socket.send_json({"type": "error", "message": "Unsupported action"})
            elif not isinstance(resource_id, str) or resource_id not in CONFIG["resources"]:
                await socket.send_json({"type": "error", "message": "Unknown resourceId"})
            else:
                subscribers[socket][0].add(resource_id)
                await socket.send_json({"type": "ack", "action": "subscribe", "resourceId": resource_id})
    except WebSocketDisconnect:
        pass
    finally:
        subscribers.pop(socket, None)


async def publish(event_type: str, booking_id: str, resource_id: str, remaining: int):
    event = {"type": "event", "eventType": event_type, "transactionId": booking_id,
             "resourceId": resource_id, "remainingCapacity": remaining}
    for socket, (resources, expiry) in list(subscribers.items()):
        if resource_id in resources and time.time() < expiry:
            try:
                await socket.send_json(event)
            except Exception:  # a dead client must not fail the REST request
                log.warning("dropping disconnected subscriber")
                subscribers.pop(socket, None)
