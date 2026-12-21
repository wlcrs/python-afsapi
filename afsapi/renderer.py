"""UPnP AVTransport renderer control for Frontier Silicon devices.

Next to the FSAPI the radios run a UPnP renderer on port 8080. It plays a
plain `SetAVTransportURI` with empty metadata followed by `Play`; DIDL
metadata and `Pause` are refused by the devices, and the FSAPI transport
cannot control renderer playback.
"""

from __future__ import annotations

from xml.etree.ElementTree import ParseError
from xml.sax.saxutils import escape

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

RENDERER_PORT = 8080
RENDERER_PATH = "/AVTransport/control"
AV_TRANSPORT_SERVICE_TYPE = "urn:schemas-upnp-org:service:AVTransport:1"
SOAP_ENVELOPE_NAMESPACE = "http://schemas.xmlsoap.org/soap/envelope/"
UPNP_ERROR_NAMESPACE = "urn:schemas-upnp-org:control-1-0"
FAULT_HINTS = {
    ("SetAVTransportURI", "716"): "the devices answer this way to https URLs and DIDL metadata",
}


def build_action_body(action: str, arguments: dict[str, str]) -> str:
    """Build the SOAP envelope of an AVTransport action."""
    args = "".join(f"<{name}>{escape(value)}</{name}>" for name, value in arguments.items())
    return (
        '<?xml version="1.0"?>'
        f'<s:Envelope xmlns:s="{SOAP_ENVELOPE_NAMESPACE}"'
        ' s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
        f'<u:{action} xmlns:u="{AV_TRANSPORT_SERVICE_TYPE}">'
        f"{args}</u:{action}></s:Body></s:Envelope>"
    )


def build_action_headers(action: str) -> dict[str, str]:
    """Build the HTTP headers of an AVTransport action request."""
    return {
        "Content-Type": 'text/xml; charset="utf-8"',
        "SOAPACTION": f'"{AV_TRANSPORT_SERVICE_TYPE}#{action}"',
    }


def parse_soap_fault(body: str) -> tuple[str, str] | None:
    """Return the UPnP error code and description if the body is a SOAP fault."""
    try:
        doc = ElementTree.fromstring(body)
    except (ParseError, DefusedXmlException):
        return None
    fault = doc.find(f".//{{{SOAP_ENVELOPE_NAMESPACE}}}Fault")
    if fault is None:
        return None
    error = fault.find(f".//{{{UPNP_ERROR_NAMESPACE}}}UPnPError")
    if error is None:
        return ("unknown", "SOAP fault")
    code = error.findtext(f"{{{UPNP_ERROR_NAMESPACE}}}errorCode") or "unknown"
    description = error.findtext(f"{{{UPNP_ERROR_NAMESPACE}}}errorDescription") or "SOAP fault"
    return (code, description)
