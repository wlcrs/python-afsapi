# python-afsapi

Asynchronous Python implementation of the Frontier Silicon API
- This project was started in order to embed Frontier Silicon devices in Home Assistant (https://home-assistant.io/)
- Inspired by:
 - https://github.com/flammy/fsapi/
 - https://github.com/tiwilliam/fsapi
 - https://github.com/p2baron/fsapi

Runtime dependency:

- aiohttp
- defusedxml

Development workflow (uv + ruff):

```bash
uv sync --group dev
uv run ruff check .
uv run pytest -q
```

Device recording tests (pytest-recording)
=========================================

The repository includes integration tests that can record and replay real
responses from the development radio.

- Tests are in `tests/test_device_recordings.py` (read calls) and
    `tests/test_device_recordings_write.py` (write calls with state restore).
- Cassettes are stored under `tests/cassettes/`.
- Device tests replay cassettes by default (`pytest` runs them with no live device access).
- Live/recording runs require both `AFSAPI_DEVICE_IP` and `AFSAPI_DEVICE_PIN`.
- `test_play_url_roundtrip` makes a few seconds of a radio stream audible on the device.

Set device IP + PIN and record fresh cassettes:

```bash
AFSAPI_DEVICE_IP="192.168.1.183" AFSAPI_DEVICE_PIN="1234" uv run pytest tests/test_device_recordings.py tests/test_device_recordings_write.py --run-device-tests --record-mode=once -q
```

Re-record all cassettes:

```bash
AFSAPI_DEVICE_IP="192.168.1.183" AFSAPI_DEVICE_PIN="1234" uv run pytest tests/test_device_recordings.py tests/test_device_recordings_write.py --run-device-tests --record-mode=all -q
```

Run default tests without touching the device:

```bash
uv run pytest -q
```

Usage
=====

Navigation list readiness
-------------------------

`nav_list()` and `get(Nodes.nav_list)` collect the complete directory before
returning items. Some radios need additional time after enabling navigation or
changing folders: list reads can raise `FSNodeBlockedError` or return an
`FS_OK` loading placeholder with item type `255` (sometimes without a name).
These two conditions trigger up to **8 complete read attempts**, separated by
**1 second**: at most **7 seconds of added retry sleeps**, not an overall
wall-clock timeout. HTTP request timeouts and time spent reading all pages are
additional. A successful first read incurs no extra delay.

Each retry starts reading from the first page and discards the incomplete
attempt; partial results are never yielded or duplicated. If the last read is
still blocked, its `FSNodeBlockedError` is propagated. A persistent loading
placeholder raises `FSNodeBlockedError` with a loading-specific message.
Other errors and cancellation propagate without readiness retries. Navigation
SET commands, other endpoints, and the low-level `handle_list()` iterator keep
their existing behavior; no navigation state changes are replayed by this retry
policy. A genuinely empty list remains an empty list.

This handles delayed readiness, not changes made by other clients to the
radio's global navigation state, nor pagination/cadence limits on very large
station directories.

```python
import asyncio
from afsapi import AFSAPI

URL = 'http://192.168.1.XYZ:80/device'
PIN = 1234
TIMEOUT = 1 # in seconds

async def test():
    afsapi = await AFSAPI.create(URL, PIN, TIMEOUT)

    print(f'Set power succeeded? - {await afsapi.set_power(True)}' )
    print(f'Power on: {await afsapi.get_power()}')
    print(f'Friendly name: {await afsapi.get_friendly_name()}')

    for mode in await afsapi.get_modes():
        print(f'Available Mode: {mode}')
    print(f'Current Mode: {await afsapi.get_mode()}')

    for equaliser in await afsapi.get_equalisers():
        print(f'Equaliser: {equaliser}')

    print(f'EQ Preset: {await afsapi.get_eq_preset()}' )

    for preset in await afsapi.get_presets():
        print(f"Preset: {preset}")

    print(f'Set power succeeded? - {await afsapi.set_power(False)}')
    print(f'Set sleep succeeded? - {await afsapi.set_sleep(10)}')
    print(f'Sleep: {await afsapi.get_sleep()}')
    print(f'Get power {await afsapi.get_power()}' )


loop = asyncio.new_event_loop()
loop.run_until_complete(test())

```

Playing a URL through the UPnP renderer
---------------------------------------

Next to the FSAPI the radios run a UPnP renderer, on port 8080 for the devices
this was tested with (a Kenwood CR-ST100S; the behaviour below was observed
there and may differ on other models). `play_url()` sends a plain
`SetAVTransportURI` with empty metadata to
`http://<host>:8080/AVTransport/control` (the host is taken from the webfsapi
endpoint) and, only after it succeeded, `Play`; `stop_url()` sends `Stop`. The
renderer wakes the radio itself, so no power command is needed. Both calls go
through the client's HTTP session and throttler; `port` and `control_path` are
keyword arguments with the defaults above.

- `url` should be a plain **http** URL: the tested device answers https and
  DIDL metadata with UPnP error 716 (`SetAVTransportURI`).
- While the stream plays, the device reports the URL as its play name
  (`get_play_name()`), cut at 64 characters, and shows it on its display.
- A SOAP fault raises `FSRendererError`, a subclass of `FSApiError` whose
  `code` and `description` are the UPnP error code and description. Other
  HTTP errors raise `FSApiError`; connection problems and timeouts raise
  `FSConnectionError`. `Play` is only sent after `SetAVTransportURI`
  succeeded, so a refused URI does not restart the previous stream.
- The FSAPI transport cannot pause or stop renderer playback and the tested
  device refuses UPnP `Pause` (error 701): there is no pause, `stop_url()`
  ends the stream.

```python
await afsapi.play_url("http://example.com/stream.mp3")
# ...
await afsapi.stop_url()
```
