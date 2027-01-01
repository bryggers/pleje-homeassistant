"""Tests for diagnostics, translations, icons, and brand images."""

import json
from pathlib import Path
import re
import struct
from typing import Any

import probatio as vol
import pytest
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker
import yaml

from custom_components.pleje.const import CONF_HA_USER_ID, DOMAIN
from custom_components.pleje.diagnostics import async_get_config_entry_diagnostics
from homeassistant.components.diagnostics import REDACTED
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_custom_components

from .conftest import API_KEY, INSTANCE_ID, make_entry, setup_entry

COMPONENT = Path(__file__).parent.parent / "custom_components" / DOMAIN


def load_json(name: str) -> dict[str, Any]:
    """Load a JSON file of the integration."""
    content: dict[str, Any] = json.loads((COMPONENT / name).read_text(encoding="utf-8"))
    return content


def flatten(data: dict[str, Any], prefix: str = "") -> dict[str, str]:
    """Return all texts of a translation file by their path."""
    texts: dict[str, str] = {}
    for key, value in data.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            texts |= flatten(value, f"{path}.")
        else:
            texts[path] = value
    return texts


@pytest.mark.usefixtures("disable_sse")
async def test_diagnostics(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Test diagnostics contain numbers, but no secrets and no names."""
    entry = make_entry(data={CONF_HA_USER_ID: "0123456789abcdef"})
    await setup_entry(hass, aioclient_mock, entry)
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)

    assert diagnostics["entry"]["data"]["api_key"] == REDACTED
    assert diagnostics["entry"]["data"][CONF_HA_USER_ID] == REDACTED
    assert diagnostics["instance"]["haushalt_name"] == REDACTED
    assert diagnostics["instance"]["instanz_id"] == INSTANCE_ID
    assert diagnostics["instance"]["funktionen"]["styr"] is True
    assert diagnostics["coordinator"] == {
        "sse_connected": False,
        "consecutive_failures": 0,
        "last_update_success": True,
        "update_interval_seconds": 300.0,
    }
    assert diagnostics["summary"] == {
        "tasks_by_status": {"ueberfaellig": 1, "woche": 2, "bald": 1, "spaeter": 1},
        "completed_lately_count": 3,
        "calendar_entries_count": 3,
        "batteries_known": True,
        "batteries": {"alle": 43, "leer": 1, "bald": 2, "still": 3},
        "battery_types_missing_count": 1,
        "material_count": 3,
        "material_missing_count": 1,
    }
    text = json.dumps(diagnostics, ensure_ascii=False)
    for private in (
        API_KEY,
        "0123456789abcdef",
        "Musterhaus",
        "Beispielperson",
        "Fenster",
        "Klasse F7",
    ):
        assert private not in text


def test_translations_are_complete() -> None:
    """Test both languages have the same texts with the same placeholders."""
    assert load_json("strings.json") == load_json("translations/en.json")
    english = flatten(load_json("translations/en.json"))
    german = flatten(load_json("translations/de.json"))
    assert english.keys() == german.keys()
    for path, text in english.items():
        placeholders = sorted(re.findall(r"{\w+}", text))
        assert sorted(re.findall(r"{\w+}", german[path])) == placeholders, path


def test_every_error_is_translated() -> None:
    """Test no translation key in the code lacks its text."""
    code = "\n".join(path.read_text(encoding="utf-8") for path in COMPONENT.glob("*.py"))
    texts = load_json("strings.json")
    used = set(re.findall(r'_invalid\(\s*"(\w+)"', code))
    used |= set(re.findall(r'translation_key="(\w+)"\s*\)', code)) & texts["exceptions"].keys()
    used |= set(re.findall(r'return "(\w+)", (?:None|{)', code))
    assert used == texts["exceptions"].keys()

    connect_errors = {
        f"{app}_{problem}"
        for app in ("home_assistant", "styr")
        for problem in ("not_found", "conflict", "failed")
    } | {
        "cannot_connect",
        "connect_not_allowed",
        "invalid_auth",
        "invalid_url",
        "styr_one_way",
        "styr_one_way_no_reason",
    }
    assert texts["options"]["error"].keys() == connect_errors
    assert texts["config"]["error"].keys() == connect_errors | {
        "pair_denied",
        "pair_expired",
        "pair_invalid",
        "pair_pending",
        "pair_rate_limit",
        "pair_unsupported",
        "app_cannot_connect",
        "insufficient_scope",
        "not_pleje",
        "redirected",
        "redirected_reauth",
        "unknown",
    }
    assert texts["config"]["abort"].keys() == {
        "already_configured",
        "cannot_connect",
        "instance_changed",
        "insufficient_scope",
        "invalid_auth",
        "not_pleje",
        "reauth_successful",
        "reconfigure_successful",
        "redirected",
        "unknown",
        "wrong_instance",
    }


@pytest.mark.parametrize(
    ("language", "advice"), [("en", "delete this entry"), ("de", "lösche diesen Eintrag")]
)
def test_text_for_the_entry_of_a_pleje_that_is_gone(language: str, advice: str) -> None:
    """Test whoever signs in again after a reinstallation is not led in circles."""
    assert advice in load_json(f"translations/{language}.json")["config"]["abort"]["wrong_instance"]


def test_texts_for_one_way_connections() -> None:
    """Test the reason is shown if there is one, and never a gap without one."""
    texts = load_json("strings.json")
    for flow in ("config", "options"):
        assert "{reason}" in texts[flow]["error"]["styr_one_way"]
        assert "{reason}" not in texts[flow]["error"]["styr_one_way_no_reason"]


def test_entities_and_actions_have_names_and_icons() -> None:
    """Test entities, actions, and their fields are complete in all files."""
    texts = load_json("strings.json")
    icons = load_json("icons.json")
    actions = yaml.safe_load((COMPONENT / "services.yaml").read_text(encoding="utf-8"))
    assert {platform: set(entities) for platform, entities in texts["entity"].items()} == {
        platform: set(entities) for platform, entities in icons["entity"].items()
    }
    assert set(actions) == set(texts["services"]) == set(icons["services"])
    for name, action in actions.items():
        assert set(action["fields"]) == set(texts["services"][name]["fields"]), name


async def test_actions_are_described(hass: HomeAssistant) -> None:
    """Test services.yaml describes exactly what is registered."""
    from custom_components.pleje.services import async_setup_services  # noqa: PLC0415

    async_setup_services(hass)
    actions = yaml.safe_load((COMPONENT / "services.yaml").read_text(encoding="utf-8"))
    services = hass.services.async_services_for_domain(DOMAIN)
    assert set(services) == set(actions)
    for name, service in services.items():
        assert isinstance(service.schema, vol.Schema)
        assert {str(key) for key in service.schema.schema} == set(actions[name]["fields"]), name


async def test_brand_images(hass: HomeAssistant) -> None:
    """Test Home Assistant finds the icons, and they have the right size."""
    custom = await async_get_custom_components(hass)
    assert custom[DOMAIN].has_branding is True
    for name, size in (("icon.png", 256), ("icon@2x.png", 512)):
        content = (COMPONENT / "brand" / name).read_bytes()
        assert struct.unpack(">II", content[16:24]) == (size, size)
