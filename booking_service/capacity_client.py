"""Typed gRPC client used by Service A."""
import os

import grpc

from common import config  # noqa: F401  (adds generated stubs to the path)
import capacity_pb2 as pb
import capacity_pb2_grpc as pb_grpc

TIMEOUT = float(os.getenv("GRPC_TIMEOUT", "3"))


class CapacityClient:
    def __init__(self, target: str):
        # Reconnect quickly after Service B is replaced.
        self._channel = grpc.aio.insecure_channel(target, options=[("grpc.max_reconnect_backoff_ms", 2000)])
        self._stub = pb_grpc.CapacityServiceStub(self._channel)

    async def availability(self, resource_id: str) -> pb.Availability:
        return await self._stub.GetAvailability(pb.AvailabilityRequest(resource_id=resource_id), timeout=TIMEOUT)

    async def reserve(self, reservation_id: str, resource_id: str, quantity: int) -> pb.ReservationReply:
        request = pb.ReservationRequest(reservation_id=reservation_id, resource_id=resource_id, quantity=quantity)
        return await self._stub.Reserve(request, timeout=TIMEOUT)

    async def adjust(self, reservation_id: str, resource_id: str, quantity: int) -> pb.ReservationReply:
        request = pb.ReservationRequest(reservation_id=reservation_id, resource_id=resource_id, quantity=quantity)
        return await self._stub.Adjust(request, timeout=TIMEOUT)

    async def release(self, reservation_id: str) -> pb.ReservationReply:
        return await self._stub.Release(pb.ReleaseRequest(reservation_id=reservation_id), timeout=TIMEOUT)

    async def reset(self) -> pb.ResetReply:
        return await self._stub.Reset(pb.ResetRequest(), timeout=TIMEOUT)

    async def close(self):
        await self._channel.close()
