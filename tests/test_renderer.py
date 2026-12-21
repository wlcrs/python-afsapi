"""Unit tests for the UPnP renderer control (play_url/stop_url)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from unittest.mock import patch

import aiohttp
import pytest
import pytest_asyncio
from afsapi.api import AFSAPI
from afsapi.exceptions import FSApiError, FSConnectionError, FSRendererError
from afsapi.renderer import build_action_body, parse_soap_fault
from aiohttp import web
from aiohttp.test_utils import TestServer, unused_port
from defusedxml import ElementTree

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Generator

SERVICE = "urn:schemas-upnp-org:service:AVTransport:1"
STREAM_URL = "http://example.com/stream?a=1&b=<2>"

SOAP_FAULT_716 = """<?xml version="1.0"?>
<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">
  <s:Body>
    <s:Fault>
      <faultcode>s:Client</faultcode>
      <faultstring>UPnPError</faultstring>
      <detail>
        <UPnPError xmlns="urn:schemas-upnp-org:control-1-0">
          <errorCode>716</errorCode>
          <errorDescription>Resource not found</errorDescription>
        </UPnPError>
      </detail>
    </s:Fault>
  </s:Body>
</s:Envelope>"""

SOAP_FAULT_701 = SOAP_FAULT_716.replace("716", "701").replace("Resource not found", "Transition not available")

SOAP_FAULT_WITHOUT_DETAIL = """<?xml version="1.0"?>
<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">
  <s:Body><s:Fault><faultcode>s:Server</faultcode></s:Fault></s:Body>
</s:Envelope>"""


@dataclass
class RecordedRequest:
    """One request received by the fake renderer."""

    path: str
    soap_action: str | None
    content_type: str | None
    body: str

    @property
    def action(self) -> str:
        """Return the AVTransport action name from the SOAPACTION header."""
        assert self.soap_action is not None
        return self.soap_action.strip('"').split("#", 1)[1]

    def argument(self, name: str) -> str | None:
        """Return the text of an argument element of the action."""
        element = ElementTree.fromstring(self.body).find(f".//{name}")
        assert element is not None
        return element.text


@dataclass
class FakeRenderer:
    """A local HTTP server that records requests and answers from a queue."""

    server: TestServer
    requests: list[RecordedRequest] = field(default_factory=list)
    answers: list[tuple[int, str]] = field(default_factory=list)
    delay: float = 0

    @property
    def port(self) -> int:
        """Return the port the server listens on."""
        port = self.server.port
        assert port is not None
        return port

    def api(self, *, timeout: int = 15) -> AFSAPI:
        """Return a client whose webfsapi endpoint points at this server."""
        return AFSAPI(f"http://127.0.0.1:{self.port}/fsapi", "1234", timeout)


@pytest_asyncio.fixture
async def renderer() -> AsyncGenerator[FakeRenderer]:
    """Run a fake UPnP renderer on a free local port."""
    state: FakeRenderer

    async def handle(request: web.Request) -> web.Response:
        state.requests.append(
            RecordedRequest(
                path=request.path,
                soap_action=request.headers.get("SOAPACTION"),
                content_type=request.headers.get("Content-Type"),
                body=await request.text(),
            ),
        )
        if state.delay:
            await asyncio.sleep(state.delay)
        status, body = state.answers.pop(0) if state.answers else (200, "")
        return web.Response(status=status, text=body, content_type="text/xml")

    app = web.Application()
    app.router.add_post("/{tail:.*}", handle)
    server = TestServer(app)
    await server.start_server()
    state = FakeRenderer(server)
    try:
        yield state
    finally:
        await server.close()


@pytest.fixture(autouse=True)
def _no_throttle_wait() -> Generator[None]:
    with patch("afsapi.api.TIME_AFTER_SET_CALLS_IN_SECONDS", 0):
        yield


@pytest.mark.asyncio
async def test_play_url_sends_set_av_transport_uri_then_play(renderer: FakeRenderer) -> None:
    """Play sends SetAVTransportURI with the unescaped URL and empty metadata, then Play."""
    api = renderer.api()
    try:
        await api.play_url(STREAM_URL, port=renderer.port)
    finally:
        await api.close()

    first, second = renderer.requests
    assert [request.action for request in renderer.requests] == ["SetAVTransportURI", "Play"]
    for request in renderer.requests:
        assert request.path == "/AVTransport/control"
        assert request.content_type == 'text/xml; charset="utf-8"'
        assert request.soap_action == f'"{SERVICE}#{request.action}"'
        assert request.argument("InstanceID") == "0"

    assert "a=1&amp;b=&lt;2&gt;" in first.body
    assert first.argument("CurrentURI") == STREAM_URL
    assert first.argument("CurrentURIMetaData") is None
    assert second.argument("Speed") == "1"


@pytest.mark.asyncio
async def test_play_url_does_not_play_after_refused_uri(renderer: FakeRenderer) -> None:
    """A SOAP fault on SetAVTransportURI raises and Play is never sent."""
    renderer.answers = [(500, SOAP_FAULT_716)]
    api = renderer.api()

    try:
        with pytest.raises(FSApiError, match="UPnP error 716: Resource not found"):
            await api.play_url("https://example.com/stream", port=renderer.port)
    finally:
        await api.close()

    assert [request.action for request in renderer.requests] == ["SetAVTransportURI"]


@pytest.mark.asyncio
async def test_play_url_maps_fault_on_play(renderer: FakeRenderer) -> None:
    """A SOAP fault on Play raises after both requests were sent."""
    renderer.answers = [(200, ""), (500, SOAP_FAULT_701)]
    api = renderer.api()

    try:
        with pytest.raises(FSApiError, match="UPnP error 701: Transition not available"):
            await api.play_url(STREAM_URL, port=renderer.port)
    finally:
        await api.close()

    assert [request.action for request in renderer.requests] == ["SetAVTransportURI", "Play"]


@pytest.mark.asyncio
async def test_play_url_fault_carries_code_and_hint(renderer: FakeRenderer) -> None:
    """The SOAP fault is a typed error with code and description, and 716 explains itself."""
    renderer.answers = [(500, SOAP_FAULT_716)]
    api = renderer.api()

    try:
        with pytest.raises(FSRendererError, match=r"716: Resource not found \(.*https") as excinfo:
            await api.play_url(STREAM_URL, port=renderer.port)
    finally:
        await api.close()

    assert excinfo.value.code == "716"
    assert excinfo.value.description == "Resource not found"


@pytest.mark.asyncio
async def test_play_url_maps_http_error_without_soap_fault(renderer: FakeRenderer) -> None:
    """An HTTP error without a SOAP fault raises FSApiError."""
    renderer.answers = [(500, "not xml")]
    api = renderer.api()

    try:
        with pytest.raises(FSApiError, match="Unexpected HTTP response 500"):
            await api.play_url(STREAM_URL, port=renderer.port)
    finally:
        await api.close()


@pytest.mark.asyncio
async def test_play_url_maps_refused_connection() -> None:
    """A port nobody listens on raises FSConnectionError."""
    api = AFSAPI("http://127.0.0.1:1/fsapi", "1234")

    try:
        with pytest.raises(FSConnectionError, match="Could not connect"):
            await api.play_url(STREAM_URL, port=unused_port())
    finally:
        await api.close()


@pytest.mark.asyncio
async def test_play_url_maps_timeout(renderer: FakeRenderer) -> None:
    """A renderer that does not answer in time raises FSConnectionError."""
    renderer.delay = 5
    api = renderer.api(timeout=1)

    try:
        with pytest.raises(FSConnectionError, match="did not respond within 1 seconds"):
            await api.play_url(STREAM_URL, port=renderer.port)
    finally:
        await api.close()

    assert len(renderer.requests) == 1


@pytest.mark.asyncio
async def test_play_url_without_host_in_endpoint() -> None:
    """An endpoint without a host raises FSApiError before any request."""
    api = AFSAPI("mock", "1234")

    try:
        with pytest.raises(FSApiError, match="Could not read the host"):
            await api.play_url(STREAM_URL)
    finally:
        await api.close()


@pytest.mark.asyncio
async def test_stop_url_sends_stop(renderer: FakeRenderer) -> None:
    """Stop sends the UPnP Stop action with only the InstanceID."""
    api = renderer.api()

    try:
        await api.stop_url(port=renderer.port)
    finally:
        await api.close()

    (request,) = renderer.requests
    assert request.action == "Stop"
    assert request.path == "/AVTransport/control"
    assert request.argument("InstanceID") == "0"
    assert "CurrentURI" not in request.body


@pytest.mark.asyncio
async def test_stop_url_maps_fault(renderer: FakeRenderer) -> None:
    """A SOAP fault on Stop raises the typed renderer error."""
    renderer.answers = [(500, SOAP_FAULT_701)]
    api = renderer.api()

    try:
        with pytest.raises(FSRendererError, match="Stop failed with UPnP error 701: Transition not available"):
            await api.stop_url(port=renderer.port)
    finally:
        await api.close()


@pytest.mark.asyncio
async def test_stop_url_maps_refused_connection() -> None:
    """Stop on a port nobody listens on raises FSConnectionError."""
    api = AFSAPI("http://127.0.0.1:1/fsapi", "1234")

    try:
        with pytest.raises(FSConnectionError, match="Could not connect"):
            await api.stop_url(port=unused_port())
    finally:
        await api.close()


@pytest.mark.asyncio
async def test_renderer_maps_other_client_errors() -> None:
    """Any other aiohttp client error becomes FSConnectionError."""
    api = AFSAPI("http://127.0.0.1:1/fsapi", "1234")
    session = await api._get_http_session()  # noqa: SLF001

    try:
        with (
            patch.object(session, "post", side_effect=aiohttp.ClientPayloadError("broken body")),
            pytest.raises(FSConnectionError, match=r"Request Stop to .* failed: broken body"),
        ):
            await api.stop_url()
    finally:
        await api.close()


@pytest.mark.asyncio
async def test_renderer_control_path_is_configurable(renderer: FakeRenderer) -> None:
    """The control_path keyword overrides the default path."""
    api = renderer.api()

    try:
        await api.stop_url(port=renderer.port, control_path="/upnp/control")
    finally:
        await api.close()

    assert renderer.requests[0].path == "/upnp/control"


@pytest.mark.parametrize(
    ("endpoint", "control_path", "expected"),
    [
        pytest.param("http://192.168.1.5/fsapi", "/AVTransport/control", "http://192.168.1.5:8080/AVTransport/control"),
        pytest.param(
            "http://radio.local:80/fsapi",
            "AVTransport/control",
            "http://radio.local:8080/AVTransport/control",
        ),
        pytest.param("http://[fd00::5]/fsapi", "/AVTransport/control", "http://[fd00::5]:8080/AVTransport/control"),
    ],
    ids=["ipv4", "path-without-slash", "ipv6"],
)
def test_renderer_url(endpoint: str, control_path: str, expected: str) -> None:
    """The renderer URL keeps the host of the endpoint, brackets included for IPv6."""
    assert AFSAPI(endpoint, "1234")._renderer_url(8080, control_path) == expected  # noqa: SLF001


def test_build_action_body_escapes_arguments() -> None:
    """Argument values are XML-escaped in the envelope."""
    body = build_action_body("SetAVTransportURI", {"CurrentURI": "http://x/?a=1&b=<2>"})
    assert "<CurrentURI>http://x/?a=1&amp;b=&lt;2&gt;</CurrentURI>" in body


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param("<ok/>", None, id="no-fault"),
        pytest.param("not xml", None, id="not-xml"),
        pytest.param(SOAP_FAULT_716, ("716", "Resource not found"), id="upnp-error"),
        pytest.param(SOAP_FAULT_WITHOUT_DETAIL, ("unknown", "SOAP fault"), id="no-detail"),
    ],
)
def test_parse_soap_fault(body: str, expected: tuple[str, str] | None) -> None:
    """Only SOAP faults yield an error, with code and description when present."""
    assert parse_soap_fault(body) == expected
