from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class AvailabilityRequest(_message.Message):
    __slots__ = ("resource_id",)
    RESOURCE_ID_FIELD_NUMBER: _ClassVar[int]
    resource_id: str
    def __init__(self, resource_id: _Optional[str] = ...) -> None: ...

class Availability(_message.Message):
    __slots__ = ("resource_id", "total_capacity", "remaining_capacity")
    RESOURCE_ID_FIELD_NUMBER: _ClassVar[int]
    TOTAL_CAPACITY_FIELD_NUMBER: _ClassVar[int]
    REMAINING_CAPACITY_FIELD_NUMBER: _ClassVar[int]
    resource_id: str
    total_capacity: int
    remaining_capacity: int
    def __init__(self, resource_id: _Optional[str] = ..., total_capacity: _Optional[int] = ..., remaining_capacity: _Optional[int] = ...) -> None: ...

class ReservationRequest(_message.Message):
    __slots__ = ("reservation_id", "resource_id", "quantity")
    RESERVATION_ID_FIELD_NUMBER: _ClassVar[int]
    RESOURCE_ID_FIELD_NUMBER: _ClassVar[int]
    QUANTITY_FIELD_NUMBER: _ClassVar[int]
    reservation_id: str
    resource_id: str
    quantity: int
    def __init__(self, reservation_id: _Optional[str] = ..., resource_id: _Optional[str] = ..., quantity: _Optional[int] = ...) -> None: ...

class ReleaseRequest(_message.Message):
    __slots__ = ("reservation_id",)
    RESERVATION_ID_FIELD_NUMBER: _ClassVar[int]
    reservation_id: str
    def __init__(self, reservation_id: _Optional[str] = ...) -> None: ...

class ReservationReply(_message.Message):
    __slots__ = ("reservation_id", "current", "previous")
    RESERVATION_ID_FIELD_NUMBER: _ClassVar[int]
    CURRENT_FIELD_NUMBER: _ClassVar[int]
    PREVIOUS_FIELD_NUMBER: _ClassVar[int]
    reservation_id: str
    current: Availability
    previous: Availability
    def __init__(self, reservation_id: _Optional[str] = ..., current: _Optional[_Union[Availability, _Mapping]] = ..., previous: _Optional[_Union[Availability, _Mapping]] = ...) -> None: ...

class ResetRequest(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class ResetReply(_message.Message):
    __slots__ = ("resources",)
    RESOURCES_FIELD_NUMBER: _ClassVar[int]
    resources: _containers.RepeatedCompositeFieldContainer[Availability]
    def __init__(self, resources: _Optional[_Iterable[_Union[Availability, _Mapping]]] = ...) -> None: ...
