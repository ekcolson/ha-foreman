"""Config and options flows for Foreman."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components import persistent_notification, webhook
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
)

from .const import (
    CONF_COMMAND,
    CONF_HOST_KEY,
    CONF_PRIVATE_KEY,
    CONF_PRIVATE_KEY_FILE,
    CONF_SCAN_INTERVAL,
    CONF_STALE_AFTER,
    CONF_TYPE,
    CONF_WEBHOOK_ID,
    DEFAULT_COMMAND,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_STALE_AFTER,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MAX_STALE_AFTER,
    MIN_SCAN_INTERVAL,
    MIN_STALE_AFTER,
    TYPE_PUSH,
)
from .coordinator import ForemanConfigEntry
from .model import ParseError, parse_output
from .ssh import (
    CommandFailed,
    ConnectFailed,
    HostKeyMismatch,
    InvalidKey,
    KeyFileUnreadable,
    fetch_host_key,
    host_key_file,
    load_private_key,
    read_key_file,
    run_command,
)

CONF_ADVANCED = "advanced"

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_NAME): str,
        vol.Required(CONF_HOST): str,
        vol.Required(CONF_PORT, default=22): vol.All(vol.Coerce(int), vol.Range(1, 65535)),
        vol.Required(CONF_USERNAME): str,
        vol.Optional(CONF_PRIVATE_KEY): TextSelector(TextSelectorConfig(multiline=True)),
        vol.Optional(CONF_PRIVATE_KEY_FILE): str,
        vol.Required(CONF_ADVANCED): section(
            vol.Schema({vol.Required(CONF_COMMAND, default=DEFAULT_COMMAND): str}),
            {"collapsed": True},
        ),
    }
)


class ForemanConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a Foreman target."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialise the flow."""
        self._data: dict[str, Any] = {}
        self._key_text = ""  # held in memory for the test run; stored only if pasted
        self._fingerprint = ""

    async def _resolve_key(self, user_input: dict[str, Any], errors: dict[str, str]) -> bool:
        """Work out the key from the pasted text or the file; fill errors on failure."""
        pasted = (user_input.get(CONF_PRIVATE_KEY) or "").strip()
        key_file = (user_input.get(CONF_PRIVATE_KEY_FILE) or "").strip()
        if pasted and key_file:
            errors["base"] = "key_conflict"
            return False
        if not pasted and not key_file:
            errors["base"] = "key_required"
            return False
        field = CONF_PRIVATE_KEY if pasted else CONF_PRIVATE_KEY_FILE
        if key_file:
            try:
                text = await self.hass.async_add_executor_job(read_key_file, key_file)
            except KeyFileUnreadable:
                errors[field] = "key_file_unreadable"
                return False
        else:
            text = pasted + "\n"
        try:
            load_private_key(text)
        except InvalidKey:
            errors[field] = "invalid_key"
            return False
        self._key_text = text
        return True

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose how the target reports: polled over SSH, or pushing to a webhook."""
        return self.async_show_menu(step_id="user", menu_options=["ssh", "push"])

    async def async_step_push(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Create a push target: it gets a local-only webhook to POST its status to."""
        errors: dict[str, str] = {}
        if user_input is not None and not user_input[CONF_NAME].strip():
            errors[CONF_NAME] = "name_required"
        elif user_input is not None:
            name = user_input[CONF_NAME].strip()
            webhook_id = webhook.async_generate_id()
            await self.async_set_unique_id(webhook_id)
            path = f"/api/webhook/{webhook_id}"
            persistent_notification.async_create(
                self.hass,
                (
                    f"Point the sender for **{name}** at `http://<Home Assistant LAN address>"
                    f":8123{path}`. Use the LAN address directly, not a proxy or remote "
                    "URL: the webhook only accepts requests from your local network. The "
                    "path is also shown in this target's options."
                ),
                title="Foreman push target created",
                notification_id=f"{DOMAIN}_push_{webhook_id[:8]}",
            )
            return self.async_create_entry(
                title=name,
                data={CONF_NAME: name, CONF_TYPE: TYPE_PUSH, CONF_WEBHOOK_ID: webhook_id},
            )
        return self.async_show_form(
            step_id="push", data_schema=vol.Schema({vol.Required(CONF_NAME): str}), errors=errors
        )

    async def async_step_ssh(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Collect the connection details and fetch the host key."""
        errors: dict[str, str] = {}
        if user_input is not None:
            command = user_input[CONF_ADVANCED][CONF_COMMAND].strip() or DEFAULT_COMMAND
            data = {
                CONF_NAME: user_input[CONF_NAME].strip(),
                CONF_HOST: user_input[CONF_HOST].strip(),
                CONF_PORT: user_input[CONF_PORT],
                CONF_USERNAME: user_input[CONF_USERNAME].strip(),
                CONF_COMMAND: command,
            }
            await self.async_set_unique_id(
                f"{data[CONF_HOST]}:{data[CONF_PORT]}:{data[CONF_USERNAME]}:{command}"
            )
            self._abort_if_unique_id_configured()
            if not data[CONF_NAME]:
                errors[CONF_NAME] = "name_required"
            elif await self._resolve_key(user_input, errors):
                key_file = (user_input.get(CONF_PRIVATE_KEY_FILE) or "").strip()
                if key_file:
                    data[CONF_PRIVATE_KEY_FILE] = key_file
                else:
                    data[CONF_PRIVATE_KEY] = self._key_text
                try:
                    host_key, self._fingerprint = await fetch_host_key(
                        data[CONF_HOST], data[CONF_PORT]
                    )
                except ConnectFailed:
                    errors["base"] = "cannot_connect"
                else:
                    self._data = {**data, CONF_HOST_KEY: host_key}
                    return await self.async_step_host_key()

        return self.async_show_form(
            step_id="ssh",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_host_key(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the host key fingerprint, then test the command with it pinned."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = self._data
            try:
                stdout = await run_command(
                    host=data[CONF_HOST],
                    port=data[CONF_PORT],
                    username=data[CONF_USERNAME],
                    private_key=self._key_text,
                    host_key=data[CONF_HOST_KEY],
                    command=data[CONF_COMMAND],
                )
                parse_output(stdout)
            except ConnectFailed, HostKeyMismatch:
                errors["base"] = "cannot_connect"
            except CommandFailed:
                errors["base"] = "command_failed"
            except ParseError:
                errors["base"] = "bad_output"
            else:
                return self.async_create_entry(title=data[CONF_NAME], data=data)

        return self.async_show_form(
            step_id="host_key",
            data_schema=vol.Schema({}),
            description_placeholders={
                "fingerprint": self._fingerprint,
                "key_file": host_key_file(self._data.get(CONF_HOST_KEY, "")),
                "host": self._data.get(CONF_HOST, ""),
            },
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ForemanConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return ForemanOptionsFlow()


class ForemanOptionsFlow(OptionsFlow):
    """Change the poll interval."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the poll interval form, or for a push target the stale-after form."""
        if self.config_entry.data.get(CONF_TYPE) == TYPE_PUSH:
            return await self.async_step_push(user_input)
        if user_input is not None:
            return self.async_create_entry(
                data={CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL])}
            )
        current = self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        schema = vol.Schema(
            {
                vol.Required(CONF_SCAN_INTERVAL, default=current): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL,
                        max=MAX_SCAN_INTERVAL,
                        step=1,
                        unit_of_measurement="s",
                        mode=NumberSelectorMode.BOX,
                    )
                )
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)

    async def async_step_push(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """How long a push target may stay silent; also shows its webhook path."""
        if user_input is not None:
            return self.async_create_entry(
                data={CONF_STALE_AFTER: int(user_input[CONF_STALE_AFTER])}
            )
        current = self.config_entry.options.get(CONF_STALE_AFTER, DEFAULT_STALE_AFTER)
        schema = vol.Schema(
            {
                vol.Required(CONF_STALE_AFTER, default=current): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_STALE_AFTER,
                        max=MAX_STALE_AFTER,
                        step=1,
                        unit_of_measurement="s",
                        mode=NumberSelectorMode.BOX,
                    )
                )
            }
        )
        return self.async_show_form(
            step_id="push",
            data_schema=schema,
            description_placeholders={
                "path": f"/api/webhook/{self.config_entry.data[CONF_WEBHOOK_ID]}"
            },
        )
