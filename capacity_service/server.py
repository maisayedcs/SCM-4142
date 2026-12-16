"""Service B: owns ticket capacity and exposes it over gRPC."""
import logging
import os
import threading
from concurrent import futures

import grpc

from common.config import CONFIG
import capacity_pb2 as pb
import capacity_pb2_grpc as pb_grpc

log = logging.getLogger("capacity")


class CapacityService(pb_grpc.CapacityServiceServicer):
    def __init__(self):
        self._lock = threading.Lock()  # every check-then-change happens under this lock
        self._reset()

    def _reset(self):
        self._total = dict(CONFIG["resources"])
        self._remaining = dict(CONFIG["resources"])
        self._reservations = {}  # id -> {"resource", "quantity", "released"}

    def _availability(self, resource_id):
        return pb.Availability(resource_id=resource_id, total_capacity=self._total[resource_id],
                               remaining_capacity=self._remaining[resource_id])

    def _check_resource(self, resource_id, context):
        if resource_id not in self._total:
            context.abort(grpc.StatusCode.NOT_FOUND, f"Unknown resource '{resource_id}'")

    def _check_request(self, request, context):
        if not request.reservation_id:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "reservation_id is required")
        if request.quantity <= 0:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "quantity must be positive")
        self._check_resource(request.resource_id, context)

    def _active(self, reservation_id, context):
        reservation = self._reservations.get(reservation_id)
        if reservation is None:
            context.abort(grpc.StatusCode.NOT_FOUND, "Unknown reservation")
        if reservation["released"]:
            context.abort(grpc.StatusCode.FAILED_PRECONDITION, "Reservation already released")
        return reservation

    def GetAvailability(self, request, context):
        with self._lock:
            self._check_resource(request.resource_id, context)
            return self._availability(request.resource_id)

    def Reserve(self, request, context):
        with self._lock:
            self._check_request(request, context)
            if request.reservation_id in self._reservations:
                context.abort(grpc.StatusCode.ALREADY_EXISTS, "Reservation id already used")
            if request.quantity > self._remaining[request.resource_id]:
                context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "Insufficient capacity")
            self._remaining[request.resource_id] -= request.quantity
            self._reservations[request.reservation_id] = {
                "resource": request.resource_id, "quantity": request.quantity, "released": False}
            log.info("reserve %s %s x%d", request.reservation_id, request.resource_id, request.quantity)
            return pb.ReservationReply(reservation_id=request.reservation_id,
                                       current=self._availability(request.resource_id))

    def Adjust(self, request, context):
        with self._lock:
            self._check_request(request, context)
            reservation = self._active(request.reservation_id, context)
            old_resource, old_quantity = reservation["resource"], reservation["quantity"]
            # Seats this booking already holds on the target resource can be reused.
            held = old_quantity if old_resource == request.resource_id else 0
            if request.quantity > self._remaining[request.resource_id] + held:
                context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "Insufficient capacity")
            self._remaining[old_resource] += old_quantity
            self._remaining[request.resource_id] -= request.quantity
            reservation.update(resource=request.resource_id, quantity=request.quantity)
            reply = pb.ReservationReply(reservation_id=request.reservation_id,
                                        current=self._availability(request.resource_id))
            if old_resource != request.resource_id:
                reply.previous.CopyFrom(self._availability(old_resource))
            return reply

    def Release(self, request, context):
        with self._lock:
            reservation = self._active(request.reservation_id, context)
            self._remaining[reservation["resource"]] += reservation["quantity"]
            reservation["released"] = True
            log.info("release %s", request.reservation_id)
            return pb.ReservationReply(reservation_id=request.reservation_id,
                                       current=self._availability(reservation["resource"]))

    def Reset(self, request, context):
        with self._lock:
            self._reset()
            return pb.ResetReply(resources=[self._availability(r) for r in self._total])


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=8))
    pb_grpc.add_CapacityServiceServicer_to_server(CapacityService(), server)
    address = f"0.0.0.0:{os.getenv('GRPC_PORT', '50051')}"
    server.add_insecure_port(address)  # h2c, internal to the cluster only
    server.start()
    log.info("gRPC capacity service listening on %s", address)
    server.wait_for_termination()


if __name__ == "__main__":
    main()
