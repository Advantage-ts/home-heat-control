"""Underfloor heating zones for Home Heat Control.

Kitchen and dining underfloor heating on a mixing valve pump pack with no
bypass. Each zone has normally closed thermal actuators (about 3 minutes to
open) on Zigbee relays, and one pump relay serves every zone. A zone follows
its Home Heat room: it calls while that room is heating.

Order of work
-------------
Start: a zone calls, so its actuators open. The pump starts once a calling
zone has had an actuator relay on for `open_seconds`. The boiler is called by
the room as for any other room.

Stop: the boiler goes off first (when no room calls). The pump stops once the
boiler relay is off, or after `pump_overrun_seconds` if the boiler stays on
for other rooms. Only then do the zone's actuators close. A zone that stops
while another zone is calling and open closes straight away.

Safety rules, checked on every change and every 10 seconds
-----------------------------------------------------------
1. Interlock: the pump is switched off at once unless at least one actuator
   relay has been on for `open_seconds` (a TA230 is actually open).
2. Leak: the leak sensor latches a lockout. The pump stops and every actuator
   closes, and nothing runs again until `leak_reset` is pressed with the
   sensor dry. The latch is saved, so it survives restarts. A backup lockout
   helper (the independent automations' latch) counts as a lockout too, and
   is set and cleared with ours.
3. A relay that is unavailable counts as closed (actuator) or unknown (pump).
   Actuators are never closed while the pump might be running.
4. After a restart every open timer starts again, so the pump can only start
   late, never early.
5. A heartbeat (every minute) lets an automation outside the integration shut
   the pump and actuators down if the integration stops.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from datetime import timedelta

from .const import DOMAIN, SIGNAL_DECISIONS_UPDATED, SIGNAL_ROOM_STATE_UPDATED

if TYPE_CHECKING:
    from .controller import SmartHeatingController

_LOGGER = logging.getLogger(__name__)

CONF_UFH = "ufh"
STORE_VERSION = 1
STORE_KEY = f"{DOMAIN}.ufh"

# Defaults match the house as wired on 20 Dec 2026 (Sonoff ZBMINIR2 relays,
# one per TA230 actuator plus the pump).
UFH_DEFAULTS: dict[str, Any] = {
    "enabled": False,
    "pump": "switch.ufh_pump_relay",
    "leak_sensor": "binary_sensor.ufh_manifold_leak_water_leak",
    "backup_lockout": "input_boolean.ufh_leak_lockout",
    # Empty means the integration's main boiler switch.
    "boiler_relay": "",
    "open_seconds": 180,
    "pump_overrun_seconds": 300,
    # Alert when a relay has been unavailable this long.
    "relay_offline_seconds": 120,
    "zones": {
        "dining": {
            "label": "Dining",
            "room_id": "dining",
            "enabled": True,
            "actuators": ["switch.ufh_a1_actuator", "switch.ufh_a2_actuator"],
        },
        "kitchen": {
            "label": "Kitchen",
            "room_id": "kitchen",
            "enabled": True,
            "actuators": ["switch.ufh_a3_actuator", "switch.ufh_a4_actuator"],
        },
    },
}

BAD_STATES = (STATE_UNAVAILABLE, STATE_UNKNOWN)


class UfhController:
    """Owns the underfloor heating actuator and pump relays."""

    def __init__(self, hass: HomeAssistant, main: SmartHeatingController) -> None:
        self.hass = hass
        self.main = main
        self._unsub: list[Callable[[], None]] = []
        self._store: Store = Store(hass, STORE_VERSION, STORE_KEY)
        self._loaded = False
        self.lockout: bool = False
        self.lockout_reason: str = ""
        self.status: str = "not started"
        self.reason: str = "not started"
        self.heartbeat = None
        self.zone_calls: dict[str, bool] = {}
        self.pump_wanted: bool = False
        self._open_since: dict[str, float] = {}
        self._offline_since: dict[str, float] = {}
        self._permit_lost_at: float | None = None
        self._last_sent: dict[str, tuple[bool, float]] = {}

    # ------------------------------------------------------------------
    # config
    # ------------------------------------------------------------------

    @property
    def cfg(self) -> dict[str, Any]:
        raw = self.main.config.get(CONF_UFH) or {}
        merged = dict(UFH_DEFAULTS)
        if isinstance(raw, dict):
            merged.update({k: v for k, v in raw.items() if v is not None})
        return merged

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.get("enabled"))

    def _num(self, key: str) -> float:
        try:
            return float(self.cfg[key])
        except (TypeError, ValueError):
            return float(UFH_DEFAULTS[key])

    def zones(self) -> dict[str, dict[str, Any]]:
        zones = self.cfg.get("zones") or {}
        result: dict[str, dict[str, Any]] = {}
        if isinstance(zones, dict):
            for zid, zone in zones.items():
                if not isinstance(zone, dict):
                    continue
                acts = [
                    a for a in (zone.get("actuators") or [])
                    if isinstance(a, str) and a.startswith(("switch.", "input_boolean."))
                ]
                result[str(zid)] = {**zone, "actuators": acts}
        return result

    def all_actuators(self) -> list[str]:
        seen: list[str] = []
        for zone in self.zones().values():
            for a in zone["actuators"]:
                if a not in seen:
                    seen.append(a)
        return seen

    def room_has_zone(self, room_id: str) -> bool:
        """True if an enabled zone follows this room, so it may call the boiler."""
        if not self.enabled:
            return False
        return any(
            z.get("room_id") == room_id and z.get("enabled", True) and z["actuators"]
            for z in self.zones().values()
        )

    def _entity(self, key: str) -> str:
        value = self.cfg.get(key)
        return value if isinstance(value, str) else ""

    def _boiler_relay(self) -> str:
        relay = self._entity("boiler_relay")
        if relay:
            return relay
        return str(self.main.config.get("main_switch") or "")

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------

    async def async_start(self) -> None:
        self.async_stop_listeners()
        if not self._loaded:
            data = await self._store.async_load() or {}
            self.lockout = bool(data.get("lockout"))
            self.lockout_reason = str(data.get("reason") or "")
            self._loaded = True
        watch = [
            e for e in (
                self._entity("pump"),
                self._entity("leak_sensor"),
                self._entity("backup_lockout"),
                self._boiler_relay(),
                *self.all_actuators(),
            ) if e
        ]
        if watch:
            self._unsub.append(
                async_track_state_change_event(self.hass, watch, self._on_state_change)
            )
        self._unsub.append(
            async_dispatcher_connect(
                self.hass, SIGNAL_ROOM_STATE_UPDATED, self._on_rooms_updated
            )
        )
        self._unsub.append(
            async_track_time_interval(self.hass, self._on_tick, timedelta(seconds=10))
        )
        self._unsub.append(
            async_track_time_change(self.hass, self._on_heartbeat, second=5)
        )
        self._beat()
        self.evaluate()

    def async_stop_listeners(self) -> None:
        for unsub in self._unsub:
            try:
                unsub()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Error removing UFH listener")
        self._unsub.clear()

    def reconfigure(self) -> None:
        self.hass.async_create_task(self.async_start())

    @callback
    def _on_state_change(self, event: Event) -> None:
        self.evaluate()

    @callback
    def _on_rooms_updated(self, *_: Any) -> None:
        self.evaluate()

    @callback
    def _on_tick(self, now) -> None:
        self.evaluate()

    @callback
    def _on_heartbeat(self, now) -> None:
        self._beat()

    def _beat(self) -> None:
        self.heartbeat = dt_util.utcnow().replace(microsecond=0)
        async_dispatcher_send(self.hass, SIGNAL_DECISIONS_UPDATED)

    # ------------------------------------------------------------------
    # leak lockout
    # ------------------------------------------------------------------

    def _save(self) -> None:
        self._store.async_delay_save(
            lambda: {"lockout": self.lockout, "reason": self.lockout_reason}, 1
        )

    def _latch(self, reason: str) -> None:
        if not self.lockout:
            self.lockout = True
            self.lockout_reason = reason
            self._save()
            self.main._record("ufh", f"UFH locked out: {reason}")
        backup = self._entity("backup_lockout")
        st = self.hass.states.get(backup) if backup else None
        if st is not None and st.state == "off":
            self.hass.async_create_task(
                self.hass.services.async_call(
                    backup.split(".", 1)[0], "turn_on", {"entity_id": backup},
                    blocking=False,
                )
            )
        self.main.alert(
            "ufh_leak",
            "Leak under the UFH manifold",
            "Water detected under the kitchen manifold. The UFH pump is stopped "
            "and all actuators are closing. Locked out until you press UFH leak "
            "reset.",
            critical=True,
        )

    def leak_reset(self) -> bool:
        """Clear the lockout if the leak sensor reads dry. Returns success."""
        sensor = self._entity("leak_sensor")
        st = self.hass.states.get(sensor) if sensor else None
        if sensor and (st is None or st.state != "off"):
            self.main._record("ufh", "UFH leak reset refused: leak sensor is not dry")
            self.main.clear_alert("ufh_reset_refused")
            self.main.alert(
                "ufh_reset_refused",
                "UFH leak lockout NOT reset",
                "The leak sensor under the manifold is still wet or not "
                "reporting, so the lockout stays on.",
            )
            return False
        self.main.clear_alert("ufh_reset_refused")
        self.lockout = False
        self.lockout_reason = ""
        self._save()
        backup = self._entity("backup_lockout")
        bst = self.hass.states.get(backup) if backup else None
        if bst is not None and bst.state == "on":
            self.hass.async_create_task(
                self.hass.services.async_call(
                    backup.split(".", 1)[0], "turn_off", {"entity_id": backup},
                    blocking=False,
                )
            )
        self.main.clear_alert("ufh_leak", "UFH leak lockout reset")
        self.evaluate()
        return True

    # ------------------------------------------------------------------
    # decision
    # ------------------------------------------------------------------

    def _state(self, entity_id: str) -> str | None:
        st = self.hass.states.get(entity_id) if entity_id else None
        return None if st is None else st.state

    def _room_calls(self, room_id: str) -> bool:
        if not getattr(self.main, "_enabled", True):
            return False
        if self.main._is_cooling_active():
            return False
        rs = self.main._last_room_states.get(room_id) or {}
        return (
            rs.get("state") == "heating"
            and not rs.get("pause_active")
            and not rs.get("boiler_block_reason")
        )

    def _track_offline(self, entity_id: str, now_ts: float, what: str) -> None:
        state = self._state(entity_id)
        key = f"ufh_offline_{entity_id}"
        if state is None or state in BAD_STATES:
            since = self._offline_since.setdefault(entity_id, now_ts)
            if now_ts - since >= self._num("relay_offline_seconds"):
                self.main.alert(
                    key,
                    f"UFH {what} offline",
                    f"{entity_id} has been {state or 'missing'} for "
                    f"{int((now_ts - since) // 60)} min. "
                    + ("The pump might still be running, so the actuators are "
                       "being kept open." if what == "pump relay" else
                       "It counts as closed."),
                )
        else:
            self._offline_since.pop(entity_id, None)
            self.main.clear_alert(key, f"{entity_id} back online")

    def evaluate(self) -> None:
        now_ts = dt_util.now().timestamp()
        if not self.enabled:
            if self.status != "disabled":
                self.status = self.reason = "disabled"
                self.zone_calls = {}
                async_dispatcher_send(self.hass, SIGNAL_DECISIONS_UPDATED)
            return

        cfg = self.cfg
        pump = self._entity("pump")
        zones = self.zones()
        actuators = self.all_actuators()
        open_s = self._num("open_seconds")

        # Leak and lockout.
        leak_state = self._state(self._entity("leak_sensor"))
        if leak_state == "on":
            self._latch("leak detected")
        backup_on = self._state(self._entity("backup_lockout")) == "on"
        locked = self.lockout or backup_on
        if leak_state in BAD_STATES or (self._entity("leak_sensor") and leak_state is None):
            self.main.alert(
                "ufh_leak_sensor_offline",
                "UFH leak sensor offline",
                "The leak sensor under the manifold is not reporting, so a leak "
                "would not be noticed. Heating carries on.",
            )
        elif leak_state is not None:
            self.main.clear_alert("ufh_leak_sensor_offline")

        # Open timers: restart whenever a relay is not seen on.
        for act in actuators:
            if self._state(act) == "on":
                self._open_since.setdefault(act, now_ts)
            else:
                self._open_since.pop(act, None)
            self._track_offline(act, now_ts, "actuator relay")
        if pump:
            self._track_offline(pump, now_ts, "pump relay")

        def is_open(act: str) -> bool:
            since = self._open_since.get(act)
            return since is not None and now_ts - since >= open_s

        def zone_open(zone: dict[str, Any]) -> bool:
            return any(is_open(a) for a in zone["actuators"])

        calls: dict[str, bool] = {}
        for zid, zone in zones.items():
            calls[zid] = (
                not locked
                and bool(zone.get("enabled", True))
                and bool(zone["actuators"])
                and self._room_calls(str(zone.get("room_id") or ""))
            )
        if calls != self.zone_calls:
            changed = [z for z in calls if calls[z] != self.zone_calls.get(z)]
            for zid in changed:
                self.main._record(
                    "ufh",
                    f"UFH {zones[zid].get('label', zid)} {'calling' if calls[zid] else 'stopped'}",
                )
        self.zone_calls = calls

        any_open = any(is_open(a) for a in actuators)
        calling_open = any(calls[z] and zone_open(zones[z]) for z in zones)
        pump_state = self._state(pump)
        pump_maybe_on = pump_state != "off"
        boiler_state = self._state(self._boiler_relay())
        boiler_maybe_on = boiler_state != "off" if self._boiler_relay() else False

        # Pump decision.
        if locked:
            want_pump, reason = False, "locked out: " + (self.lockout_reason or "backup lockout on")
        elif not any_open:
            want_pump, reason = False, "interlock: no actuator open"
        elif calling_open:
            want_pump, reason = True, "zone calling and open"
        elif pump_maybe_on and boiler_maybe_on:
            if self._permit_lost_at is None:
                self._permit_lost_at = now_ts
            if now_ts - self._permit_lost_at < self._num("pump_overrun_seconds"):
                want_pump, reason = True, "overrun until the boiler stops"
            else:
                want_pump, reason = False, "overrun time up"
        else:
            want_pump, reason = False, "no zone calling"
        if calling_open:
            self._permit_lost_at = None
        if pump:
            self._drive(pump, want_pump, now_ts)
        self.pump_wanted = want_pump

        # Actuators: open on call; close only once the pump is off, or while
        # another zone is calling and open; close everything when locked.
        pump_off = pump_state == "off" and not want_pump
        opening, closing_held = [], []
        for zid, zone in zones.items():
            other_open = any(
                calls[o] and zone_open(zones[o]) for o in zones if o != zid
            )
            for act in zone["actuators"]:
                if locked:
                    self._drive(act, False, now_ts)
                elif calls[zid]:
                    if not is_open(act):
                        opening.append(zid)
                    self._drive(act, True, now_ts)
                elif pump_off or other_open:
                    self._drive(act, False, now_ts)
                elif self._state(act) == "on":
                    closing_held.append(zid)

        if locked:
            status = "locked out"
        elif want_pump:
            status = "overrun" if reason.startswith("overrun") else "pumping"
        elif closing_held:
            status = "stopping"
        elif opening or any(calls.values()):
            status = "opening"
        else:
            status = "idle"
        if status != self.status or reason != self.reason:
            self.status, self.reason = status, reason
            async_dispatcher_send(self.hass, SIGNAL_DECISIONS_UPDATED)

    def _drive(self, entity_id: str, turn_on: bool, now_ts: float) -> None:
        """Send a relay command when it differs from the relay, at most every
        30 s for the same command. A change of direction goes at once."""
        domain = entity_id.split(".", 1)[0]
        service = "turn_on" if turn_on else "turn_off"
        if self.main.is_watch_only():
            last = self.main._desired_targets.get(entity_id)
            if last is None or (last >= 0.5) != turn_on:
                self.main._desired_targets[entity_id] = 1.0 if turn_on else 0.0
                self.main._call(domain, service, {"entity_id": entity_id})
            return
        state = self._state(entity_id)
        if state in ("on", "off") and (state == "on") == turn_on:
            return
        last = self._last_sent.get(entity_id)
        if last is not None and last[0] == turn_on and now_ts - last[1] < 30:
            return
        self._last_sent[entity_id] = (turn_on, now_ts)
        self.main._call(domain, service, {"entity_id": entity_id})

    # ------------------------------------------------------------------
    # status for the sensor
    # ------------------------------------------------------------------

    def attributes(self) -> dict[str, Any]:
        now_ts = dt_util.now().timestamp()
        zones = {}
        for zid, zone in self.zones().items():
            zones[zid] = {
                "label": zone.get("label", zid),
                "room_id": zone.get("room_id"),
                "calling": self.zone_calls.get(zid, False),
                "actuators": {
                    a: {
                        "state": self._state(a),
                        "open_for_s": (
                            int(now_ts - self._open_since[a])
                            if a in self._open_since else 0
                        ),
                    }
                    for a in zone["actuators"]
                },
            }
        return {
            "reason": self.reason,
            "pump": self._entity("pump"),
            "pump_state": self._state(self._entity("pump")),
            "pump_wanted": self.pump_wanted,
            "leak_lockout": self.lockout,
            "lockout_reason": self.lockout_reason,
            "zones": zones,
            "watch_only": self.main.is_watch_only(),
        }
