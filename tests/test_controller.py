"""Behaviour tests for Home Heat Control running inside Home Assistant."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.home_heat_control.const import DOMAIN, DATA_CONTROLLER

BOILER = "switch.central_heating_relay_l1"
HW_RELAY = "switch.central_heating_relay_l2"


def room(label, sensor, thermostat="", **extra):
    return {
        "label": label,
        "area_id": label.lower(),
        "sensor": sensor,
        "thermostat": thermostat,
        "target_day": 21.0,
        "target_night": 21.0,
        "day_start": "",
        "night_start": "",
        "enabled": True,
        "room_heating_mode": "adaptive",
        **extra,
    }


def base_config(**overrides) -> dict[str, Any]:
    cfg = {
        "enabled": True,
        "main_control_type": "switch",
        "main_switch": BOILER,
        "heating_mode": "adaptive",
        "watch_only": False,
        "boiler_min_on_minutes": 0,
        "boiler_min_off_minutes": 0,
        "rooms": {
            "millie": room("Millie", "sensor.millie_temp", "climate.millie_radiator"),
        },
    }
    cfg.update(overrides)
    return cfg


@pytest.fixture
async def calls(hass: HomeAssistant):
    """Record switch and climate service calls instead of running them."""
    from homeassistant.setup import async_setup_component

    # Load the real components first so our mocks replace their services.
    for component in ("switch", "climate", "persistent_notification"):
        assert await async_setup_component(hass, component, {})
    recorded: list[ServiceCall] = []

    async def _record(call: ServiceCall) -> None:
        recorded.append(call)
        entity = call.data.get("entity_id")
        if call.domain == "switch" and isinstance(entity, str):
            hass.states.async_set(entity, "on" if call.service == "turn_on" else "off")

    for domain, service in (
        ("switch", "turn_on"),
        ("switch", "turn_off"),
        ("climate", "set_temperature"),
        ("climate", "set_hvac_mode"),
        ("persistent_notification", "create"),
    ):
        hass.services.async_register(domain, service, _record)
    return recorded


def set_world(hass, millie=19.0, tank=None, schedule="off"):
    hass.states.async_set("sensor.millie_temp", str(millie))
    hass.states.async_set(
        "climate.millie_radiator", "auto",
        {"current_temperature": 18.0, "temperature": 5.0, "min_temp": 5.0, "target_temp_step": 0.5},
    )
    hass.states.async_set(BOILER, "off")
    hass.states.async_set(HW_RELAY, "off")
    if tank is not None:
        hass.states.async_set("sensor.hot_water_tank_temperature", str(tank))
    hass.states.async_set("schedule.hot_water_schedule", schedule)


async def setup(hass, cfg) -> Any:
    entry = MockConfigEntry(domain=DOMAIN, data=cfg, title="Home Heat Control")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data[DOMAIN][entry.entry_id][DATA_CONTROLLER]


def boiler_calls(calls):
    return [c.service for c in calls if c.domain == "switch" and c.data.get("entity_id") == BOILER]


async def test_cold_room_turns_boiler_on(hass, calls):
    set_world(hass, millie=19.0)
    ctrl = await setup(hass, base_config())
    assert ctrl.boiler_demand is True
    assert boiler_calls(calls) == ["turn_on"]
    assert hass.states.get("binary_sensor.home_heat_boiler_demand").state == "on"


async def test_workshop_cannot_call_boiler(hass, calls):
    """The 27 Oct fault: a valve-less room at 5 C kept the boiler on."""
    set_world(hass, millie=22.0)
    hass.states.async_set("sensor.workshop_temp", "5.5")
    cfg = base_config()
    cfg["rooms"]["workshop"] = room("Workshop", "sensor.workshop_temp")
    ctrl = await setup(hass, cfg)
    assert ctrl.boiler_demand is False
    assert "turn_on" not in boiler_calls(calls)
    attrs = hass.states.get("binary_sensor.home_heat_boiler_demand").attributes
    assert attrs["rooms_blocked"] == {"Workshop": "no radiator valve"}


async def test_implausible_reading_cannot_call_boiler(hass, calls):
    set_world(hass, millie=2.0)
    ctrl = await setup(hass, base_config())
    assert ctrl.boiler_demand is False
    assert ctrl.boiler_blocked_rooms == {"Millie": "implausible reading 2.0"}


async def test_watch_only_sends_nothing(hass, calls):
    set_world(hass, millie=19.0)
    ctrl = await setup(hass, base_config(watch_only=True))
    assert ctrl.boiler_demand is True
    assert calls == []
    log = hass.states.get("sensor.home_heat_decisions").attributes["recent"]
    assert any(e["kind"] == "would_send" and BOILER in e["message"] for e in log)


async def test_fresh_install_defaults_to_watch_only(hass, calls):
    set_world(hass, millie=19.0)
    cfg = base_config()
    del cfg["watch_only"]
    ctrl = await setup(hass, cfg)
    assert ctrl.is_watch_only()
    assert calls == []


async def test_target_ceiling(hass, calls):
    set_world(hass, millie=19.0)
    cfg = base_config(max_room_target=22.0)
    cfg["rooms"]["millie"]["target_day"] = 30.0
    cfg["rooms"]["millie"]["target_night"] = 30.0
    ctrl = await setup(hass, cfg)
    assert ctrl._effective_target_for_room(ctrl.config["rooms"]["millie"]) == 22.0


async def test_reload_never_adds_rooms(hass, calls):
    set_world(hass, millie=22.0)
    hass.states.async_set("sensor.workshop_temp", "5.5", {"device_class": "temperature", "unit_of_measurement": "°C"})
    ctrl = await setup(hass, base_config())
    await hass.services.async_call(DOMAIN, "reload", {}, blocking=True)
    await hass.async_block_till_done()
    assert list(ctrl.config["rooms"]) == ["millie"]


async def test_boiler_forced_off_after_manual_on(hass, calls):
    set_world(hass, millie=22.0)
    ctrl = await setup(hass, base_config())
    assert ctrl.boiler_demand is False
    hass.states.async_set(BOILER, "on")  # someone or something turns it on
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=2))
    await hass.async_block_till_done()
    assert "turn_off" in boiler_calls(calls)


async def test_boiler_run_limit(hass, calls):
    set_world(hass, millie=19.0)
    ctrl = await setup(hass, base_config(boiler_max_run_minutes=60, boiler_rest_minutes=20))
    assert ctrl.boiler_demand is True
    ctrl._boiler_on_since -= 61 * 60
    ctrl._evaluate()
    await hass.async_block_till_done()
    assert ctrl.boiler_demand is False
    assert ctrl.boiler_reason == "run limit reached"
    assert any(c.domain == "persistent_notification" for c in calls)


# ---------------------------------------------------------------- hot water

def hw_cfg(**hw):
    # The hygiene cycle depends on the time of day, so only its own tests use it.
    return base_config(hot_water={"enabled": True, "hygiene_enabled": False, **hw})


def hw_calls(calls):
    return [c.service for c in calls if c.domain == "switch" and c.data.get("entity_id") == HW_RELAY]


async def test_hot_water_disabled_does_nothing(hass, calls):
    set_world(hass, millie=22.0, tank=30, schedule="on")
    await setup(hass, base_config())
    assert hw_calls(calls) == []


async def test_hot_water_schedule_heats_and_stops(hass, calls):
    set_world(hass, millie=22.0, tank=50, schedule="on")
    ctrl = await setup(hass, hw_cfg(min_switch_seconds=0))
    assert ctrl.hot_water.demand is True
    assert hw_calls(calls) == ["turn_on"]
    hass.states.async_set("sensor.hot_water_tank_temperature", "58.2")
    await hass.async_block_till_done()
    assert ctrl.hot_water.demand is False
    assert hw_calls(calls)[-1] == "turn_off"


async def test_hot_water_topup_stops(hass, calls):
    """The old 49 C automation switched the relay on and never off."""
    set_world(hass, millie=22.0, tank=48, schedule="off")
    ctrl = await setup(hass, hw_cfg(min_switch_seconds=0))
    assert ctrl.hot_water.demand is True
    assert ctrl.hot_water.reason == "top-up"
    hass.states.async_set("sensor.hot_water_tank_temperature", "55.1")
    await hass.async_block_till_done()
    assert ctrl.hot_water.demand is False
    assert hw_calls(calls)[-1] == "turn_off"


async def test_hot_water_no_topup_above_threshold(hass, calls):
    set_world(hass, millie=22.0, tank=52, schedule="off")
    ctrl = await setup(hass, hw_cfg())
    assert ctrl.hot_water.demand is False


async def test_hot_water_boost_and_hard_max(hass, calls):
    set_world(hass, millie=22.0, tank=56, schedule="off")
    ctrl = await setup(hass, hw_cfg(min_switch_seconds=0))
    await hass.services.async_call(DOMAIN, "hot_water_boost", {}, blocking=True)
    await hass.async_block_till_done()
    assert ctrl.hot_water.demand is True and ctrl.hot_water.reason == "boost"
    hass.states.async_set("sensor.hot_water_tank_temperature", "62.5")
    await hass.async_block_till_done()
    assert ctrl.hot_water.demand is False
    assert ctrl.hot_water.reason.startswith("tank at hard maximum")


async def test_hot_water_button_starts_boost(hass, calls):
    set_world(hass, millie=22.0, tank=56, schedule="off")
    hass.states.async_set("input_button.hot_water_boost", "2026-10-28T06:00:00+00:00")
    ctrl = await setup(hass, hw_cfg(min_switch_seconds=0))
    hass.states.async_set("input_button.hot_water_boost", "2026-10-28T07:00:00+00:00")
    await hass.async_block_till_done()
    assert ctrl.hot_water.reason == "boost"


async def test_hot_water_sensor_lost_turns_off(hass, calls):
    set_world(hass, millie=22.0, tank=50, schedule="on")
    ctrl = await setup(hass, hw_cfg(min_switch_seconds=0))
    assert ctrl.hot_water.demand is True
    hass.states.async_set("sensor.hot_water_tank_temperature", "unavailable")
    await hass.async_block_till_done()
    assert ctrl.hot_water.demand is False
    assert hw_calls(calls)[-1] == "turn_off"


async def test_update_room_keeps_other_rooms(hass, calls):
    set_world(hass, millie=22.0)
    cfg = base_config()
    cfg["rooms"]["office"] = room("Office", "sensor.office_temp", "climate.office_radiator")
    ctrl = await setup(hass, cfg)
    await hass.services.async_call(
        DOMAIN, "update_room", {"room_id": "millie", "settings": {"thermostat_offset": 1.5}}, blocking=True
    )
    await hass.async_block_till_done()
    rooms = ctrl.config["rooms"]
    assert set(rooms) == {"millie", "office"}
    assert rooms["millie"]["thermostat_offset"] == 1.5
    assert rooms["millie"]["sensor"] == "sensor.millie_temp"


async def test_update_room_rejects_unknown_room(hass, calls):
    set_world(hass, millie=22.0)
    ctrl = await setup(hass, base_config())
    with pytest.raises(Exception):
        await hass.services.async_call(
            DOMAIN, "update_room", {"room_id": "workshop", "settings": {"enabled": True}}, blocking=True
        )
    assert list(ctrl.config["rooms"]) == ["millie"]


# ---------------------------------------------------------------- room boost

async def test_boost_button_raises_target_and_calls_boiler(hass, calls):
    set_world(hass, millie=21.0)  # at target, so not heating
    ctrl = await setup(hass, base_config())
    assert ctrl.boiler_demand is False
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.home_heat_millie_boost"}, blocking=True
    )
    await hass.async_block_till_done()
    room = ctrl.config["rooms"]["millie"]
    assert ctrl._effective_target_for_room(room) == 23.0
    assert ctrl.boiler_demand is True
    assert ctrl.boost_minutes_left("millie") == 60
    # Second press cancels.
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.home_heat_millie_boost"}, blocking=True
    )
    await hass.async_block_till_done()
    assert ctrl._effective_target_for_room(room) == 21.0
    assert ctrl.boost_minutes_left("millie") == 0


async def test_boost_boxes_change_amount_and_time(hass, calls):
    set_world(hass, millie=21.0)
    ctrl = await setup(hass, base_config())
    await hass.services.async_call(
        "number", "set_value", {"entity_id": "number.home_heat_boost_amount", "value": 1.5}, blocking=True
    )
    await hass.services.async_call(
        "number", "set_value", {"entity_id": "number.home_heat_boost_time", "value": 90}, blocking=True
    )
    await hass.services.async_call(DOMAIN, "boost_room", {"room_id": "millie"}, blocking=True)
    await hass.async_block_till_done()
    assert ctrl._effective_target_for_room(ctrl.config["rooms"]["millie"]) == 22.5
    assert ctrl.boost_minutes_left("millie") == 90


async def test_boost_respects_ceiling_and_expires(hass, calls):
    set_world(hass, millie=21.0)
    ctrl = await setup(hass, base_config(max_room_target=22.0))
    await hass.services.async_call(
        DOMAIN, "boost_room", {"room_id": "millie", "amount": 5, "minutes": 30}, blocking=True
    )
    room = ctrl.config["rooms"]["millie"]
    assert ctrl._effective_target_for_room(room) == 22.0
    until, amount = ctrl.room_boosts["millie"]
    ctrl.room_boosts["millie"] = (until - 31 * 60, amount)
    assert ctrl._effective_target_for_room(room) == 21.0
    assert "millie" not in ctrl.room_boosts


async def test_boost_survives_settings_change(hass, calls):
    set_world(hass, millie=21.0)
    ctrl = await setup(hass, base_config())
    await hass.services.async_call(DOMAIN, "boost_room", {"room_id": "millie"}, blocking=True)
    await hass.services.async_call(
        DOMAIN, "update_room", {"room_id": "millie", "settings": {"thermostat_offset": 1}}, blocking=True
    )
    await hass.async_block_till_done()
    assert ctrl.boost_minutes_left("millie") > 0


# ---------------------------------------------------------------- extra sensors

async def test_extra_sensor_averaged(hass, calls):
    set_world(hass, millie=21.0)
    hass.states.async_set("sensor.dining_temp", "19.0")
    cfg = base_config()
    cfg["rooms"]["millie"]["extra_sensors"] = ["sensor.dining_temp"]
    ctrl = await setup(hass, cfg)
    room = ctrl.config["rooms"]["millie"]
    assert ctrl._room_temp(room) == 20.0
    # 20.0 is below 21 minus tolerance, so the room heats.
    assert ctrl.boiler_demand is True
    attrs = hass.states.get("sensor.home_heat_millie_status").attributes
    assert attrs["sensor_readings"] == {"sensor.millie_temp": 21.0, "sensor.dining_temp": 19.0}


async def test_extra_sensor_coldest_mode(hass, calls):
    set_world(hass, millie=21.0)
    hass.states.async_set("sensor.dining_temp", "19.0")
    cfg = base_config()
    cfg["rooms"]["millie"]["extra_sensors"] = ["sensor.dining_temp"]
    cfg["rooms"]["millie"]["sensor_mode"] = "coldest"
    ctrl = await setup(hass, cfg)
    assert ctrl._room_temp(ctrl.config["rooms"]["millie"]) == 19.0


async def test_one_sensor_lost_uses_the_other(hass, calls):
    set_world(hass, millie=21.0)
    hass.states.async_set("sensor.dining_temp", "19.0")
    cfg = base_config()
    cfg["rooms"]["millie"]["extra_sensors"] = ["sensor.dining_temp"]
    ctrl = await setup(hass, cfg)
    hass.states.async_set("sensor.millie_temp", "unavailable")
    await hass.async_block_till_done()
    assert ctrl._room_temp(ctrl.config["rooms"]["millie"]) == 19.0
    hass.states.async_set("sensor.dining_temp", "2.0")  # implausible, but only reading left
    await hass.async_block_till_done()
    assert ctrl._room_temp(ctrl.config["rooms"]["millie"]) == 2.0
    assert ctrl.boiler_demand is False  # still blocked as implausible


# ---------------------------------------------------------------- hot water boxes

async def test_hot_water_boxes_change_settings(hass, calls):
    set_world(hass, millie=22.0, tank=56.5, schedule="on")
    ctrl = await setup(hass, hw_cfg(min_switch_seconds=0))
    assert hass.states.get("number.home_heat_hot_water_target").state == "58.0"
    assert ctrl.hot_water.demand is True  # 56.5 below restart_below 57
    await hass.services.async_call(
        "number", "set_value", {"entity_id": "number.home_heat_hot_water_restart_below", "value": 55}, blocking=True
    )
    await hass.services.async_call(
        "number", "set_value", {"entity_id": "number.home_heat_hot_water_target", "value": 56}, blocking=True
    )
    await hass.async_block_till_done()
    assert ctrl.hot_water.cfg["target"] == 56.0
    assert ctrl.hot_water.demand is False  # 56.5 already above the new target
    assert ctrl.config["hot_water"]["enabled"] is True  # other settings kept


async def test_hot_water_boxes_reject_bad_order(hass, calls):
    set_world(hass, millie=22.0, tank=50, schedule="on")
    ctrl = await setup(hass, hw_cfg())
    from homeassistant.exceptions import ServiceValidationError
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "number", "set_value", {"entity_id": "number.home_heat_hot_water_target", "value": 63}, blocking=True
        )  # above the 62 maximum
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "number", "set_value", {"entity_id": "number.home_heat_hot_water_top_up_below", "value": 56}, blocking=True
        )  # above top-up until 55
    assert ctrl.hot_water.cfg["target"] == 58.0


# ---------------------------------------------------------------- immersion

IMM = "switch.immersion_heater"


def imm_cfg(**im):
    return base_config(immersion={"enabled": True, "min_switch_seconds": 0, **im})


def imm_calls(calls):
    return [c.service for c in calls if c.domain == "switch" and c.data.get("entity_id") == IMM]


def at(hass, hhmm):
    from unittest.mock import patch
    h, m = map(int, hhmm.split(":"))
    fake = dt_util.now().replace(hour=h, minute=m, second=0, microsecond=0)
    return patch("custom_components.home_heat_control.immersion.dt_util.now", return_value=fake)


async def test_immersion_disabled_does_nothing(hass, calls):
    set_world(hass, millie=22.0, tank=40)
    hass.states.async_set(IMM, "off")
    with at(hass, "12:10"):
        await setup(hass, base_config())
    assert imm_calls(calls) == []


async def test_immersion_window_heats_when_cool_and_stops_at_limit(hass, calls):
    set_world(hass, millie=22.0, tank=50)
    hass.states.async_set(IMM, "off")
    with at(hass, "12:10"):
        ctrl = await setup(hass, imm_cfg())
        assert ctrl.immersion.demand and ctrl.immersion.reason == "daily window"
        hass.states.async_set("sensor.hot_water_tank_temperature", "59.2")
        await hass.async_block_till_done()
        assert not ctrl.immersion.demand
    assert imm_calls(calls) == ["turn_on", "turn_off"]


async def test_immersion_window_skips_warm_tank_and_ends_on_time(hass, calls):
    set_world(hass, millie=22.0, tank=56)
    hass.states.async_set(IMM, "off")
    with at(hass, "12:10"):
        ctrl = await setup(hass, imm_cfg())
        assert not ctrl.immersion.demand
        hass.states.async_set("sensor.hot_water_tank_temperature", "50")
        await hass.async_block_till_done()
        assert ctrl.immersion.demand
    with at(hass, "13:01"):
        ctrl.immersion.evaluate()
        assert not ctrl.immersion.demand


async def test_immersion_boost_and_lost_sensor(hass, calls):
    set_world(hass, millie=22.0, tank=50)
    hass.states.async_set(IMM, "off")
    ctrl = await setup(hass, imm_cfg(window_start="02:00", window_end="02:01"))
    await hass.services.async_call(DOMAIN, "immersion_boost", {"minutes": 30}, blocking=True)
    assert ctrl.immersion.demand and ctrl.immersion.reason == "boost"
    assert hass.states.get("binary_sensor.home_heat_immersion_demand").attributes["boost_minutes_left"] == 30
    hass.states.async_set("sensor.hot_water_tank_temperature", "unavailable")
    await hass.async_block_till_done()
    assert not ctrl.immersion.demand


async def test_immersion_solar_surplus(hass, calls):
    set_world(hass, millie=22.0, tank=45)
    hass.states.async_set(IMM, "off")
    hass.states.async_set("sensor.export", "3500")
    hass.states.async_set("sensor.import", "0")
    hass.states.async_set("sensor.battery", "99")
    ctrl = await setup(hass, imm_cfg(
        window_start="02:00", window_end="02:01", solar_enabled=True,
        solar_export_sensor="sensor.export", solar_import_sensor="sensor.import",
        solar_battery_sensor="sensor.battery", solar_on_minutes=0, solar_off_minutes=0,
    ))
    assert ctrl.immersion.demand and ctrl.immersion.reason == "solar surplus"
    hass.states.async_set("sensor.import", "1500")  # now drawing from the grid
    await hass.async_block_till_done()
    assert not ctrl.immersion.demand


async def test_immersion_solar_waits_for_full_battery(hass, calls):
    set_world(hass, millie=22.0, tank=45)
    hass.states.async_set("sensor.export", "3500")
    hass.states.async_set("sensor.battery", "60")
    ctrl = await setup(hass, imm_cfg(
        window_start="02:00", window_end="02:01", solar_enabled=True,
        solar_export_sensor="sensor.export", solar_battery_sensor="sensor.battery",
        solar_on_minutes=0,
    ))
    assert not ctrl.immersion.demand


async def test_immersion_entities_exist(hass, calls):
    set_world(hass, millie=22.0, tank=50)
    await setup(hass, base_config())
    for e in ("switch.home_heat_immersion_control", "switch.home_heat_immersion_solar_surplus",
              "time.home_heat_immersion_window_start", "time.home_heat_immersion_window_end",
              "number.home_heat_immersion_start_below", "number.home_heat_immersion_stop_at",
              "binary_sensor.home_heat_immersion_demand"):
        assert hass.states.get(e) is not None, e
    assert hass.states.get("time.home_heat_immersion_window_start").state == "11:59:00"


# ---------------------------------------------------------------- on/off valves

def valve_setpoints(calls, entity="climate.millie_radiator"):
    return [
        c.data["temperature"]
        for c in calls
        if c.domain == "climate" and c.service == "set_temperature" and c.data.get("entity_id") == entity
    ]


def on_off_config(**room_extra):
    cfg = base_config()
    cfg["rooms"]["millie"].update({"control_profile": "on_off", "thermostat_offset": 3.0, **room_extra})
    return cfg


async def test_on_off_opens_fully_and_ignores_offset(hass, calls):
    set_world(hass, millie=19.0)
    await setup(hass, on_off_config())
    assert valve_setpoints(calls)[-1] == 30.0


async def test_on_off_uses_valve_max_temp(hass, calls):
    set_world(hass, millie=19.0)
    hass.states.async_set(
        "climate.millie_radiator", "auto",
        {"current_temperature": 18.0, "temperature": 5.0, "min_temp": 5.0, "max_temp": 28.0, "target_temp_step": 0.5},
    )
    await setup(hass, on_off_config())
    assert valve_setpoints(calls)[-1] == 28.0


async def test_on_off_closes_when_room_satisfied(hass, calls):
    """The 7 Nov fault: the valve read 25.7 next to the radiator and shut
    while the room sat at 21.5. With on/off only the room sensor decides."""
    set_world(hass, millie=19.0)
    ctrl = await setup(hass, on_off_config())
    assert valve_setpoints(calls)[-1] == 30.0
    hass.states.async_set("sensor.millie_temp", "22.5")
    await hass.async_block_till_done()
    assert ctrl.boiler_demand is False
    assert valve_setpoints(calls)[-1] == 5.0


async def test_on_off_closes_for_open_window(hass, calls, freezer):
    set_world(hass, millie=19.0)
    hass.states.async_set("binary_sensor.millie_window", "off")
    ctrl = await setup(hass, on_off_config(window_sensors=["binary_sensor.millie_window"]))
    assert valve_setpoints(calls)[-1] == 30.0
    hass.states.async_set("binary_sensor.millie_window", "on")
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    # Open delay is 2 minutes by default.
    freezer.tick(timedelta(minutes=3))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert valve_setpoints(calls)[-1] == 5.0


async def test_on_off_without_room_sensor_keeps_standard(hass, calls):
    set_world(hass, millie=19.0)
    ctrl = await setup(hass, on_off_config(sensor=""))
    room = ctrl.config["rooms"]["millie"]
    assert ctrl._is_on_off_room(room) is False


async def test_on_off_resends_drifted_setpoint(hass, calls, freezer):
    """A valve that lost the command is asked again, but not straight away."""
    set_world(hass, millie=19.0)
    await setup(hass, on_off_config())
    sent = len(valve_setpoints(calls))
    # The valve still shows 5 because the mock never applies the command.
    freezer.tick(timedelta(minutes=2))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert len(valve_setpoints(calls)) == sent
    freezer.tick(timedelta(minutes=4))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert len(valve_setpoints(calls)) == sent + 1
    assert valve_setpoints(calls)[-1] == 30.0
    # Once the valve reports the right setpoint nothing more is sent.
    hass.states.async_set(
        "climate.millie_radiator", "auto",
        {"current_temperature": 18.0, "temperature": 30.0, "min_temp": 5.0, "target_temp_step": 0.5},
    )
    freezer.tick(timedelta(minutes=10))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert len(valve_setpoints(calls)) == sent + 1


async def test_on_off_caps_open_at_30(hass, calls):
    set_world(hass, millie=19.0)
    hass.states.async_set(
        "climate.millie_radiator", "auto",
        {"current_temperature": 18.0, "temperature": 5.0, "min_temp": 5.0, "max_temp": 35.0, "target_temp_step": 0.5},
    )
    await setup(hass, on_off_config())
    assert valve_setpoints(calls)[-1] == 30.0


async def test_on_off_clamped_close_is_not_resent(hass, calls, freezer):
    """Antifrost holds the valve at 8 when told 5. It is still shut, so no resend."""
    set_world(hass, millie=23.0)
    await setup(hass, on_off_config())
    assert valve_setpoints(calls)[-1] == 5.0
    sent = len(valve_setpoints(calls))
    hass.states.async_set(
        "climate.millie_radiator", "auto",
        {"current_temperature": 23.5, "temperature": 8.0, "min_temp": 5.0, "target_temp_step": 0.5},
    )
    freezer.tick(timedelta(minutes=10))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert len(valve_setpoints(calls)) == sent
    # A valve that restored its own setpoint (battery change) is resent,
    # even while it reads warm next to the radiator and is shut for now.
    hass.states.async_set(
        "climate.millie_radiator", "auto",
        {"current_temperature": 26.9, "temperature": 19.5, "min_temp": 5.0, "target_temp_step": 0.5},
    )
    freezer.tick(timedelta(minutes=10))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert valve_setpoints(calls)[-1] == 5.0
    assert len(valve_setpoints(calls)) == sent + 1


async def test_options_form_replaces_window_sensor(hass, calls):
    """19 Nov: changing the kitchen window sensor in the form kept the old one."""
    set_world(hass, millie=19.0)
    hass.states.async_set("binary_sensor.window_contact", "off")
    hass.states.async_set("binary_sensor.old_lock_door", "on")
    hass.states.async_set("binary_sensor.texecom_bi_fold_doors", "off")
    cfg = base_config()
    cfg["rooms"]["millie"]["window_sensors"] = [
        "binary_sensor.window_contact",
        "binary_sensor.old_lock_door",
    ]
    await setup(hass, cfg)
    entry = hass.config_entries.async_entries(DOMAIN)[0]

    flow = await hass.config_entries.options.async_init(entry.entry_id)
    flow = await hass.config_entries.options.async_configure(
        flow["flow_id"], {"action": "rooms"}
    )
    flow = await hass.config_entries.options.async_configure(
        flow["flow_id"], {"room_action": "millie"}
    )
    defaults = {
        str(key): key.default() for key in flow["data_schema"].schema
        if callable(getattr(key, "default", None))
    }
    assert defaults["window_sensors"] == [
        "binary_sensor.window_contact",
        "binary_sensor.old_lock_door",
    ]

    defaults["window_sensors"] = [
        "binary_sensor.window_contact",
        "binary_sensor.texecom_bi_fold_doors",
    ]
    await hass.config_entries.options.async_configure(flow["flow_id"], defaults)
    await hass.async_block_till_done()

    saved = entry.data["rooms"]["millie"]
    assert saved["window_sensors"] == [
        "binary_sensor.window_contact",
        "binary_sensor.texecom_bi_fold_doors",
    ]
    assert saved["window_sensor"] == "binary_sensor.window_contact"


# ---------------------------------------------------------------- hygiene cycle

TANK = "sensor.hot_water_tank_temperature"


def alerts(calls, text):
    return [c for c in calls if c.domain == "persistent_notification" and text in c.data.get("title", "")]


async def tank_to(hass, value):
    hass.states.async_set(TANK, str(value))
    await hass.async_block_till_done()


def hyg_cfg(**hw):
    return hw_cfg(hygiene_enabled=True, min_switch_seconds=0, **hw)


async def test_hygiene_heats_holds_and_finishes(hass, calls):
    set_world(hass, millie=22.0, tank=52)
    with at(hass, "04:31"):
        ctrl = await setup(hass, hyg_cfg())
        assert ctrl.hot_water.demand and ctrl.hot_water.reason == "hygiene"
    with at(hass, "05:10"):
        await tank_to(hass, 60.2)
        assert ctrl.hot_water.demand  # carries on to just above the target
        await tank_to(hass, 61)
        assert not ctrl.hot_water.demand
    with at(hass, "05:40"):
        await tank_to(hass, 60.4)
        assert ctrl.hot_water.demand  # reheats before it drops below 60
        assert ctrl.hot_water.hygiene_hold_minutes_done() == 30
    with at(hass, "06:10"):
        await tank_to(hass, 60.8)
        assert not ctrl.hot_water.hygiene_active
        assert ctrl.hot_water.hygiene_last_success is not None
        await tank_to(hass, 56)
        assert not ctrl.hot_water.demand  # does not run twice in a day
    assert not alerts(calls, "hygiene")


async def test_hygiene_dip_restarts_hold(hass, calls):
    set_world(hass, millie=22.0, tank=60.5)
    with at(hass, "04:31"):
        ctrl = await setup(hass, hyg_cfg())
    with at(hass, "05:20"):
        await tank_to(hass, 58)
        await tank_to(hass, 60.5)
    with at(hass, "05:40"):
        ctrl.hot_water.evaluate()
        assert ctrl.hot_water.hygiene_active
        assert ctrl.hot_water.hygiene_hold_minutes_done() == 20


async def test_hygiene_failure_alerts_once(hass, calls):
    set_world(hass, millie=22.0, tank=52)
    with at(hass, "04:31"):
        ctrl = await setup(hass, hyg_cfg())
    with at(hass, "08:31"):
        await tank_to(hass, 57)
        ctrl.hot_water.evaluate()
        await hass.async_block_till_done()
        assert not ctrl.hot_water.demand
    assert len(alerts(calls, "hygiene")) == 1


async def test_hygiene_respects_hard_max_and_lost_sensor(hass, calls):
    set_world(hass, millie=22.0, tank=52)
    with at(hass, "04:31"):
        ctrl = await setup(hass, hyg_cfg())
        await tank_to(hass, 62.5)
        assert not ctrl.hot_water.demand
        await tank_to(hass, "unavailable")
        assert not ctrl.hot_water.demand
        assert ctrl.hot_water._hygiene_hold_since is None


async def test_hygiene_first_install_and_overdue(hass, calls):
    set_world(hass, millie=22.0, tank=52)
    with at(hass, "15:00"):
        ctrl = await setup(hass, hyg_cfg())
        assert not ctrl.hot_water.demand
        await hass.async_block_till_done()
        assert not alerts(calls, "hygiene")  # nothing to report on day one
        ctrl.hot_water._hygiene_cycle = ""
        ctrl.hot_water.hygiene_last_success = dt_util.now().timestamp() - 40 * 3600
        ctrl.hot_water.evaluate()
        await hass.async_block_till_done()
    assert len(alerts(calls, "hygiene")) == 1


async def test_hygiene_survives_restart(hass, calls, hass_storage):
    day = dt_util.now().date().isoformat()
    hass_storage["home_heat_control.hot_water"] = {
        "version": 1, "key": "home_heat_control.hot_water",
        "data": {"cycle": day, "last_success": dt_util.now().timestamp()},
    }
    set_world(hass, millie=22.0, tank=52)
    with at(hass, "06:30"):
        ctrl = await setup(hass, hyg_cfg())
    assert not ctrl.hot_water.hygiene_active and not ctrl.hot_water.demand


async def test_hygiene_not_run_in_watch_only(hass, calls):
    set_world(hass, millie=22.0, tank=52)
    cfg = hyg_cfg()
    cfg["watch_only"] = True
    with at(hass, "04:31"):
        ctrl = await setup(hass, cfg)
    assert not ctrl.hot_water.hygiene_active


async def test_built_in_windows(hass, calls):
    set_world(hass, millie=22.0, tank=54)
    hass.states.async_remove("schedule.hot_water_schedule")
    with at(hass, "06:00"):
        ctrl = await setup(hass, hw_cfg(min_switch_seconds=0))
        assert ctrl.hot_water.schedule_missing() and not ctrl.hot_water.demand
        for box, value in (("start", "05:30:00"), ("end", "07:00:00")):
            await hass.services.async_call(
                "time", "set_value",
                {"entity_id": f"time.home_heat_hot_water_window_1_{box}", "time": value}, blocking=True,
            )
        await hass.async_block_till_done()
        assert ctrl.hot_water.reason == "schedule" and ctrl.hot_water.demand
        assert not ctrl.hot_water.schedule_missing()
    with at(hass, "07:00"):
        await tank_to(hass, 55.5)
        assert not ctrl.hot_water.demand


async def test_hygiene_entities_exist(hass, calls):
    set_world(hass, millie=22.0, tank=52)
    await setup(hass, base_config())
    assert hass.states.get("switch.home_heat_hot_water_hygiene").state == "on"
    assert hass.states.get("time.home_heat_hot_water_hygiene_start").state == "04:30:00"
    assert hass.states.get("number.home_heat_hot_water_hygiene_target").state == "60.0"
    assert hass.states.get("number.home_heat_hot_water_hygiene_hold_time").state == "60.0"


async def test_immersion_no_power_alerts_then_clears(hass, calls):
    set_world(hass, millie=22.0, tank=50)
    hass.states.async_set(IMM, "off")
    hass.states.async_set("sensor.immersion_heater_power", "0")
    with at(hass, "12:00"):
        ctrl = await setup(hass, imm_cfg())
        ctrl.immersion.evaluate()
        assert not ctrl.immersion.power_fault
    with at(hass, "12:11"):
        ctrl.immersion.evaluate()
        ctrl.immersion.evaluate()
        await hass.async_block_till_done()
        assert ctrl.immersion.power_fault
        assert len(alerts(calls, "Immersion")) == 1
        hass.states.async_set("sensor.immersion_heater_power", "2900")
        await hass.async_block_till_done()
        assert not ctrl.immersion.power_fault


async def test_immersion_thermostat_satisfied_is_not_a_fault(hass, calls):
    set_world(hass, millie=22.0, tank=50)
    hass.states.async_set(IMM, "off")
    hass.states.async_set("sensor.immersion_heater_power", "2900")
    with at(hass, "12:00"):
        ctrl = await setup(hass, imm_cfg())
        ctrl.immersion.evaluate()
    with at(hass, "12:30"):
        hass.states.async_set("sensor.immersion_heater_power", "0")
        await hass.async_block_till_done()
        assert not ctrl.immersion.power_fault
