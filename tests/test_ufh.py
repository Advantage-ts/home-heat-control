"""Underfloor heating zones, the pump interlock, the leak latch, offline
radiator valves and overheat protection."""
from __future__ import annotations

from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from .test_controller import BOILER, base_config, calls, room, set_world, setup  # noqa: F401

PUMP = "switch.ufh_pump_relay"
A1, A2, A3, A4 = (f"switch.ufh_a{i}_actuator" for i in range(1, 5))
LEAK = "binary_sensor.ufh_manifold_leak_water_leak"
BACKUP = "input_boolean.ufh_leak_lockout"


@pytest.fixture
async def booleans(hass: HomeAssistant, calls):  # noqa: F811
    """input_boolean services that just set the state."""
    async def _set(call: ServiceCall) -> None:
        calls.append(call)
        hass.states.async_set(call.data["entity_id"], "on" if call.service == "turn_on" else "off")

    for service in ("turn_on", "turn_off"):
        hass.services.async_register("input_boolean", service, _set)
    hass.services.async_register("persistent_notification", "dismiss", lambda c: None)
    return calls


def ufh_world(hass, dining=19.0, leak="off"):
    set_world(hass, millie=22.0)  # Millie satisfied unless a test says otherwise
    hass.states.async_set("sensor.dining_temp", str(dining))
    for e in (PUMP, A1, A2, A3, A4):
        hass.states.async_set(e, "off")
    hass.states.async_set(LEAK, leak)
    hass.states.async_set(BACKUP, "off")


def ufh_cfg(**ufh):
    cfg = base_config(ufh={"enabled": True, **ufh})
    cfg["rooms"]["dining"] = room("Dining", "sensor.dining_temp")
    return cfg


def relay_calls(calls, entity):
    return [c.service for c in calls if c.domain == "switch" and c.data.get("entity_id") == entity]


def order(calls):
    return [
        (c.service, c.data.get("entity_id"))
        for c in calls
        if c.domain == "switch"
    ]


async def advance(hass, freezer, **kw):
    freezer.tick(timedelta(**kw))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()


async def test_zone_opens_then_pump_after_three_minutes(hass, booleans, freezer):
    ufh_world(hass)
    ctrl = await setup(hass, ufh_cfg())
    assert relay_calls(booleans, A1) == ["turn_on"]
    assert relay_calls(booleans, A2) == ["turn_on"]
    assert relay_calls(booleans, A3) == []  # kitchen is not a room here
    assert ctrl.boiler_demand is True  # dining has no TRV but its zone counts
    await advance(hass, freezer, minutes=2)
    assert relay_calls(booleans, PUMP) == []
    await advance(hass, freezer, seconds=70)
    assert relay_calls(booleans, PUMP) == ["turn_on"]
    assert ctrl.ufh.status == "pumping"


async def test_interlock_stops_pump_with_actuators_closed(hass, booleans, freezer):
    ufh_world(hass, dining=23.0)  # nothing calling
    await setup(hass, ufh_cfg())
    hass.states.async_set(PUMP, "on")  # someone turns it on by hand
    await hass.async_block_till_done()
    assert relay_calls(booleans, PUMP) == ["turn_off"]


async def test_interlock_waits_for_actuator_to_open(hass, booleans, freezer):
    ufh_world(hass, dining=23.0)
    await setup(hass, ufh_cfg())
    hass.states.async_set(A1, "on")
    hass.states.async_set(PUMP, "on")
    await hass.async_block_till_done()
    # A-1 only just switched on, so the TA230 is still closed.
    assert relay_calls(booleans, PUMP) == ["turn_off"]


async def test_shutdown_order_boiler_pump_actuators(hass, booleans, freezer):
    ufh_world(hass)
    ctrl = await setup(hass, ufh_cfg())
    await advance(hass, freezer, minutes=4)
    assert hass.states.get(PUMP).state == "on"
    booleans.clear()
    hass.states.async_set("sensor.dining_temp", "23.0")  # room warm
    await hass.async_block_till_done()
    await advance(hass, freezer, seconds=20)
    seq = order(booleans)
    assert seq.index(("turn_off", BOILER)) < seq.index(("turn_off", PUMP))
    assert seq.index(("turn_off", PUMP)) < seq.index(("turn_off", A1))
    assert hass.states.get(A1).state == "off"
    assert ctrl.ufh.status == "idle"


async def test_pump_overrun_while_boiler_stays_on(hass, booleans, freezer):
    ufh_world(hass)
    hass.states.async_set("sensor.millie_temp", "18.0")  # Millie keeps the boiler on
    ctrl = await setup(hass, ufh_cfg())
    await advance(hass, freezer, minutes=4)
    hass.states.async_set("sensor.dining_temp", "23.0")
    await hass.async_block_till_done()
    await advance(hass, freezer, minutes=2)
    assert hass.states.get(PUMP).state == "on"
    assert hass.states.get(A1).state == "on"
    assert ctrl.ufh.status == "overrun"
    await advance(hass, freezer, minutes=4)
    assert hass.states.get(PUMP).state == "off"
    await advance(hass, freezer, seconds=20)
    assert hass.states.get(A1).state == "off"
    assert hass.states.get(BOILER).state == "on"


async def test_leak_latches_until_reset_when_dry(hass, booleans, freezer):
    ufh_world(hass)
    ctrl = await setup(hass, ufh_cfg())
    await advance(hass, freezer, minutes=4)
    hass.states.async_set(LEAK, "on")
    await hass.async_block_till_done()
    assert ctrl.ufh.lockout is True
    assert hass.states.get(PUMP).state == "off"
    assert hass.states.get(A1).state == "off"
    assert hass.states.get(BACKUP).state == "on"
    assert any(
        c.domain == "persistent_notification" and "Leak" in c.data.get("title", "")
        for c in booleans
    )
    # Dry sensor alone does not clear it, and the room still calls.
    hass.states.async_set(LEAK, "off")
    await advance(hass, freezer, minutes=5)
    assert hass.states.get(A1).state == "off"
    # Reset while wet is refused.
    hass.states.async_set(LEAK, "on")
    await hass.async_block_till_done()
    assert ctrl.ufh.leak_reset() is False
    assert ctrl.ufh.lockout is True
    # Dry, then reset: zone opens again.
    hass.states.async_set(LEAK, "off")
    await hass.services.async_call("home_heat_control", "ufh_leak_reset", {}, blocking=True)
    await hass.async_block_till_done()
    assert ctrl.ufh.lockout is False
    assert hass.states.get(BACKUP).state == "off"
    assert hass.states.get(A1).state == "on"


async def test_backup_lockout_also_stops_everything(hass, booleans, freezer):
    ufh_world(hass)
    await setup(hass, ufh_cfg())
    await advance(hass, freezer, minutes=4)
    hass.states.async_set(BACKUP, "on")
    await hass.async_block_till_done()
    assert hass.states.get(PUMP).state == "off"
    assert hass.states.get(A1).state == "off"


async def test_lockout_survives_restart(hass, booleans, freezer, hass_storage):
    ufh_world(hass, leak="on")
    ctrl = await setup(hass, ufh_cfg())
    assert ctrl.ufh.lockout is True
    await advance(hass, freezer, seconds=5)
    assert hass_storage["home_heat_control.ufh"]["data"]["lockout"] is True


async def test_pump_relay_offline_keeps_actuators_open(hass, booleans, freezer):
    ufh_world(hass)
    ctrl = await setup(hass, ufh_cfg())
    await advance(hass, freezer, minutes=4)
    # The pump relay drops off Zigbee: commands no longer change it.
    async def _deaf(call: ServiceCall) -> None:
        booleans.append(call)
        entity = call.data.get("entity_id")
        if entity != PUMP:
            hass.states.async_set(entity, "on" if call.service == "turn_on" else "off")

    for service in ("turn_on", "turn_off"):
        hass.services.async_register("switch", service, _deaf)
    hass.states.async_set(PUMP, "unavailable")
    hass.states.async_set("sensor.dining_temp", "23.0")
    await hass.async_block_till_done()
    await advance(hass, freezer, minutes=3)
    assert hass.states.get(A1).state == "on"
    assert ctrl.ufh.status == "stopping"
    assert any(
        c.domain == "persistent_notification" and "pump relay offline" in c.data.get("title", "")
        for c in booleans
    )


async def test_disabled_ufh_touches_nothing(hass, booleans, freezer):
    ufh_world(hass)
    ctrl = await setup(hass, ufh_cfg(enabled=False))
    hass.states.async_set(PUMP, "on")
    await advance(hass, freezer, minutes=4)
    assert relay_calls(booleans, PUMP) == []
    assert relay_calls(booleans, A1) == []
    assert ctrl.ufh.status == "disabled"
    # And a room with no valve and no zone may not call the boiler.
    assert ctrl.boiler_blocked_rooms == {"Dining": "no radiator valve"}


async def test_watch_only_sends_no_ufh_commands(hass, booleans, freezer):
    ufh_world(hass)
    cfg = ufh_cfg()
    cfg["watch_only"] = True
    ctrl = await setup(hass, cfg)
    assert relay_calls(booleans, A1) == []
    assert any("ufh_a1_actuator" in d["message"] for d in ctrl.decisions)


async def test_heartbeat_ticks(hass, booleans, freezer):
    ufh_world(hass)
    ctrl = await setup(hass, ufh_cfg())
    first = ctrl.ufh.heartbeat
    await advance(hass, freezer, minutes=1)
    assert ctrl.ufh.heartbeat > first
    assert hass.states.get("sensor.home_heat_heartbeat").state != "unknown"


# ---------------------------------------------------------- radiator valves

async def test_offline_valve_alerts_and_stops_calling(hass, booleans, freezer):
    set_world(hass, millie=18.0)
    hass.states.async_set("climate.millie_radiator", "unavailable")
    ctrl = await setup(hass, base_config())
    assert ctrl.offline_valves == {}  # could just be a restart: wait
    await advance(hass, freezer, minutes=11)
    assert ctrl.boiler_demand is False
    assert ctrl.boiler_blocked_rooms == {"Millie": "radiator valve offline"}
    assert "climate.millie_radiator" in ctrl.offline_valves
    assert any(
        c.domain == "persistent_notification" and c.data.get("title") == "Radiator valve offline"
        for c in booleans
    )


def probes(calls, valve="climate.millie_radiator"):
    return [c.data["temperature"] for c in calls
            if c.domain == "climate" and c.service == "set_temperature"
            and c.data.get("entity_id") == valve]


def answering_trvs(hass, calls):
    """TRVs that report a new setpoint back, like a reachable Zigbee valve."""
    async def _answer(call: ServiceCall) -> None:
        calls.append(call)
        st = hass.states.get(call.data["entity_id"])
        hass.states.async_set(st.entity_id, st.state,
                              {**st.attributes, "temperature": call.data["temperature"]})
    hass.services.async_register("climate", "set_temperature", _answer)


async def test_quiet_valve_is_checked_before_offline(hass, booleans, freezer):
    """A quiet valve is nudged first; it is only offline if it does not answer."""
    set_world(hass, millie=18.0)
    ctrl = await setup(hass, base_config(valve_offline_minutes=60))
    assert ctrl.boiler_demand is True
    await advance(hass, freezer, minutes=61)
    assert probes(booleans)[-1] == 5.5  # nudged one step, still shut
    assert ctrl.offline_valves == {}
    assert ctrl.boiler_demand is True
    await advance(hass, freezer, minutes=11)
    assert ctrl.offline_valves == {"climate.millie_radiator": "not answering"}
    assert ctrl.boiler_demand is False
    assert probes(booleans)[-1] != 5.5  # Home Heat's own setpoint put back
    # It reports again: back online.
    hass.states.async_set("climate.millie_radiator", "auto",
                          {"current_temperature": 18.5, "temperature": 5.0, "min_temp": 5.0})
    await advance(hass, freezer, minutes=1)
    assert ctrl.offline_valves == {}
    assert ctrl.boiler_demand is True


async def test_quiet_valve_that_answers_stays_online(hass, booleans, freezer):
    set_world(hass, millie=18.0)
    answering_trvs(hass, booleans)
    ctrl = await setup(hass, base_config(valve_offline_minutes=60))
    await advance(hass, freezer, minutes=61)
    await advance(hass, freezer, minutes=11)
    assert ctrl.offline_valves == {}
    assert ctrl.valve_checks["climate.millie_radiator"] == "answered"
    assert ctrl.boiler_demand is True


async def test_watch_only_quiet_valve_counts_as_offline(hass, booleans, freezer):
    set_world(hass, millie=18.0)
    ctrl = await setup(hass, base_config(valve_offline_minutes=60, watch_only=True))
    await advance(hass, freezer, minutes=61)
    assert ctrl.offline_valves["climate.millie_radiator"].startswith("silent")
    assert probes(booleans) == []


def two_rooms(**extra):
    cfg = base_config(**extra)
    cfg["rooms"]["office"] = room("Office", "sensor.office_temp", "climate.office_radiator")
    return cfg


def office(hass, temp):
    hass.states.async_set("sensor.office_temp", str(temp))
    hass.states.async_set(
        "climate.office_radiator", "auto",
        {"current_temperature": 18.0, "temperature": 5.0, "min_temp": 5.0, "target_temp_step": 0.5},
    )


async def test_overheat_through_offline_valve_holds_boiler(hass, booleans, freezer):
    """Friday 18 Dec: Millie's TRV dropped off and other rooms kept the boiler
    running into its open valve."""
    set_world(hass, millie=25.0)
    office(hass, 18.0)  # office calls for heat
    hass.states.async_set("climate.millie_radiator", "unavailable")
    ctrl = await setup(hass, two_rooms())
    await advance(hass, freezer, minutes=11)
    assert ctrl.boiler_demand is False
    assert ctrl.boiler_reason.startswith("overheat protection: Millie")
    # Cooling below trip point minus 1 C releases it.
    hass.states.async_set("sensor.millie_temp", "23.5")
    await advance(hass, freezer, minutes=1)
    assert ctrl.boiler_demand is False
    hass.states.async_set("sensor.millie_temp", "22.9")
    await advance(hass, freezer, minutes=1)
    assert ctrl.boiler_demand is True


async def test_overheat_protection_can_be_turned_off(hass, booleans, freezer):
    set_world(hass, millie=25.0)
    office(hass, 18.0)
    hass.states.async_set("climate.millie_radiator", "unavailable")
    ctrl = await setup(hass, two_rooms(overheat_blocks_boiler=False))
    await advance(hass, freezer, minutes=11)
    assert ctrl.boiler_demand is True
    assert "Millie" in ctrl.overheat_rooms


async def test_warm_room_with_closed_valve_does_not_block(hass, booleans, freezer):
    set_world(hass, millie=25.0)  # sun on the sensor, valve closed and online
    office(hass, 18.0)
    ctrl = await setup(hass, two_rooms())
    assert ctrl.overheat_rooms == {}
    assert ctrl.boiler_demand is True


async def test_valve_still_heating_while_room_idle_counts(hass, booleans, freezer):
    set_world(hass, millie=25.0)
    office(hass, 18.0)
    hass.states.async_set(
        "climate.millie_radiator", "heat",
        {"current_temperature": 30.0, "temperature": 30.0, "hvac_action": "heating", "min_temp": 5.0},
    )
    ctrl = await setup(hass, two_rooms())
    assert ctrl.overheat_rooms == {}  # give it time to close first
    await advance(hass, freezer, minutes=16)
    # Keep it stuck open: the mock does not move the valve.
    hass.states.async_set(
        "climate.millie_radiator", "heat",
        {"current_temperature": 30.0, "temperature": 30.0, "hvac_action": "heating", "min_temp": 5.0},
    )
    await advance(hass, freezer, minutes=1)
    assert "Millie" in ctrl.overheat_rooms
    assert ctrl.boiler_demand is False


async def test_overheating_room_checks_its_valve(hass, booleans, freezer):
    """The overheat watchdog: a hot room gets its TRV checked; no answer holds
    the boiler off."""
    set_world(hass, millie=25.0)
    office(hass, 18.0)
    ctrl = await setup(hass, two_rooms())
    await advance(hass, freezer, minutes=1)
    assert 5.5 not in probes(booleans)  # not straight after a start
    await advance(hass, freezer, minutes=10)
    assert 5.5 in probes(booleans)
    assert ctrl.boiler_demand is True  # still waiting for the answer
    await advance(hass, freezer, minutes=11)
    assert "Millie" in ctrl.overheat_rooms
    assert ctrl.boiler_demand is False
    assert ctrl.boiler_reason.startswith("overheat protection: Millie")


async def test_overheating_room_with_answering_valve_keeps_heating(hass, booleans, freezer):
    set_world(hass, millie=25.0)
    office(hass, 18.0)
    answering_trvs(hass, booleans)
    ctrl = await setup(hass, two_rooms())
    await advance(hass, freezer, minutes=11)
    await advance(hass, freezer, minutes=11)
    assert ctrl.overheat_rooms == {}
    assert ctrl.boiler_demand is True
    assert ctrl.valve_checks["climate.millie_radiator"] == "answered"
    # Checked at most once an hour.
    await advance(hass, freezer, minutes=30)
    checks = [d for d in ctrl.decisions
              if d["kind"] == "valve_check" and d["message"].startswith("Checking")]
    assert len(checks) == 1


async def test_restart_blip_raises_no_valve_alert(hass, booleans, freezer):
    """After an HA restart Zigbee valves are unavailable, then unknown, for a
    minute or so. That must not raise alerts or block rooms."""
    set_world(hass, millie=18.0)
    hass.states.async_set("climate.millie_radiator", "unavailable")
    ctrl = await setup(hass, base_config())
    await advance(hass, freezer, seconds=10)
    hass.states.async_set("climate.millie_radiator", "unknown")
    await advance(hass, freezer, seconds=30)
    set_world(hass, millie=18.0)  # valve state back
    await advance(hass, freezer, minutes=15)
    assert ctrl.offline_valves == {}
    assert ctrl.boiler_demand is True
    assert not any(
        c.domain == "persistent_notification" and c.data.get("title") == "Radiator valve offline"
        for c in booleans
    )
    # A valve that later drops off for good is still caught after 10 minutes.
    hass.states.async_set("climate.millie_radiator", "unavailable")
    await advance(hass, freezer, minutes=5)
    assert ctrl.offline_valves == {}
    await advance(hass, freezer, minutes=6)
    assert "climate.millie_radiator" in ctrl.offline_valves


async def test_night_setback_is_not_overheating(hass, booleans, freezer):
    """22:30 on 20 Dec: the target dropped to the night value while a valve
    was still open from heating. A setback is not a fault."""
    set_world(hass, millie=18.0)
    office(hass, 18.0)
    ctrl = await setup(hass, two_rooms())
    await advance(hass, freezer, minutes=20)
    assert ctrl.boiler_demand is True  # Millie heating, valve open
    hass.states.async_set(
        "climate.millie_radiator", "heat",
        {"current_temperature": 22.0, "temperature": 30.0, "hvac_action": "heating", "min_temp": 5.0},
    )
    hass.states.async_set("sensor.millie_temp", "25.0")  # room now well above target
    await advance(hass, freezer, minutes=1)
    assert ctrl.overheat_rooms == {}
    # The valve closes within a few minutes as normal: still nothing.
    hass.states.async_set(
        "climate.millie_radiator", "auto",
        {"current_temperature": 22.0, "temperature": 5.0, "hvac_action": "idle", "min_temp": 5.0},
    )
    await advance(hass, freezer, minutes=20)
    assert ctrl.overheat_rooms == {}
    assert not any(
        c.domain == "persistent_notification" and "overheating" in str(c.data.get("title"))
        for c in booleans
    )
