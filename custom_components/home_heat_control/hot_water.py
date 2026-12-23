"""Hot water control for Home Heat Control.

Replaces the old setup of a generic thermostat plus three automations
(follow schedule, boost button, top-up below 49 C) with one controller that
owns the hot water relay, so nothing else can leave it switched on.

Rules, in order of priority:
1. Hot water disabled in config: the relay is not touched at all.
2. No tank reading: relay off.
3. Tank at or above the hard maximum: relay off.
4. Run limit reached: relay off for the rest period, with an alert.
5. Boost active: heat until the boost target or the boost time runs out.
6. Daily hygiene cycle: once a day from hygiene_time, heat the tank to
   hygiene_target and keep it there for hygiene_hold_minutes without a break
   (legionella control). An alert is sent if that is not done within
   hygiene_timeout_minutes.
7. Schedule on (the built-in windows, or the schedule entity if there is one):
   heat below restart_below, stop at target.
8. Schedule off: heat only if the tank falls below topup_below, and stop at
   topup_until.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, time as dt_time, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import SIGNAL_DECISIONS_UPDATED

if TYPE_CHECKING:
    from .controller import SmartHeatingController

_LOGGER = logging.getLogger(__name__)

CONF_HOT_WATER = "hot_water"
STORE_KEY = "home_heat_control.hot_water"
STORE_VERSION = 1
# How long without a completed hygiene cycle before a missed one is reported.
HYGIENE_OVERDUE_HOURS = 36

# Defaults match the automations in use on 28 Oct 2026.
HOT_WATER_DEFAULTS: dict[str, Any] = {
    "enabled": False,
    "relay": "switch.central_heating_relay_l2",
    "sensor": "sensor.hot_water_tank_temperature",
    "schedule": "schedule.hot_water_schedule",
    "boost_button": "input_button.hot_water_boost",
    "target": 58.0,
    "restart_below": 57.0,
    "boost_target": 60.0,
    "boost_minutes": 60,
    "topup_below": 49.0,
    "topup_until": 55.0,
    "max_temp": 62.0,
    "max_run_minutes": 120,
    "rest_minutes": 20,
    "min_switch_seconds": 120,
    # Built-in heating windows. A window with the same start and end is off.
    "window1_start": "00:00",
    "window1_end": "00:00",
    "window2_start": "00:00",
    "window2_end": "00:00",
    # Daily legionella control cycle.
    "hygiene_enabled": True,
    "hygiene_time": "04:30",
    "hygiene_target": 60.0,
    "hygiene_hold_minutes": 60,
    "hygiene_timeout_minutes": 240,
}


def parse_time(value: Any, fallback: Any) -> dt_time:
    for candidate in (value, fallback):
        try:
            parts = str(candidate).split(":")
            return dt_time(int(parts[0]), int(parts[1]))
        except (TypeError, ValueError, IndexError):
            continue
    return dt_time(0, 0)


class HotWaterController:
    """Owns the hot water relay."""

    def __init__(self, hass: HomeAssistant, main: SmartHeatingController) -> None:
        self.hass = hass
        self.main = main
        self._unsub: list[Callable[[], None]] = []
        self.demand: bool = False
        self.reason: str = "not started"
        self.boost_until: float = 0.0
        self._heating: bool = False
        self._on_since: float | None = None
        self._rest_until: float = 0.0
        self._changed_at: float = 0.0
        self._last_sent_at: float = 0.0
        self._last_sent_cmd: bool | None = None
        self._store: Store = Store(hass, STORE_VERSION, STORE_KEY)
        self._loaded = False
        self.hygiene_active: bool = False
        self.hygiene_last_success: float | None = None
        self._hygiene_cycle: str = ""  # start date of the last finished cycle
        self._hygiene_hold_since: float | None = None

    # ------------------------------------------------------------------
    # config
    # ------------------------------------------------------------------

    @property
    def cfg(self) -> dict[str, Any]:
        raw = self.main.config.get(CONF_HOT_WATER) or {}
        merged = dict(HOT_WATER_DEFAULTS)
        if isinstance(raw, dict):
            merged.update({k: v for k, v in raw.items() if v is not None and v != ""})
        return merged

    def _num(self, key: str) -> float:
        try:
            return float(self.cfg[key])
        except (TypeError, ValueError):
            return float(HOT_WATER_DEFAULTS[key])

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.get("enabled"))

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------

    async def async_start(self) -> None:
        self.async_stop_listeners()
        if not self._loaded:
            data = await self._store.async_load() or {}
            self._hygiene_cycle = str(data.get("cycle") or "")
            last = data.get("last_success")
            self.hygiene_last_success = float(last) if last else None
            self._loaded = True
        cfg = self.cfg
        watch = [
            e for e in (cfg.get("sensor"), cfg.get("schedule"), cfg.get("boost_button"))
            if isinstance(e, str) and e
        ]
        if watch:
            self._unsub.append(
                async_track_state_change_event(self.hass, watch, self._on_state_change)
            )
        self._unsub.append(
            async_track_time_change(self.hass, self._on_tick, second=30)
        )
        self.evaluate()

    def async_stop_listeners(self) -> None:
        for unsub in self._unsub:
            try:
                unsub()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Error removing hot water listener")
        self._unsub.clear()

    def reconfigure(self) -> None:
        self.hass.async_create_task(self.async_start())

    @callback
    def _on_state_change(self, event: Event) -> None:
        entity_id = event.data.get("entity_id")
        if entity_id and entity_id == self.cfg.get("boost_button"):
            new = event.data.get("new_state")
            old = event.data.get("old_state")
            if (
                new is not None
                and old is not None
                and new.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
                and old.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
                and new.state != old.state
            ):
                self.start_boost()
                return
        self.evaluate()

    @callback
    def _on_tick(self, now) -> None:
        self.evaluate()

    # ------------------------------------------------------------------
    # boost
    # ------------------------------------------------------------------

    def start_boost(self, minutes: float | None = None) -> None:
        mins = self._num("boost_minutes") if minutes is None else float(minutes)
        self.boost_until = dt_util.now().timestamp() + mins * 60
        self.main._record("hot_water", f"Hot water boost started for {int(mins)} minutes")
        self.evaluate()

    def cancel_boost(self) -> None:
        if self.boost_until:
            self.boost_until = 0.0
            self.main._record("hot_water", "Hot water boost cancelled")
        self.evaluate()

    # ------------------------------------------------------------------
    # decision
    # ------------------------------------------------------------------

    def _tank_temp(self) -> float | None:
        entity_id = self.cfg.get("sensor")
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        try:
            return float(state.state)
        except (TypeError, ValueError):
            return None

    def _time(self, key: str) -> dt_time:
        return parse_time(self.cfg.get(key), HOT_WATER_DEFAULTS[key])

    def _windows(self) -> list[tuple[dt_time, dt_time]]:
        pairs = [
            (self._time(f"window{n}_start"), self._time(f"window{n}_end")) for n in (1, 2)
        ]
        return [(start, end) for start, end in pairs if start != end]

    def schedule_missing(self) -> bool:
        """True if nothing can ever switch the schedule on."""
        if self._windows():
            return False
        entity_id = self.cfg.get("schedule")
        return not entity_id or self.hass.states.get(entity_id) is None

    def _schedule_on(self) -> bool:
        now = dt_util.now().time()
        for start, end in self._windows():
            if start < end:
                if start <= now < end:
                    return True
            elif now >= start or now < end:  # window crosses midnight
                return True
        entity_id = self.cfg.get("schedule")
        if not entity_id:
            return False
        state = self.hass.states.get(entity_id)
        return state is not None and state.state == "on"

    # ------------------------------------------------------------------
    # hygiene cycle
    # ------------------------------------------------------------------

    def hygiene_hold_minutes_done(self) -> int:
        if self._hygiene_hold_since is None:
            return 0
        return int((dt_util.now().timestamp() - self._hygiene_hold_since) // 60)

    def _finish_hygiene(self, cycle: str) -> None:
        self.hygiene_active = False
        self._hygiene_hold_since = None
        self._hygiene_cycle = cycle
        self._store.async_delay_save(
            lambda: {"cycle": self._hygiene_cycle, "last_success": self.hygiene_last_success}, 1
        )

    def _hygiene_alert(self, message: str) -> None:
        # Clear first so a second bad day alerts again.
        self.main.clear_alert("hot_water_hygiene")
        self.main.alert("hot_water_hygiene", "Hot water hygiene cycle failed", message)

    def _update_hygiene(self, now: datetime) -> None:
        """Track whether today's cycle is due, running, done or missed."""
        if not self._loaded or not self.cfg.get("hygiene_enabled") or self.main.is_watch_only():
            self.hygiene_active = False
            self._hygiene_hold_since = None
            return
        at = self._time("hygiene_time")
        start = now.replace(hour=at.hour, minute=at.minute, second=0, microsecond=0)
        if now < start:
            start -= timedelta(days=1)
        cycle = start.date().isoformat()
        if cycle <= self._hygiene_cycle:
            self.hygiene_active = False
            self._hygiene_hold_since = None
            return

        now_ts = now.timestamp()
        target, hold = self._num("hygiene_target"), self._num("hygiene_hold_minutes")
        temp = self._tank_temp()
        if now_ts - start.timestamp() >= self._num("hygiene_timeout_minutes") * 60:
            last = self.hygiene_last_success
            if self.hygiene_active:
                reading = "no reading" if temp is None else f"{temp:.1f} C"
                self._hygiene_alert(
                    f"The tank was not held at {target:g} C for {int(hold)} minutes. "
                    f"It is now at {reading}. Check the boiler flow temperature, "
                    "the cylinder thermostat and the tank sensor."
                )
            elif last is not None and now_ts - last > HYGIENE_OVERDUE_HOURS * 3600:
                self._hygiene_alert(
                    "The cycle did not run today. The last one finished "
                    f"{int((now_ts - last) // 3600)} hours ago."
                )
            self._finish_hygiene(cycle)
            return

        if not self.hygiene_active:
            self.hygiene_active = True
            self.main._record("hot_water", "Hot water hygiene cycle started", tank=temp)
        if temp is None or temp < target:
            self._hygiene_hold_since = None
            return
        if self._hygiene_hold_since is None:
            self._hygiene_hold_since = now_ts
        if now_ts - self._hygiene_hold_since >= hold * 60:
            self.hygiene_last_success = now_ts
            self._finish_hygiene(cycle)
            self.main._record("hot_water", "Hot water hygiene cycle complete", tank=temp)
            self.main.clear_alert("hot_water_hygiene")

    def _decide(self, now_ts: float) -> tuple[bool, str]:
        temp = self._tank_temp()
        if temp is None:
            return False, "no tank reading"
        if temp >= self._num("max_temp"):
            return False, f"tank at hard maximum ({temp:.1f})"
        if now_ts < self._rest_until:
            return False, "resting after run limit"

        if self.boost_until and now_ts < self.boost_until:
            if temp >= self._num("boost_target"):
                self.boost_until = 0.0
                self.main._record("hot_water", f"Hot water boost finished at {temp:.1f} C")
            else:
                return True, "boost"
        elif self.boost_until:
            self.boost_until = 0.0
            self.main._record("hot_water", "Hot water boost timed out")

        if self.hygiene_active:
            # Work just above the target so a small dip does not restart the hold.
            stop = min(self._num("hygiene_target") + 1.0, self._num("max_temp"))
            start = min(self._num("hygiene_target") + 0.5, stop)
            label = "hygiene"
        elif self._schedule_on():
            stop, start = self._num("target"), self._num("restart_below")
            label = "schedule"
        else:
            stop, start = self._num("topup_until"), self._num("topup_below")
            label = "top-up"

        if self._heating:
            if temp >= stop:
                return False, f"{label} reached {stop:g}"
            return True, label
        if temp < start:
            return True, label
        return False, f"{label} satisfied"

    def evaluate(self) -> None:
        if not self.enabled:
            if self.reason != "disabled":
                self.demand, self.reason = False, "disabled"
                async_dispatcher_send(self.hass, SIGNAL_DECISIONS_UPDATED)
            return

        now = dt_util.now()
        now_ts = now.timestamp()
        self._update_hygiene(now)
        want, reason = self._decide(now_ts)

        # Run limit.
        max_run = self._num("max_run_minutes")
        if want and max_run > 0 and self._on_since is not None:
            if now_ts - self._on_since >= max_run * 60:
                self._rest_until = now_ts + self._num("rest_minutes") * 60
                self.boost_until = 0.0
                want, reason = False, "run limit reached"
                self.main._notify(
                    "Hot water run limit",
                    f"Hot water has been heating for {int(max_run)} minutes. "
                    f"It is resting for {int(self._num('rest_minutes'))} minutes. "
                    f"Tank: {self._tank_temp()}",
                )

        # Avoid rapid relay switching, except for safety stops.
        safety = reason.startswith(("no tank", "tank at hard", "run limit", "resting"))
        if (
            want != self._heating
            and not safety
            and now_ts - self._changed_at < self._num("min_switch_seconds")
        ):
            want, reason = self._heating, reason + " (holding)"

        if want != self._heating:
            self._heating = want
            self._changed_at = now_ts
            self.main._record(
                "hot_water", f"Hot water {'ON' if want else 'OFF'} ({reason})",
                tank=self._tank_temp(),
            )
        if want:
            if self._on_since is None:
                self._on_since = now_ts
        else:
            self._on_since = None

        changed = want != self.demand or reason != self.reason
        self.demand, self.reason = want, reason
        self._drive_relay(want, now_ts)
        if changed:
            async_dispatcher_send(self.hass, SIGNAL_DECISIONS_UPDATED)

    def _drive_relay(self, turn_on: bool, now_ts: float) -> None:
        relay = self.cfg.get("relay")
        if not relay:
            return
        if self.main.is_watch_only():
            # Only record changes in our decision, never the relay's real state.
            last = self.main._desired_targets.get(relay)
            if last is None or (last >= 0.5) != turn_on:
                self.main._desired_targets[relay] = 1.0 if turn_on else 0.0
                self.main._call(
                    relay.split(".", 1)[0], "turn_on" if turn_on else "turn_off",
                    {"entity_id": relay},
                )
            return
        state = self.hass.states.get(relay)
        if state is not None and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            if (state.state == "on") == turn_on:
                return
        # Re-send the same command at most every 30 s while the relay catches
        # up. A change of direction is always sent straight away.
        if self._last_sent_cmd == turn_on and now_ts - self._last_sent_at < 30:
            return
        self._last_sent_at = now_ts
        self._last_sent_cmd = turn_on
        self.main._call(
            relay.split(".", 1)[0], "turn_on" if turn_on else "turn_off",
            {"entity_id": relay},
        )
