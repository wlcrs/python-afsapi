"""Recorded write integration tests against the real Frontier Silicon device."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest
from afsapi import PlayState
from afsapi.exceptions import OutOfRangeError

if TYPE_CHECKING:
    from afsapi.api import AFSAPI

STREAM_URL = (
    "http://st01.sslstream.dlf.de/dlf/01/128/mp3/stream.mp3"
    "?player_id=player&queue_id=queue&queue_item_id=0a1b2c3d4e5f60718293a4b5c6d7e8f9"
    "&session=0123456789abcdef&format=mp3&padding=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
)

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.device,
]


@pytest.mark.vcr
async def test_set_power_roundtrip(device_api: AFSAPI) -> None:
    """Record power write call and restore original state."""
    original = await device_api.get_power()
    target = not original if original is not None else True

    result = await device_api.set_power(target)
    assert result in {True, False, None}

    try:
        current = await device_api.get_power()
        assert current is None or isinstance(current, bool)
    finally:
        if original is not None and original != target:
            await device_api.set_power(original)


@pytest.mark.vcr
async def test_set_dst_roundtrip(device_api: AFSAPI) -> None:
    """Record DST write call and restore original state."""
    original = await device_api.get_dst()
    target = not original if original is not None else True

    result = await device_api.set_dst(target)
    assert result in {True, False, None}

    try:
        current = await device_api.get_dst()
        assert current is None or isinstance(current, bool)
    finally:
        if original is not None and original != target:
            await device_api.set_dst(original)


@pytest.mark.vcr
async def test_set_volume_roundtrip(device_api: AFSAPI) -> None:
    """Record volume write call and restore original state."""
    original = await device_api.get_volume()
    volume_steps = await device_api.get_volume_steps()

    if original is None or volume_steps is None:
        pytest.skip("Volume endpoints unavailable on this device")

    if volume_steps <= 1:
        pytest.skip("Device does not expose a mutable volume range")

    target = original + 1 if original < (volume_steps - 1) else original - 1

    result = await device_api.set_volume(target)
    assert result in {True, False, None}

    try:
        current = await device_api.get_volume()
        assert current is None or isinstance(current, int)
    finally:
        if original != target:
            await device_api.set_volume(original)


@pytest.mark.vcr
async def test_set_mute_roundtrip(device_api: AFSAPI) -> None:
    """Record mute write call and restore original state."""
    original = await device_api.get_mute()
    target = not original if original is not None else True

    result = await device_api.set_mute(target)
    assert result in {True, False, None}

    try:
        current = await device_api.get_mute()
        assert current is None or isinstance(current, bool)
    finally:
        if original is not None and original != target:
            await device_api.set_mute(original)


@pytest.mark.vcr
async def test_set_sleep_roundtrip(device_api: AFSAPI) -> None:
    """Record sleep write call and restore original value when available."""
    original = await device_api.get_sleep()
    target = 10

    result = await device_api.set_sleep(target)
    assert result in {True, False, None}

    try:
        current = await device_api.get_sleep()
        assert current is None or isinstance(current, int)
    finally:
        if original is not None:
            await device_api.set_sleep(original)


@pytest.mark.vcr
async def test_play_url_roundtrip(device_api: AFSAPI, pytestconfig: pytest.Config) -> None:
    """Record renderer playback of a long stream URL, stop it and restore power and mode."""
    live = pytestconfig.getoption("--run-device-tests")
    original_power = await device_api.get_power()
    original_mode = await device_api.get_mode()

    async def wait_for_status(expected: PlayState) -> None:
        for _ in range(30):
            if await device_api.get_play_status() == expected:
                return
            if live:
                await asyncio.sleep(0.5)
        pytest.fail(f"Device did not reach {expected.name}")

    try:
        await device_api.play_url(STREAM_URL)
        try:
            await wait_for_status(PlayState.PLAYING)
            # The radio cuts the play name at 64 characters
            assert await device_api.get_play_name() == STREAM_URL[:64]
        finally:
            await device_api.stop_url()
        await wait_for_status(PlayState.IDLE)
    finally:
        if original_mode is not None:
            await device_api.set_mode(original_mode)
        if original_power is False:
            await device_api.set_power(False)


@pytest.mark.vcr
async def test_play_control_commands(device_api: AFSAPI) -> None:
    """Record play-control write calls from async_tests.py."""
    play_result = await device_api.play()

    try:
        forward_result = await device_api.forward()
    except OutOfRangeError:
        forward_result = None

    try:
        rewind_result = await device_api.rewind()
    except OutOfRangeError:
        rewind_result = None

    assert play_result in {True, False, None}
    assert forward_result in {True, False, None}
    assert rewind_result in {True, False, None}
