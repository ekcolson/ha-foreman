"""Push targets: agent status arrives by a local-only webhook POST."""

from __future__ import annotations

import logging
from datetime import timedelta

from aiohttp import web
from homeassistant.components import webhook
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_time_interval

from .const import CONF_WEBHOOK_ID, DOMAIN, STALE_CHECK_INTERVAL
from .coordinator import ForemanConfigEntry, ForemanPushCoordinator
from .model import ParseError, SessionEvent, parse_push
from .ssh import MAX_OUTPUT

_LOGGER = logging.getLogger(__name__)


async def async_setup_push(
    hass: HomeAssistant, entry: ForemanConfigEntry
) -> ForemanPushCoordinator:
    """Create the coordinator, register the webhook and start the stale check."""
    coordinator = ForemanPushCoordinator(hass, entry)
    webhook_id = entry.data[CONF_WEBHOOK_ID]

    async def handle(hass: HomeAssistant, _webhook_id: str, request: web.Request) -> web.Response:
        # The body may name the user's projects: it is parsed, never logged.
        if request.content_length is not None and request.content_length > MAX_OUTPUT:
            return web.Response(status=400)
        # content.read(n) returns only what has arrived so far, so read until the end
        # of the body, refusing it as soon as it passes MAX_OUTPUT.
        raw = bytearray()
        while chunk := await request.content.read(MAX_OUTPUT + 1 - len(raw)):
            raw += chunk
            if len(raw) > MAX_OUTPUT:
                return web.Response(status=400)
        try:
            parsed = parse_push(raw.decode("utf-8"))
        except UnicodeDecodeError, ParseError:
            _LOGGER.debug("Rejected a push for %s", entry.title)
            return web.Response(status=400)
        if isinstance(parsed, SessionEvent):
            if not coordinator.push_event(parsed):
                _LOGGER.debug("Refused a new session for %s: too many sessions", entry.title)
                return web.Response(status=400)
        else:
            coordinator.push(parsed)
        return web.Response(status=200)

    webhook.async_register(
        hass,
        DOMAIN,
        entry.title,
        webhook_id,
        handle,
        local_only=True,
        allowed_methods=["POST"],
    )
    entry.async_on_unload(lambda: webhook.async_unregister(hass, webhook_id))
    entry.async_on_unload(
        async_track_time_interval(
            hass, coordinator.check_stale, timedelta(seconds=STALE_CHECK_INTERVAL)
        )
    )
    return coordinator
