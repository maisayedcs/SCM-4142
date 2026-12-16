"""SOAP 1.1 (document/literal) read-only availability operation."""
from xml.sax.saxutils import escape

import grpc
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from fastapi import APIRouter, Request, Response

from common.config import ROOT

router = APIRouter()
SOAP = "http://schemas.xmlsoap.org/soap/envelope/"
NS = "urn:scm4142:availability"
XML = "text/xml; charset=utf-8"


def envelope(body: str, status: int = 200) -> Response:
    xml = (f'<?xml version="1.0" encoding="utf-8"?><soap:Envelope xmlns:soap="{SOAP}">'
           f"<soap:Body>{body}</soap:Body></soap:Envelope>")
    return Response(xml, status_code=status, media_type=XML)


def fault(code: str, message: str) -> Response:
    # SOAP 1.1 over HTTP returns faults with status 500.
    return envelope(f"<soap:Fault><faultcode>soap:{code}</faultcode>"
                    f"<faultstring>{escape(message)}</faultstring></soap:Fault>", 500)


@router.get("/soap", include_in_schema=False)
async def wsdl(request: Request):
    template = (ROOT / "contracts" / "availability.wsdl").read_text()
    address = escape(str(request.url.replace(query="")), {'"': "&quot;"})
    return Response(template.replace("http://localhost:8000/soap", address), media_type=XML)


@router.post("/soap", include_in_schema=False)
async def get_availability(request: Request):
    try:
        root = ElementTree.fromstring(await request.body())
        operation = root.find(f"{{{SOAP}}}Body/{{{NS}}}GetAvailabilityRequest")
        resource_id = (operation.findtext(f"{{{NS}}}resourceId") or "").strip()
    except (ElementTree.ParseError, DefusedXmlException, AttributeError, ValueError):
        return fault("Client", "Malformed GetAvailability request")
    if not resource_id:
        return fault("Client", "resourceId is required")
    try:
        result = await request.app.state.capacity.availability(resource_id)
    except grpc.aio.AioRpcError as error:
        if error.code() == grpc.StatusCode.NOT_FOUND:
            return fault("Client", error.details())
        return fault("Server", "Capacity service unavailable")
    return envelope(
        f'<a:GetAvailabilityResponse xmlns:a="{NS}">'
        f"<a:resourceId>{escape(result.resource_id)}</a:resourceId>"
        f"<a:totalCapacity>{result.total_capacity}</a:totalCapacity>"
        f"<a:remainingCapacity>{result.remaining_capacity}</a:remainingCapacity>"
        "</a:GetAvailabilityResponse>")
