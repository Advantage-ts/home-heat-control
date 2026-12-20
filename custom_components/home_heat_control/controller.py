"""Smart Heating Controller – Kernlogik."""

from __future__ import annotations

import logging
from collections import deque
from collections.abc import Callable
from typing import Any

from homeassistant.components.climate import DOMAIN as CLIMATE_DOMAIN
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.const import ATTR_TEMPERATURE, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.util import dt as dt_util

from .const import (
    CONF_BOILER_MAX_RUN_MINUTES,
    CONF_BOILER_MIN_OFF_MINUTES,
    CONF_BOILER_MIN_ON_MINUTES,
    CONF_BOILER_REST_MINUTES,
    CONF_MAX_ROOM_TARGET,
    CONF_ROOM_BOOST_AMOUNT,
    CONF_ROOM_EXTRA_SENSORS,
    CONF_ROOM_SENSOR_MODE,
    SENSOR_MODE_COLDEST,
    CONF_ROOM_BOOST_MINUTES,
    CONF_WATCH_ONLY,
    CONF_ROOM_LABEL,
    CONF_VALVE_OFFLINE_MINUTES,
    DEFAULT_VALVE_OFFLINE_MINUTES,
    CONF_OVERHEAT_MARGIN,
    DEFAULT_OVERHEAT_MARGIN,
    OVERHEAT_RELEASE,
    STILL_HEATING_GRACE_SECONDS,
    VALVE_OFFLINE_GRACE_SECONDS,
    VALVE_PROBE_INTERVAL_SECONDS,
    VALVE_PROBE_REPLY_SECONDS,
    CONF_OVERHEAT_BLOCKS_BOILER,
    DEFAULT_OVERHEAT_BLOCKS_BOILER,
    DEFAULT_ROOM_BOOST_AMOUNT,
    DEFAULT_ROOM_BOOST_MINUTES,
    DECISION_LOG_SIZE,
    DEFAULT_BOILER_MAX_RUN_MINUTES,
    DEFAULT_BOILER_MIN_OFF_MINUTES,
    DEFAULT_BOILER_MIN_ON_MINUTES,
    DEFAULT_BOILER_REST_MINUTES,
    DEFAULT_MAX_ROOM_TARGET,
    DEFAULT_WATCH_ONLY,
    ROOM_TEMP_PLAUSIBLE_MAX,
    ROOM_TEMP_PLAUSIBLE_MIN,
    SIGNAL_DECISIONS_UPDATED,
    ADAPTIVE_BUCKET_MEDIUM_MAX_SECS,
    ADAPTIVE_BUCKET_SHORT_MAX_SECS,
    CONF_AWAY_ENABLED,
    CONF_ROOM_AWAY_ENABLED,
    CONF_ROOM_EXTRA_THERMOSTATS,
    CONF_ROOM_HYSTERESIS,
    CONF_ROOM_SWITCH_ACTUATORS,
    CONF_ROOM_SWITCH_MIN_OFF,
    CONF_ROOM_SWITCH_MIN_ON,
    DEFAULT_ROOM_AWAY_ENABLED,
    DEFAULT_ROOM_EXTRA_THERMOSTATS,
    DEFAULT_ROOM_SWITCH_ACTUATORS,
    DEFAULT_ROOM_SWITCH_MIN_OFF,
    DEFAULT_ROOM_SWITCH_MIN_ON,
    DOMAIN,
    SWITCH_ACTUATOR_DOMAINS,
    SIGNAL_ROOM_STATE_UPDATED,
    CONF_BOOST_DELTA,
    CONF_OUTDOOR_SENSOR,
    CONF_OUTDOOR_TEMP_CUTOFF,
    CONF_OUTDOOR_TEMP_CUTOFF_ENABLED,
    CONF_OUTDOOR_CUTOFF_HYSTERESIS,
    CONF_OUTDOOR_MIN_ROOM_TEMPERATURE,
    DEFAULT_OUTDOOR_CUTOFF_HYSTERESIS,
    DEFAULT_OUTDOOR_MIN_ROOM_TEMPERATURE,
    DEFAULT_OUTDOOR_TEMP_CUTOFF,
    DEFAULT_OUTDOOR_TEMP_CUTOFF_ENABLED,
    CONF_CIRCUIT_CONTROL_TYPE,
    CONF_CIRCUIT_ENABLED,
    CONF_CIRCUIT_LABEL,
    CONF_CIRCUIT_MAIN_SENSOR,
    CONF_CIRCUIT_MAIN_SWITCH,
    CONF_CIRCUIT_MAIN_THERMOSTAT,
    CONF_CIRCUITS,
    CONF_MAIN_CONTROL_TYPE,
    CONF_MAIN_SWITCH,
    CONTROL_TYPE_SWITCH,
    CONF_ENERGY_RESIDUAL_HEAT_HOLD,
    CONF_HEATING_MODE,
    CONF_MAIN_SENSOR,
    CONF_MAIN_THERMOSTAT,
    CONF_ROOM_CIRCUIT_ID,
    CONF_ROOM_HEATING_MODE,
    CONF_MORNING_BOOST_START,
    CONF_NIGHT_START,
    CONF_ROOMS,
    CONF_ROOM_AWAY_TEMPERATURE,
    CONF_ROOM_CONTROL_PROFILE,
    CONF_ROOM_THERMOSTAT_OFFSET,
    CONF_ROOM_CYCLE_PEAK_TEMP,
    CONF_ROOM_CYCLE_PEAKED,
    CONF_ROOM_CYCLE_START_TS,
    CONF_ROOM_CYCLE_TARGET_TEMP,
    CONF_ROOM_DAY_START,
    CONF_ROOM_ENABLED,
    CONF_ROOM_NIGHT_SETBACK_ENABLED,
    CONF_ROOM_HEATING_CYCLE_ACTIVE,
    CONF_ROOM_LEARNED_OVERSHOOT,
    CONF_ROOM_LEARNED_OVERSHOOT_LONG,
    CONF_ROOM_LEARNED_OVERSHOOT_MEDIUM,
    CONF_ROOM_LEARNED_OVERSHOOT_SHORT,
    CONF_ROOM_NIGHT_START,
    CONF_ROOM_SENSOR,
    CONF_ROOM_TARGET_DAY,
    CONF_ROOM_TARGET_NIGHT,
    CONF_ROOM_THERMOSTAT,
    CONF_ROOM_WEEKLY_SCHEDULE,
    CONF_ROOM_WINDOW_SENSOR,
    CONF_ROOM_WINDOW_SENSORS,
    CONF_TOLERANCE,
    CONF_VACATION_ENABLED,
    CONF_VACATION_TEMPERATURE,
    CONF_WINDOW_CLOSE_DELAY,
    CONF_WINDOW_OPEN_DELAY,
    CONTROL_PROFILE_ON_OFF,
    CONTROL_PROFILE_SELF_REGULATING,
    CONTROL_PROFILE_STANDARD,
    ON_OFF_CLOSE_CLAMP,
    ON_OFF_OPEN_TEMP,
    ON_OFF_RESYNC_SECS,
    DEFAULT_ADAPTIVE_OVERSHOOT,
    DEFAULT_ADAPTIVE_OVERSHOOT_LONG,
    DEFAULT_ADAPTIVE_OVERSHOOT_MEDIUM,
    DEFAULT_ADAPTIVE_OVERSHOOT_SHORT,
    DEFAULT_AWAY_ENABLED,
    DEFAULT_BOOST_DELTA,
    DEFAULT_ENERGY_RESIDUAL_HEAT_HOLD,
    DEFAULT_HEATING_MODE,
    DEFAULT_MORNING_BOOST_START,
    DEFAULT_NIGHT_START,
    DEFAULT_ROOM_AWAY_TEMPERATURE,
    DEFAULT_ROOM_CONTROL_PROFILE,
    DEFAULT_ROOM_THERMOSTAT_OFFSET,
    DEFAULT_ROOM_WEEKLY_SCHEDULE,
    DEFAULT_TARGET_DAY,
    DEFAULT_TARGET_NIGHT,
    DEFAULT_TOLERANCE,
    DEFAULT_VACATION_ENABLED,
    DEFAULT_VACATION_TEMPERATURE,
    DEFAULT_WINDOW_CLOSE_DELAY,
    DEFAULT_WINDOW_OPEN_DELAY,
    CONF_ROOM_CLIMATE_ENTITY,
    CONF_ROOM_USE_CLIMATE,
    CONF_COOLING_ENABLED,
    CONF_COOLING_AUTO,
    CONF_COOLING_THRESHOLD,
    DEFAULT_COOLING_ENABLED,
    DEFAULT_COOLING_AUTO,
    DEFAULT_COOLING_THRESHOLD,
    CONF_ROOM_COOL_TARGET_DAY,
    CONF_ROOM_COOL_TARGET_NIGHT,
    CONF_ROOM_CLIMATE_FAN_MODE,
    CONF_ROOM_CLIMATE_PRESET,
    CONF_ROOM_CLIMATE_HVAC_MODE,
    DEFAULT_ROOM_COOL_TARGET_DAY,
    DEFAULT_ROOM_COOL_TARGET_NIGHT,
    DEFAULT_ROOM_CLIMATE_FAN_MODE,
    DEFAULT_ROOM_CLIMATE_PRESET,
    DEFAULT_ROOM_CLIMATE_HVAC_MODE,
)

_LOGGER = logging.getLogger(__name__)

HEATING_MODE_COMFORT = "comfort"
HEATING_MODE_BALANCED = "balanced"
HEATING_MODE_ENERGY = "energy"
HEATING_MODE_ADAPTIVE = "adaptive"

ROOM_STATE_IDLE = "idle"
ROOM_STATE_HEATING = "heating"
ROOM_STATE_RESIDUAL_HOLD = "residual_hold"
ROOM_STATE_WINDOW_PAUSE = "window_pause"


class SmartHeatingController:
    """Kernlogik: Reagiert auf Sensorwerte und steuert Thermostate."""

    def __init__(self, hass: HomeAssistant, config: dict[str, Any]) -> None:
        self.hass = hass
        self.config = config
        self._persist_callback: Any = None
        self._state_callback: Any = None
        self._window_open_since: dict[str, float] = {}
        self._window_closed_since: dict[str, float] = {}
        self._window_paused_rooms: set[str] = set()
        self._enabled = True
        self._unsub: list[Callable[[], None]] = []

        # Zuletzt wirklich gesendeter Zielwert pro Thermostat
        self._desired_targets: dict[str, float] = {}

        # Zuletzt berechneter Zielwert pro Thermostat
        self._last_computed_targets: dict[str, float] = {}

        # Raumzustände
        self._room_state: dict[str, str] = {}
        self._last_room_states: dict[str, dict[str, Any]] = {}
        self._residual_heat_hold_until: dict[str, float] = {}

        # Letzte echte Schreibzeit pro Thermostat
        self._last_command_sent_at: dict[str, float] = {}

        # Raumsensor-Ausfall: seit wann fehlt der Messwert, welche Räume gelten
        # als gestört (nur Räume mit eingetragenem Sensor).
        self._room_sensor_missing_since: dict[str, float] = {}
        self._room_sensor_fault: set[str] = set()

        # Außensperre mit Hysterese: bleibt aktiv bis cutoff - hysterese
        self._outdoor_cutoff_latched = False

        # Zuletzt wirklich angewendeter effektiver Zustand pro Raum
        self._last_applied_room_state: dict[str, str] = {}

        # Ob der Heizkreis-Hauptthermostat im letzten Zyklus aktiv war
        # (True = mind. ein Raum heizte). Wird genutzt um beim Übergang
        # heating→idle einen garantierten min_temp-Befehl zu senden.
        self._circuit_heating_active: dict[str, bool] = {}

        # Zuletzt gesendeter HVAC-/Fan-/Preset-Modus pro Climate-Entity
        self._last_hvac_mode: dict[str, str] = {}
        self._last_fan_mode: dict[str, str] = {}
        self._last_preset_mode: dict[str, str] = {}

        # Letzter Schaltbefehl pro Schalter-Aktor (Zielzustand, Zeitstempel),
        # damit nicht bei jeder Auswertung erneut gesendet wird, solange das
        # Gerät den neuen Zustand noch nicht gemeldet hat.
        self._switch_command_sent_at: dict[str, tuple[bool, float]] = {}

        # Home Heat Control: decision log, boiler demand and boiler safety.
        self.decisions: deque[dict[str, Any]] = deque(maxlen=DECISION_LOG_SIZE)
        self.boiler_demand: bool = False
        self.boiler_reason: str = "starting"
        self.boiler_calling_rooms: list[str] = []
        self.boiler_blocked_rooms: dict[str, str] = {}
        self._boiler_on: bool = False
        self._boiler_changed_at: float = 0.0
        self._boiler_on_since: float | None = None
        self._boiler_rest_until: float = 0.0

        # Room boosts: room_id -> (until timestamp, amount in C). Kept apart
        # from the runtime state so saving settings never cancels a boost.
        self.room_boosts: dict[str, tuple[float, float]] = {}

        # Valves that dropped off Zigbee, and rooms overheating through a
        # valve that cannot be closed: entity/room -> reason.
        self.offline_valves: dict[str, str] = {}
        # Valve checks: pending {valve: {"sent", "value", "restore"}}, the time
        # of the last check per valve, and valves that failed one (send time).
        self._probes: dict[str, dict[str, Any]] = {}
        self._last_probe: dict[str, float] = {}
        self._probe_failed: dict[str, float] = {}
        self.valve_checks: dict[str, str] = {}
        self._valves_since = dt_util.utcnow().timestamp()
        self.overheat_rooms: dict[str, str] = {}
        self._alerts_active: set[str] = set()

        from .hot_water import HotWaterController

        self.hot_water = HotWaterController(hass, self)

        from .immersion import ImmersionController

        self.immersion = ImmersionController(hass, self)

        from .ufh import UfhController

        self.ufh = UfhController(hass, self)

        self._apply_config_defaults()

    async def async_start(self) -> None:
        """Listener registrieren.

        Wichtig:
        Es werden nur Sensoren beobachtet, nicht die Thermostate selbst.
        """
        self._valves_since = dt_util.utcnow().timestamp()
        self._wants_heat_until: dict[str, float] = {}
        self._unsubscribe_all()

        if not self._enabled:
            return

        self._apply_config_defaults()

        watch_entities: set[str] = set()

        main_sensor = self._as_entity_id(self.config.get(CONF_MAIN_SENSOR))
        if main_sensor:
            watch_entities.add(main_sensor)

        if bool(self.config.get(CONF_OUTDOOR_TEMP_CUTOFF_ENABLED, False)):
            outdoor_sensor = self._as_entity_id(self.config.get(CONF_OUTDOOR_SENSOR))
            if outdoor_sensor:
                watch_entities.add(outdoor_sensor)

        for circuit in self.config.get(CONF_CIRCUITS, {}).values():
            if isinstance(circuit, dict):
                circuit_sensor = self._as_entity_id(circuit.get(CONF_CIRCUIT_MAIN_SENSOR))
                if circuit_sensor:
                    watch_entities.add(circuit_sensor)

        for room in self._active_rooms().values():
            for room_sensor in self._room_sensor_ids(room):
                watch_entities.add(room_sensor)

            for ws in room.get(CONF_ROOM_WINDOW_SENSORS, []):
                ws_id = self._as_entity_id(ws)
                if ws_id:
                    watch_entities.add(ws_id)

            # Bei selbst regelnden Räumen auch die Thermostate beobachten,
            # damit _evaluate() greift sobald die CCU den State bestätigt.
            if self._is_self_regulating_room(room):
                for thermostat in self._room_thermostats(room):
                    watch_entities.add(thermostat)

        if watch_entities:
            self._unsub.append(
                async_track_state_change_event(
                    self.hass,
                    list(watch_entities),
                    self._on_state_change,
                )
            )

        self._unsub.append(
            async_track_time_change(
                self.hass,
                self._on_minute_tick,
                second=0,
            )
        )

        self._evaluate()

    async def async_stop(self) -> None:
        """Listener entfernen."""
        self._unsubscribe_all()
        self.hot_water.async_stop_listeners()
        self.immersion.async_stop_listeners()
        self.ufh.async_stop_listeners()

    def set_enabled(self, enabled: bool) -> None:
        """Controller aktivieren/deaktivieren."""
        self._enabled = enabled

        if not enabled:
            self._reset_runtime_states()
            self._restore_non_boost_targets()
            self._unsubscribe_all()
            return

        self.hass.async_create_task(self.async_start())

    def update_config(self, config: dict[str, Any]) -> None:
        """Config aktualisieren."""
        rooms = config.get("rooms", {})
        _LOGGER.debug(
            "Controller received new configuration. Rooms: %s | heating_mode: %s | enabled: %s",
            {rid: r.get("label", rid) for rid, r in rooms.items()},
            config.get("heating_mode"),
            config.get("enabled"),
        )
        self.config = config
        self._apply_config_defaults()
        self._reset_runtime_states()
        self._window_open_since.clear()
        self._window_closed_since.clear()
        self._window_paused_rooms.clear()

        # Hot water runs whether or not room heating is enabled.
        self.hot_water.reconfigure()
        self.immersion.reconfigure()
        self.ufh.reconfigure()

        if self._enabled:
            self.hass.async_create_task(self.async_start())

    def _apply_config_defaults(self) -> None:
        """Fehlende Werte für alte Konfigurationen ergänzen."""
        self.config.setdefault(CONF_VACATION_ENABLED, DEFAULT_VACATION_ENABLED)
        self.config.setdefault(CONF_VACATION_TEMPERATURE, DEFAULT_VACATION_TEMPERATURE)
        self.config.setdefault(CONF_AWAY_ENABLED, DEFAULT_AWAY_ENABLED)
        self.config.setdefault(CONF_HEATING_MODE, DEFAULT_HEATING_MODE)
        self.config.setdefault(CONF_WINDOW_OPEN_DELAY, DEFAULT_WINDOW_OPEN_DELAY)
        self.config.setdefault(CONF_WINDOW_CLOSE_DELAY, DEFAULT_WINDOW_CLOSE_DELAY)
        self.config.setdefault(
            CONF_OUTDOOR_TEMP_CUTOFF_ENABLED, DEFAULT_OUTDOOR_TEMP_CUTOFF_ENABLED
        )
        self.config.setdefault(CONF_OUTDOOR_TEMP_CUTOFF, DEFAULT_OUTDOOR_TEMP_CUTOFF)
        self.config.setdefault(
            CONF_OUTDOOR_CUTOFF_HYSTERESIS, DEFAULT_OUTDOOR_CUTOFF_HYSTERESIS
        )
        self.config.setdefault(
            CONF_OUTDOOR_MIN_ROOM_TEMPERATURE, DEFAULT_OUTDOOR_MIN_ROOM_TEMPERATURE
        )
        self.config.setdefault(
            CONF_ENERGY_RESIDUAL_HEAT_HOLD,
            DEFAULT_ENERGY_RESIDUAL_HEAT_HOLD,
        )

        rooms = self.config.get(CONF_ROOMS, {})
        if isinstance(rooms, dict):
            for room in rooms.values():
                if isinstance(room, dict):
                    room.setdefault(
                        CONF_ROOM_AWAY_TEMPERATURE,
                        DEFAULT_ROOM_AWAY_TEMPERATURE,
                    )
                    room.setdefault(CONF_ROOM_WINDOW_SENSOR, "")
                    room.setdefault(
                        CONF_ROOM_EXTRA_THERMOSTATS,
                        list(DEFAULT_ROOM_EXTRA_THERMOSTATS),
                    )
                    room.setdefault(
                        CONF_ROOM_SWITCH_ACTUATORS,
                        list(DEFAULT_ROOM_SWITCH_ACTUATORS),
                    )
                    room.setdefault(
                        CONF_ROOM_AWAY_ENABLED,
                        DEFAULT_ROOM_AWAY_ENABLED,
                    )
                    room.setdefault(
                        CONF_ROOM_CONTROL_PROFILE,
                        DEFAULT_ROOM_CONTROL_PROFILE,
                    )
                    room.setdefault(
                        CONF_ROOM_WEEKLY_SCHEDULE,
                        DEFAULT_ROOM_WEEKLY_SCHEDULE,
                    )
                    room.setdefault(
                        CONF_ROOM_LEARNED_OVERSHOOT,
                        DEFAULT_ADAPTIVE_OVERSHOOT,
                    )
                    room.setdefault(
                        CONF_ROOM_LEARNED_OVERSHOOT_SHORT,
                        DEFAULT_ADAPTIVE_OVERSHOOT_SHORT,
                    )
                    room.setdefault(
                        CONF_ROOM_LEARNED_OVERSHOOT_MEDIUM,
                        DEFAULT_ADAPTIVE_OVERSHOOT_MEDIUM,
                    )
                    room.setdefault(
                        CONF_ROOM_LEARNED_OVERSHOOT_LONG,
                        DEFAULT_ADAPTIVE_OVERSHOOT_LONG,
                    )
                    room.setdefault(CONF_ROOM_HEATING_CYCLE_ACTIVE, False)
                    room.setdefault(CONF_ROOM_CYCLE_TARGET_TEMP, None)
                    room.setdefault(CONF_ROOM_CYCLE_PEAK_TEMP, None)
                    room.setdefault(CONF_ROOM_CYCLE_START_TS, None)
                    room.setdefault(CONF_ROOM_CYCLE_PEAKED, False)

    def _unsubscribe_all(self) -> None:
        """Alle Listener entfernen."""
        for unsub in self._unsub:
            try:
                unsub()
            except Exception:
                _LOGGER.exception("Fehler beim Entfernen eines Listeners")
        self._unsub.clear()

    def set_persist_callback(self, callback: Any) -> None:
        """Callback setzen der nach dem Lernen die Config persistiert."""
        self._persist_callback = callback

    def set_state_callback(self, callback: Any) -> None:
        """Callback setzen der nach jeder Auswertung den Raumzustand publiziert."""
        self._state_callback = callback

    def _persist_learned_values(self) -> None:
        """Gelernte Werte in den Config Entry schreiben."""
        if self._persist_callback is not None:
            rooms = self.config.get("rooms", {})
            _LOGGER.debug(
                "Saving learned values. Rooms: %s | heating_mode: %s | enabled: %s",
                {rid: r.get("label", rid) for rid, r in rooms.items()},
                self.config.get("heating_mode"),
                self.config.get("enabled"),
            )
            self.hass.async_create_task(self._persist_callback(dict(self.config)))

    def _as_entity_id(self, value: Any) -> str | None:
        """String als Entity-ID zurückgeben oder None."""
        return value if isinstance(value, str) and value else None

    def _active_rooms(self) -> dict[str, dict[str, Any]]:
        """Nur aktive Räume zurückgeben."""
        rooms = self.config.get(CONF_ROOMS, {})
        if not isinstance(rooms, dict):
            return {}
        return {
            room_id: room
            for room_id, room in rooms.items()
            if isinstance(room, dict) and room.get(CONF_ROOM_ENABLED, True)
        }

    def _safe_float(self, value: Any) -> float | None:
        """Beliebigen Wert sicher in float umwandeln."""
        try:
            if value is None:
                return None
            return float(value)
        except (TypeError, ValueError):
            return None

    def _get_state_float(self, entity_id: str | None) -> float | None:
        """Numerischen Zustand einer Entity lesen.

        Für climate.*-Entities wird current_temperature aus den Attributen
        gelesen, da state dort den HVAC-Modus enthält (z.B. 'heat_cool').
        """
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if not state or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        if entity_id.startswith("climate."):
            return self._safe_float(state.attributes.get("current_temperature"))
        return self._safe_float(state.state)

    def _room_sensor_ids(self, room: dict[str, Any]) -> list[str]:
        """Main room sensor first, then any extra sensors, without repeats."""
        ids: list[str] = []
        for candidate in [room.get(CONF_ROOM_SENSOR), *(room.get(CONF_ROOM_EXTRA_SENSORS) or [])]:
            entity_id = self._as_entity_id(candidate)
            if entity_id and entity_id not in ids:
                ids.append(entity_id)
        return ids

    def _room_temp(self, room: dict[str, Any]) -> float | None:
        """Room temperature from all its thermometers.

        Readings that are missing or outside the plausible range are left out,
        so one failed sensor does not stop the room. Average by default, or
        the coldest reading when sensor_mode is 'coldest'. None only when no
        sensor has a usable reading.
        """
        ids = self._room_sensor_ids(room)
        if len(ids) <= 1:
            return self._room_temp_single(room)
        readings = [self._get_state_float(entity_id) for entity_id in ids]
        values = [v for v in readings if v is not None]
        plausible = [v for v in values if ROOM_TEMP_PLAUSIBLE_MIN <= v <= ROOM_TEMP_PLAUSIBLE_MAX]
        use = plausible or values
        if not use:
            return None
        if room.get(CONF_ROOM_SENSOR_MODE) == SENSOR_MODE_COLDEST:
            return min(use)
        return round(sum(use) / len(use), 2)

    def room_sensor_readings(self, room_id: str) -> dict[str, float | None]:
        room = (self.config.get(CONF_ROOMS) or {}).get(room_id) or {}
        return {e: self._get_state_float(e) for e in self._room_sensor_ids(room)}

    def _room_temp_single(self, room: dict[str, Any]) -> float | None:
        """Raumtemperatur lesen."""
        return self._get_state_float(self._as_entity_id(room.get(CONF_ROOM_SENSOR)))

    def _room_thermostats(self, room: dict[str, Any]) -> list[str]:
        """Alle Heizkörperventile eines Raums (primär + zusätzliche), dedupliziert."""
        result: list[str] = []

        primary = self._as_entity_id(room.get(CONF_ROOM_THERMOSTAT))
        if primary:
            result.append(primary)

        extra = room.get(CONF_ROOM_EXTRA_THERMOSTATS, [])
        if isinstance(extra, list):
            for entity in extra:
                entity_id = self._as_entity_id(entity)
                if entity_id and entity_id not in result:
                    result.append(entity_id)

        return result

    def _room_switch_actuators(self, room: dict[str, Any]) -> list[str]:
        """Alle Schalter-Aktoren eines Raums (z.B. Relais für Fußbodenheizung)."""
        result: list[str] = []
        actuators = room.get(CONF_ROOM_SWITCH_ACTUATORS, [])
        if isinstance(actuators, list):
            for entity in actuators:
                entity_id = self._as_entity_id(entity)
                if (
                    entity_id
                    and entity_id.split(".", 1)[0] in SWITCH_ACTUATOR_DOMAINS
                    and entity_id not in result
                ):
                    result.append(entity_id)
        return result

    def _room_tolerance(self, room: dict[str, Any], tolerance: float) -> float:
        """Raumeigene Hysterese, sonst globale Toleranz."""
        hysteresis = self._safe_float(room.get(CONF_ROOM_HYSTERESIS))
        if hysteresis is not None and hysteresis > 0:
            return hysteresis
        return tolerance

    def _is_window_open(self, room: dict[str, Any]) -> bool:
        """Prüfen, ob mindestens ein Fensterkontakt im Raum offen ist."""
        sensors = room.get(CONF_ROOM_WINDOW_SENSORS, [])
        if not isinstance(sensors, list):
            sensors = []
        for entity_id in sensors:
            if not entity_id:
                continue
            state = self.hass.states.get(entity_id)
            if not state:
                continue
            if str(state.state).lower() in {"on", "open", "true"}:
                return True
        return False

    def _window_pause_active(self, room_id: str, room: dict[str, Any]) -> bool:
        """Fensterlogik mit Open-/Close-Delay."""
        sensors = room.get(CONF_ROOM_WINDOW_SENSORS, [])
        has_sensor = isinstance(sensors, list) and any(s for s in sensors if s)
        if not has_sensor:
            self._window_open_since.pop(room_id, None)
            self._window_closed_since.pop(room_id, None)
            self._window_paused_rooms.discard(room_id)
            return False

        now = dt_util.now().timestamp()
        open_delay = int(
            self.config.get(CONF_WINDOW_OPEN_DELAY, DEFAULT_WINDOW_OPEN_DELAY)
        )
        close_delay = int(
            self.config.get(CONF_WINDOW_CLOSE_DELAY, DEFAULT_WINDOW_CLOSE_DELAY)
        )

        window_open = self._is_window_open(room)

        if window_open:
            self._window_closed_since.pop(room_id, None)

            opened_since = self._window_open_since.get(room_id)
            if opened_since is None:
                self._window_open_since[room_id] = now
                return open_delay <= 0

            if now - opened_since >= open_delay:
                self._window_paused_rooms.add(room_id)
                return True

            return False

        self._window_open_since.pop(room_id, None)

        if room_id in self._window_paused_rooms:
            closed_since = self._window_closed_since.get(room_id)
            if closed_since is None:
                self._window_closed_since[room_id] = now
                return close_delay > 0

            if now - closed_since >= close_delay:
                self._window_paused_rooms.discard(room_id)
                self._window_closed_since.pop(room_id, None)
                return False

            return True

        self._window_closed_since.pop(room_id, None)
        return False

    def _time_hhmm(self) -> str:
        """Aktuelle Uhrzeit als HH:MM."""
        return dt_util.now().strftime("%H:%M")

    def _normalize_weekly_schedule(
        self,
        schedule: Any,
    ) -> dict[str, list[dict[str, Any]]]:
        """Weekly schedule normalisieren."""
        base = {
            "monday": [],
            "tuesday": [],
            "wednesday": [],
            "thursday": [],
            "friday": [],
            "saturday": [],
            "sunday": [],
        }

        if not isinstance(schedule, dict):
            return base

        normalized: dict[str, list[dict[str, Any]]] = {}

        for day in base:
            entries = schedule.get(day, [])
            if not isinstance(entries, list):
                normalized[day] = []
                continue

            valid_entries: list[dict[str, Any]] = []

            for entry in entries:
                if not isinstance(entry, dict):
                    continue

                start = str(entry.get("start", "")).strip()
                temperature = self._safe_float(entry.get("temperature"))

                if not start or temperature is None:
                    continue

                if not self._is_valid_schedule_time(start):
                    continue

                valid_entries.append(
                    {
                        "start": start[:5],
                        "temperature": float(temperature),
                    }
                )

            valid_entries.sort(key=lambda item: item["start"])
            normalized[day] = valid_entries

        return normalized

    def _is_valid_schedule_time(self, value: str) -> bool:
        """Zeitformat HH:MM prüfen."""
        if len(value) < 5:
            return False

        try:
            hours = int(value[:2])
            minutes = int(value[3:5])
        except (TypeError, ValueError):
            return False

        return (
            len(value[:5]) == 5
            and value[2] == ":"
            and 0 <= hours <= 23
            and 0 <= minutes <= 59
        )

    def _scheduled_target_for_room(self, room: dict[str, Any]) -> float | None:
        """Zieltemperatur aus dem Wochenplan lesen.

        Gibt None zurück, wenn für den aktuellen Tag keine gültigen
        Schedule-Einträge vorhanden sind.
        """
        schedule = self._normalize_weekly_schedule(
            room.get(CONF_ROOM_WEEKLY_SCHEDULE, DEFAULT_ROOM_WEEKLY_SCHEDULE)
        )

        day_key = dt_util.now().strftime("%A").lower()
        entries = schedule.get(day_key, [])

        if not entries:
            return None

        now_hhmm = self._time_hhmm()
        active_temperature: float | None = None

        for entry in entries:
            start = str(entry.get("start", ""))[:5]
            temperature = self._safe_float(entry.get("temperature"))

            if temperature is None:
                continue

            if start <= now_hhmm:
                active_temperature = float(temperature)
            else:
                break

        if active_temperature is not None:
            return active_temperature

        return None

    def _is_night_for_room(self, room: dict[str, Any]) -> bool:
        """Raumbezogene Tag-/Nacht-Zeit prüfen."""
        now = self._time_hhmm()

        room_night_start = str(
            room.get(
                CONF_ROOM_NIGHT_START,
                self.config.get(CONF_NIGHT_START, DEFAULT_NIGHT_START),
            )
        )[:5]

        room_day_start = str(
            room.get(
                CONF_ROOM_DAY_START,
                self.config.get(CONF_MORNING_BOOST_START, DEFAULT_MORNING_BOOST_START),
            )
        )[:5]

        if room_night_start > room_day_start:
            return now >= room_night_start or now < room_day_start

        return room_night_start <= now < room_day_start

    def _base_target_for_room(self, room: dict[str, Any]) -> float:
        """Normale Tag-/Nacht-Solltemperatur."""
        night_setback_enabled = bool(room.get(CONF_ROOM_NIGHT_SETBACK_ENABLED, True))
        if night_setback_enabled and self._is_night_for_room(room):
            return float(room.get(CONF_ROOM_TARGET_NIGHT, DEFAULT_TARGET_NIGHT))
        return float(room.get(CONF_ROOM_TARGET_DAY, DEFAULT_TARGET_DAY))

    def _is_room_away_active(self, room: dict[str, Any]) -> bool:
        """Away aktiv, wenn global ODER für diesen Raum einzeln aktiviert."""
        if bool(self.config.get(CONF_AWAY_ENABLED, DEFAULT_AWAY_ENABLED)):
            return True
        return bool(room.get(CONF_ROOM_AWAY_ENABLED, DEFAULT_ROOM_AWAY_ENABLED))

    def get_room_status(self, room_id: str) -> dict[str, Any]:
        """Aktuellen Raumstatus für Entities (z.B. sensor.py) liefern."""
        room = self.config.get(CONF_ROOMS, {}).get(room_id)
        if not isinstance(room, dict):
            return {
                "state": ROOM_STATE_IDLE,
                "target_temperature": None,
                "current_temperature": None,
                "heating_mode": None,
                "enabled": False,
                "away_active": False,
            }

        enabled = bool(room.get(CONF_ROOM_ENABLED, True))
        last_state = self._last_room_states.get(room_id, {})
        current_status = last_state.get(
            "state", self._room_state.get(room_id, ROOM_STATE_IDLE)
        )

        if not enabled:
            reason = "disabled"
        elif room_id in self._room_sensor_fault:
            reason = "sensor_fault"
        elif last_state.get("pause_active"):
            reason = "window_pause"
        elif last_state.get("outdoor_cutoff_active"):
            reason = (
                "minimum_temperature_heating"
                if current_status == ROOM_STATE_HEATING
                else "outdoor_cutoff"
            )
        elif current_status == ROOM_STATE_HEATING:
            reason = "heating"
        elif current_status == ROOM_STATE_RESIDUAL_HOLD:
            reason = "residual_hold"
        else:
            reason = "normal_idle"

        return {
            "state": current_status if enabled else "off",
            "control_reason": reason,
            "target_temperature": last_state.get("target"),
            "control_target_temperature": last_state.get("control_target"),
            "current_temperature": last_state.get("actual"),
            "heating_mode": self._get_room_heating_mode(room),
            "enabled": enabled,
            "away_active": self._is_room_away_active(room),
            "outdoor_cutoff_active": last_state.get("outdoor_cutoff_active", False),
            "outdoor_minimum_active": last_state.get("outdoor_minimum_active", False),
            "sensor_fault": room_id in self._room_sensor_fault,
        }

    def get_room_setpoint_key(self, room_id: str) -> str | None:
        """Config-Key, den ein manuell gesetzter Sollwert gerade ändern soll.

        Rückgabe: ``away_temperature``, ``target_night`` oder ``target_day``.
        ``None`` wenn der Sollwert aktuell nicht über den Raum veränderbar ist
        (Urlaubsmodus oder aktiver Wochenplan-Eintrag).
        """
        room = self.config.get(CONF_ROOMS, {}).get(room_id)
        if not isinstance(room, dict):
            return None
        if bool(self.config.get(CONF_VACATION_ENABLED, DEFAULT_VACATION_ENABLED)):
            return None
        if self._is_room_away_active(room):
            return CONF_ROOM_AWAY_TEMPERATURE
        if self._scheduled_target_for_room(room) is not None:
            return None
        if bool(room.get(CONF_ROOM_NIGHT_SETBACK_ENABLED, True)) and self._is_night_for_room(room):
            return CONF_ROOM_TARGET_NIGHT
        return CONF_ROOM_TARGET_DAY

    # ------------------------------------------------------------------
    # Room boost
    # ------------------------------------------------------------------

    def _room_id_of(self, room: dict[str, Any]) -> str | None:
        for room_id, candidate in (self.config.get(CONF_ROOMS) or {}).items():
            if candidate is room:
                return room_id
        return None

    def boost_minutes_left(self, room_id: str) -> int:
        boost = self.room_boosts.get(room_id)
        if not boost:
            return 0
        return max(0, int((boost[0] - dt_util.now().timestamp() + 59) // 60))

    def _active_boost_amount(self, room_id: str | None) -> float:
        if room_id is None or room_id not in self.room_boosts:
            return 0.0
        until, amount = self.room_boosts[room_id]
        if dt_util.now().timestamp() >= until:
            self.room_boosts.pop(room_id, None)
            label = (self.config.get(CONF_ROOMS) or {}).get(room_id, {}).get("label", room_id)
            self._record("boost", f"{label} boost finished")
            return 0.0
        return amount

    def start_room_boost(
        self, room_id: str, amount: float | None = None, minutes: float | None = None
    ) -> None:
        rooms = self.config.get(CONF_ROOMS) or {}
        if room_id not in rooms:
            raise ValueError(f"Unknown room {room_id}")
        if amount is None:
            amount = self._boiler_setting(CONF_ROOM_BOOST_AMOUNT, DEFAULT_ROOM_BOOST_AMOUNT)
        if minutes is None:
            minutes = self._boiler_setting(CONF_ROOM_BOOST_MINUTES, DEFAULT_ROOM_BOOST_MINUTES)
        until = dt_util.now().timestamp() + float(minutes) * 60
        self.room_boosts[room_id] = (until, float(amount))
        label = rooms[room_id].get("label", room_id)
        self._record("boost", f"{label} boost +{float(amount):g} C for {int(minutes)} minutes")
        self._evaluate()

    def cancel_room_boost(self, room_id: str) -> None:
        if self.room_boosts.pop(room_id, None) is not None:
            label = (self.config.get(CONF_ROOMS) or {}).get(room_id, {}).get("label", room_id)
            self._record("boost", f"{label} boost cancelled")
        self._evaluate()

    def toggle_room_boost(self, room_id: str) -> None:
        if self.boost_minutes_left(room_id) > 0:
            self.cancel_room_boost(room_id)
        else:
            self.start_room_boost(room_id)

    def _effective_target_for_room(self, room: dict[str, Any]) -> float:
        """Effective target including any boost, never above the ceiling."""
        ceiling = self._safe_float(self.config.get(CONF_MAX_ROOM_TARGET, DEFAULT_MAX_ROOM_TARGET))
        target = self._effective_target_for_room_uncapped(room)
        target += self._active_boost_amount(self._room_id_of(room))
        if ceiling is not None and target > ceiling:
            return ceiling
        return target

    def _effective_target_for_room_uncapped(self, room: dict[str, Any]) -> float:
        """Ermittelt die gültige Zieltemperatur."""
        vacation_enabled = bool(
            self.config.get(CONF_VACATION_ENABLED, DEFAULT_VACATION_ENABLED)
        )
        away_enabled = self._is_room_away_active(room)

        if vacation_enabled:
            vacation_temp = self._safe_float(
                self.config.get(
                    CONF_VACATION_TEMPERATURE,
                    DEFAULT_VACATION_TEMPERATURE,
                )
            )
            return (
                vacation_temp
                if vacation_temp is not None
                else float(DEFAULT_VACATION_TEMPERATURE)
            )

        if away_enabled:
            away_temp = self._safe_float(
                room.get(
                    CONF_ROOM_AWAY_TEMPERATURE,
                    DEFAULT_ROOM_AWAY_TEMPERATURE,
                )
            )
            return (
                away_temp
                if away_temp is not None
                else float(DEFAULT_ROOM_AWAY_TEMPERATURE)
            )

        scheduled_target = self._scheduled_target_for_room(room)
        if scheduled_target is not None:
            return scheduled_target

        return self._base_target_for_room(room)

    def _thermostat_min_temp(self, entity_id: str) -> float:
        """Minimale Solltemperatur eines Thermostats lesen."""
        state = self.hass.states.get(entity_id)
        if state:
            min_temp = self._safe_float(state.attributes.get("min_temp"))
            if min_temp is not None:
                return min_temp
        return 5.0

    def _thermostat_max_temp(self, entity_id: str) -> float:
        """Maximum setpoint a valve accepts, fallback 30°C."""
        state = self.hass.states.get(entity_id)
        if state:
            max_temp = self._safe_float(state.attributes.get("max_temp"))
            if max_temp is not None:
                return max_temp
        return 30.0

    def _thermostat_target_step(self, entity_id: str) -> float:
        """Schrittweite des Thermostats lesen, fallback 0.5°C."""
        state = self.hass.states.get(entity_id)
        if state:
            step = self._safe_float(state.attributes.get("target_temp_step"))
            if step is not None and step > 0:
                return step
        return 0.5

    def _round_to_step(self, value: float, step: float) -> float:
        """Zieltemperatur auf Schrittweite runden."""
        if step <= 0:
            return round(value, 1)
        return round(round(value / step) * step, 2)

    def _get_room_control_profile(self, room: dict[str, Any]) -> str:
        """Raum-Regelprofil lesen."""
        profile = str(
            room.get(CONF_ROOM_CONTROL_PROFILE, DEFAULT_ROOM_CONTROL_PROFILE)
        ).strip().lower()

        if profile == CONTROL_PROFILE_SELF_REGULATING:
            return CONTROL_PROFILE_SELF_REGULATING

        if profile == CONTROL_PROFILE_ON_OFF:
            return CONTROL_PROFILE_ON_OFF

        return CONTROL_PROFILE_STANDARD

    def _is_self_regulating_room(self, room: dict[str, Any]) -> bool:
        """Prüfen, ob der Raum ein selbst regelndes Thermostat nutzt."""
        return self._get_room_control_profile(room) == CONTROL_PROFILE_SELF_REGULATING

    def _is_on_off_room(self, room: dict[str, Any]) -> bool:
        """On/off profile, and the room has a sensor to decide with.

        Without a room sensor the valve has to regulate on its own reading,
        so such a room keeps the standard behaviour.
        """
        return (
            self._get_room_control_profile(room) == CONTROL_PROFILE_ON_OFF
            and bool(self._room_sensor_ids(room))
        )

    def _resync_on_off_valve(self, entity_id: str, desired: float) -> None:
        """Send an on/off valve its setpoint again if it has drifted.

        A lost Zigbee command or a valve rejoining can leave it on an old
        setpoint, and normally a setpoint is only sent when it changes.
        Waits ON_OFF_RESYNC_SECS after the last send so a slow valve has
        time to report back before it is asked again.
        """
        state = self.hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return
        actual = self._safe_float(state.attributes.get(ATTR_TEMPERATURE))
        if actual is None or abs(actual - desired) < 0.5:
            return
        min_temp = self._thermostat_min_temp(entity_id)
        if desired <= min_temp + 0.01 and actual <= min_temp + ON_OFF_CLOSE_CLAMP:
            # Asked to close and the valve clamped its minimum (antifrost
            # holds 8 C). That is still shut, so leave it be. Anything
            # higher, such as a setpoint a valve restored after a battery
            # change, is resent even if the valve happens to be shut now
            # because it reads warm next to the radiator.
            return
        last_sent = self._last_command_sent_at.get(entity_id, 0.0)
        if dt_util.now().timestamp() - last_sent < ON_OFF_RESYNC_SECS:
            return
        self._desired_targets.pop(entity_id, None)

    def _get_min_command_interval_for_room(self, room: dict[str, Any]) -> float:
        """Mindestabstand zwischen Befehlen je nach Raumprofil."""
        if self._is_self_regulating_room(room):
            return 120.0
        return 0.0

    def _should_force_send_for_self_regulating(
        self,
        thermostat: str,
        desired: float,
    ) -> bool:
        """Prüfen, ob ein selbst regelndes Thermostat trotz Drosselung sofort
        aktualisiert werden soll, weil sich der berechnete Zielwert geändert hat.
        """
        # Wenn ein anderer Pfad (z.B. Haupt-Thermostat-Logik) denselben Thermostat
        # zwischenzeitlich auf einen anderen Wert gesetzt hat, sofort korrigieren.
        last_sent = self._desired_targets.get(thermostat)
        if last_sent is not None and abs(last_sent - desired) >= 0.5:
            self._last_computed_targets[thermostat] = desired
            return True

        previous_computed = self._last_computed_targets.get(thermostat)

        if previous_computed is None:
            self._last_computed_targets[thermostat] = desired
            return True

        if abs(previous_computed - desired) >= 0.5:
            self._last_computed_targets[thermostat] = desired
            return True

        return False

    def _set_temp_if_needed(
        self,
        entity_id: str,
        temp: float,
        min_interval: float = 0.0,
    ) -> None:
        """Nur schreiben, wenn sich der gewünschte Smartdome-Zielwert geändert hat.

        Optional mit Mindestabstand für selbst regelnde Thermostate.
        """
        step = self._thermostat_target_step(entity_id)
        desired = self._round_to_step(float(temp), step)
        previous = self._desired_targets.get(entity_id)

        if previous is not None and abs(previous - desired) < 0.01:
            return

        now_ts = dt_util.now().timestamp()
        last_sent = self._last_command_sent_at.get(entity_id, 0.0)

        if min_interval > 0 and (now_ts - last_sent) < min_interval:
            return

        self._desired_targets[entity_id] = desired
        self._last_command_sent_at[entity_id] = now_ts

        self._call(CLIMATE_DOMAIN, "set_temperature", {
                    "entity_id": entity_id,
                    ATTR_TEMPERATURE: desired,
                })

    def _turn_switch_if_needed(self, entity_id: str, turn_on: bool) -> None:
        """Switch ein- oder ausschalten, aber nur wenn sich der Zustand ändert."""
        last = self._desired_targets.get(entity_id)
        desired = 1.0 if turn_on else 0.0
        if last is not None and abs(last - desired) < 0.01:
            return
        self._desired_targets[entity_id] = desired
        self._call(SWITCH_DOMAIN, "turn_on" if turn_on else "turn_off", {"entity_id": entity_id})

    def _set_room_switch_if_needed(
        self,
        room: dict[str, Any],
        entity_id: str,
        turn_on: bool,
        force: bool = False,
    ) -> None:
        """Schalter-Aktor eines Raums schalten.

        Es wird nur geschaltet, wenn der aktuelle Zustand abweicht. Mindest-
        Laufzeit und Mindest-Pause schützen Relais und Stellantriebe vor
        häufigem Takten; force=True (z.B. Fensterpause) umgeht diese Sperre.
        """
        state = self.hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return

        is_on = state.state == "on"
        if is_on == turn_on:
            self._switch_command_sent_at.pop(entity_id, None)
            return

        now_ts = dt_util.now().timestamp()

        if not force:
            if is_on:
                min_minutes = self._safe_float(
                    room.get(CONF_ROOM_SWITCH_MIN_ON, DEFAULT_ROOM_SWITCH_MIN_ON)
                )
            else:
                min_minutes = self._safe_float(
                    room.get(CONF_ROOM_SWITCH_MIN_OFF, DEFAULT_ROOM_SWITCH_MIN_OFF)
                )
            min_seconds = max(0.0, (min_minutes or 0.0) * 60.0)
            if now_ts - state.last_changed.timestamp() < min_seconds:
                return

        # Befehl bereits unterwegs → höchstens alle 30 s wiederholen
        pending = self._switch_command_sent_at.get(entity_id)
        if pending is not None and pending[0] == turn_on and now_ts - pending[1] < 30:
            return

        self._switch_command_sent_at[entity_id] = (turn_on, now_ts)
        self._call(entity_id.split(".", 1)[0], "turn_on" if turn_on else "turn_off", {"entity_id": entity_id})

    def _turn_off_disabled_room_switches(self) -> None:
        """Schalter-Aktoren deaktivierter Räume ausschalten."""
        rooms = self.config.get(CONF_ROOMS, {})
        if not isinstance(rooms, dict):
            return
        for room in rooms.values():
            if isinstance(room, dict) and not room.get(CONF_ROOM_ENABLED, True):
                for actuator in self._room_switch_actuators(room):
                    self._set_room_switch_if_needed(room, actuator, False, force=True)

    def _set_hvac_mode_if_needed(self, entity_id: str, hvac_mode: str) -> None:
        """HVAC-Modus setzen, aber nur wenn er sich geändert hat."""
        if self._last_hvac_mode.get(entity_id) == hvac_mode:
            return
        self._last_hvac_mode[entity_id] = hvac_mode
        self._call(CLIMATE_DOMAIN, "set_hvac_mode", {"entity_id": entity_id, "hvac_mode": hvac_mode})

    def _set_fan_mode_if_needed(self, entity_id: str, fan_mode: str) -> None:
        """Lüftermodus setzen, aber nur wenn er sich geändert hat."""
        if self._last_fan_mode.get(entity_id) == fan_mode:
            return
        self._last_fan_mode[entity_id] = fan_mode
        self._call(CLIMATE_DOMAIN, "set_fan_mode", {"entity_id": entity_id, "fan_mode": fan_mode})

    def _set_preset_mode_if_needed(self, entity_id: str, preset_mode: str) -> None:
        """Preset-Modus setzen, aber nur wenn er sich geändert hat."""
        if self._last_preset_mode.get(entity_id) == preset_mode:
            return
        self._last_preset_mode[entity_id] = preset_mode
        self._call(CLIMATE_DOMAIN, "set_preset_mode", {"entity_id": entity_id, "preset_mode": preset_mode})

    # ------------------------------------------------------------------
    # Home Heat Control: single gate for every command
    # ------------------------------------------------------------------

    def is_watch_only(self) -> bool:
        return bool(self.config.get(CONF_WATCH_ONLY, DEFAULT_WATCH_ONLY))

    def _record(self, kind: str, message: str, **extra: Any) -> None:
        entry = {
            "time": dt_util.now().isoformat(timespec="seconds"),
            "kind": kind,
            "message": message,
            **extra,
        }
        self.decisions.appendleft(entry)
        async_dispatcher_send(self.hass, SIGNAL_DECISIONS_UPDATED)

    def _call(self, domain: str, service: str, data: dict[str, Any]) -> None:
        """Send a command, or in watch-only mode just record it."""
        target = data.get("entity_id", "")
        detail = {k: v for k, v in data.items() if k != "entity_id"}
        text = f"{domain}.{service} {target} {detail}".strip()
        if self.is_watch_only():
            _LOGGER.debug("Watch-only, not sent: %s", text)
            self._record("would_send", text)
            return
        self._record("sent", text)
        self.hass.async_create_task(
            self.hass.services.async_call(domain, service, data, blocking=True)
        )

    def _notify(self, title: str, message: str) -> None:
        _LOGGER.warning("%s: %s", title, message)
        self._record("alert", f"{title}: {message}")
        if self.is_watch_only():
            return
        self.hass.async_create_task(
            self.hass.services.async_call(
                "persistent_notification",
                "create",
                {"title": title, "message": message, "notification_id": "home_heat_control_boiler"},
                blocking=False,
            )
        )

    def alert(
        self, key: str, title: str, message: str, *, critical: bool = False
    ) -> None:
        """Raise a safety alert once until it is cleared.

        Alerts are sent even in watch-only mode: they are not commands to the
        heating, and they are how a fault is noticed."""
        if key in self._alerts_active:
            return
        self._alerts_active.add(key)
        _LOGGER.warning("%s: %s", title, message)
        self._record("alert", f"{title}: {message}")
        self.hass.async_create_task(
            self.hass.services.async_call(
                "persistent_notification",
                "create",
                {"title": title, "message": message,
                 "notification_id": f"home_heat_control_{key}"},
                blocking=False,
            )
        )
        target = str(self.config.get("notify_action") or "")
        if "." in target:
            domain, service = target.split(".", 1)
            data: dict[str, Any] = {"title": title, "message": message}
            if critical:
                data["data"] = {"push": {"interruption-level": "critical"}}
            if self.hass.services.has_service(domain, service):
                self.hass.async_create_task(
                    self.hass.services.async_call(domain, service, data, blocking=False)
                )

    def clear_alert(self, key: str, message: str | None = None) -> None:
        if key not in self._alerts_active:
            return
        self._alerts_active.discard(key)
        if message:
            self._record("alert", message)
        self.hass.async_create_task(
            self.hass.services.async_call(
                "persistent_notification",
                "dismiss",
                {"notification_id": f"home_heat_control_{key}"},
                blocking=False,
            )
        )

    def _valve_silent_minutes(self, state) -> float:
        heard = getattr(state, "last_reported", None) or state.last_updated
        return (dt_util.utcnow() - heard).total_seconds() / 60

    def _valve_offline_limit(self) -> float | None:
        limit = self._safe_float(
            self.config.get(CONF_VALVE_OFFLINE_MINUTES, DEFAULT_VALVE_OFFLINE_MINUTES)
        )
        return limit if limit and limit > 0 else None

    def _can_probe(self, entity_id: str) -> bool:
        state = self.hass.states.get(entity_id)
        return (
            not self.is_watch_only()
            and state is not None
            and self._safe_float(state.attributes.get(ATTR_TEMPERATURE)) is not None
        )

    def valve_offline_reason(self, entity_id: str) -> str | None:
        """Why a radiator valve cannot be trusted to follow commands."""
        state = self.hass.states.get(entity_id)
        now_ts = dt_util.utcnow().timestamp()
        in_grace = now_ts - self._valves_since < VALVE_OFFLINE_GRACE_SECONDS
        if state is None:
            return None if in_grace else "missing"
        if state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            # Restarts make every Zigbee valve briefly unavailable: wait.
            if in_grace or now_ts - state.last_changed.timestamp() < VALVE_OFFLINE_GRACE_SECONDS:
                return None
            return f"{state.state} for {int((now_ts - state.last_changed.timestamp()) // 60)} min"
        failed_at = self._probe_failed.get(entity_id)
        if failed_at is not None:
            if state.last_updated.timestamp() > failed_at:
                self._probe_failed.pop(entity_id, None)
                # It may have missed our commands: resend them.
                self._desired_targets.pop(entity_id, None)
            else:
                return "not answering"
        limit = self._valve_offline_limit()
        if limit and self._valve_silent_minutes(state) > limit:
            # A valve we can check is only offline once it fails the check.
            if self._can_probe(entity_id):
                return None
            return f"silent for {int(self._valve_silent_minutes(state) // 60)} h"
        return None

    def _probe_valve(self, valve: str, why: str) -> None:
        """Nudge a valve's setpoint one step and see if it reports back."""
        state = self.hass.states.get(valve)
        current = self._safe_float(state.attributes.get(ATTR_TEMPERATURE)) if state else None
        if current is None:
            return
        step = self._thermostat_target_step(valve) or 0.5
        nudged = current + step
        if nudged > self._thermostat_max_temp(valve):
            nudged = current - step
        now_ts = dt_util.utcnow().timestamp()
        restore = self._desired_targets.get(valve, current)
        self._probes[valve] = {"sent": now_ts, "value": nudged, "restore": restore}
        self._last_probe[valve] = now_ts
        self.valve_checks[valve] = f"checking ({why})"
        self._record("valve_check", f"Checking {valve} ({why}): setpoint {current:g} -> {nudged:g}")
        self._call(CLIMATE_DOMAIN, "set_temperature", {"entity_id": valve, ATTR_TEMPERATURE: nudged})

    def _finish_probe(self, valve: str, answered: bool) -> None:
        probe = self._probes.pop(valve)
        if answered:
            self._probe_failed.pop(valve, None)
            self.valve_checks[valve] = "answered"
            self._record("valve_check", f"{valve} answered the check")
        else:
            self._probe_failed[valve] = probe["sent"]
            self.valve_checks[valve] = "did not answer"
            self._record("valve_check", f"{valve} did not answer within "
                         f"{VALVE_PROBE_REPLY_SECONDS // 60} min")
        # Put back the setpoint Home Heat wants now (it may have changed since).
        restore = self._desired_targets.get(valve, probe["restore"])
        self._call(CLIMATE_DOMAIN, "set_temperature",
                   {"entity_id": valve, ATTR_TEMPERATURE: restore})

    def _collect_valve_answers(self) -> None:
        """Settle pending valve checks: answered, or out of time."""
        now_ts = dt_util.utcnow().timestamp()
        for valve, probe in list(self._probes.items()):
            state = self.hass.states.get(valve)
            if state is not None and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN) \
                    and state.last_updated.timestamp() >= probe["sent"]:
                self._finish_probe(valve, True)
            elif now_ts - probe["sent"] >= VALVE_PROBE_REPLY_SECONDS:
                self._finish_probe(valve, False)

    def _run_valve_checks(
        self, rooms: dict[str, Any], room_states: dict[str, dict[str, Any]], margin: float
    ) -> None:
        """Start checks on valves in overheating rooms and long-quiet valves."""
        now_ts = dt_util.utcnow().timestamp()
        # Not straight after a start: let the valves come back and Home Heat
        # send its own setpoints first.
        if not self._last_room_states or now_ts - self._valves_since < VALVE_OFFLINE_GRACE_SECONDS:
            return
        if self.is_watch_only():
            return
        limit = self._valve_offline_limit()
        for room_id, room in rooms.items():
            rs = room_states.get(room_id) or {}
            actual, target = rs.get("actual"), rs.get("target")
            hot = (
                actual is not None and target is not None
                and float(actual) >= float(target) + margin
                and rs.get("state") != ROOM_STATE_HEATING
            )
            for valve in self._room_thermostats(room):
                state = self.hass.states.get(valve)
                if (
                    state is None
                    or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN)
                    or valve in self._probes
                    or valve in self._probe_failed
                    or not self._can_probe(valve)
                    or now_ts - self._last_probe.get(valve, 0.0) < VALVE_PROBE_INTERVAL_SECONDS
                ):
                    continue
                if hot:
                    self._probe_valve(valve, "room overheating")
                elif limit and self._valve_silent_minutes(state) > limit:
                    self._probe_valve(valve, "quiet for a long time")

    def _check_valves_and_overheat(
        self, rooms: dict[str, Any], room_states: dict[str, dict[str, Any]]
    ) -> None:
        """Alert on offline valves and find rooms overheating through one."""
        margin = self._safe_float(
            self.config.get(CONF_OVERHEAT_MARGIN, DEFAULT_OVERHEAT_MARGIN)
        )
        if margin is None:
            margin = DEFAULT_OVERHEAT_MARGIN
        self._run_valve_checks(rooms, room_states, margin)
        offline: dict[str, str] = {}
        for room_id, room in rooms.items():
            for valve in self._room_thermostats(room):
                reason = self.valve_offline_reason(valve)
                if reason:
                    offline[valve] = reason
        for valve, reason in offline.items():
            self.alert(
                f"valve_offline_{valve}",
                "Radiator valve offline",
                f"{valve} is {reason}. Home Assistant cannot open or close it, so "
                "its room may overheat or go cold. Check its battery and Zigbee "
                "connection.",
            )
        for valve in list(self.offline_valves):
            if valve not in offline:
                self.clear_alert(f"valve_offline_{valve}", f"{valve} is back online")
        self.offline_valves = offline

        # When each room last wanted its valves open (heating, or holding
        # residual heat). Counted from Home Heat's start for a fresh room.
        now_ts = dt_util.utcnow().timestamp()
        wants = getattr(self, "_wants_heat_until", None)
        if wants is None:
            wants = self._wants_heat_until = {}
        for room_id in rooms:
            if (room_states.get(room_id) or {}).get("state") in (
                ROOM_STATE_HEATING, ROOM_STATE_RESIDUAL_HOLD
            ):
                wants[room_id] = now_ts
            else:
                wants.setdefault(room_id, self._valves_since)

        overheat: dict[str, str] = {}
        for room_id, room in rooms.items():
            rs = room_states.get(room_id) or {}
            actual, target = rs.get("actual"), rs.get("target")
            if actual is None or target is None:
                continue
            label = str(room.get(CONF_ROOM_LABEL, room_id))
            limit = float(target) + margin
            if label in self.overheat_rooms:
                limit -= OVERHEAT_RELEASE
            if actual < limit:
                continue
            culprits = []
            for valve in self._room_thermostats(room):
                if valve in offline:
                    culprits.append(f"{valve} offline")
                else:
                    st = self.hass.states.get(valve)
                    if (
                        st is not None
                        and now_ts - wants[room_id] >= STILL_HEATING_GRACE_SECONDS
                        and st.attributes.get("hvac_action") == "heating"
                    ):
                        culprits.append(f"{valve} still heating")
            if culprits:
                overheat[label] = (
                    f"{actual:.1f} C against a {float(target):g} C target ("
                    + ", ".join(culprits) + ")"
                )
        for label, why in overheat.items():
            blocks = bool(self.config.get(
                CONF_OVERHEAT_BLOCKS_BOILER, DEFAULT_OVERHEAT_BLOCKS_BOILER))
            self.alert(
                f"overheat_{label}",
                f"{label} overheating",
                f"{label} is {why}. "
                + ("The boiler is held off until it cools."
                   if blocks else "Overheat protection is off, so the boiler keeps running."),
                critical=True,
            )
        for label in list(self.overheat_rooms):
            if label not in overheat:
                self.clear_alert(f"overheat_{label}", f"{label} no longer overheating")
        self.overheat_rooms = overheat

    def _room_boiler_block_reason(
        self, room_id: str, room: dict[str, Any], actual: float | None
    ) -> str | None:
        """Why a heating room must NOT call the boiler, or None if it may."""
        thermostats = self._room_thermostats(room)
        has_ufh = self.ufh.room_has_zone(room_id)
        if not (thermostats or self._room_switch_actuators(room) or has_ufh):
            return "no radiator valve"
        if (
            thermostats
            and not self._room_switch_actuators(room)
            and not has_ufh
            and all(self.valve_offline_reason(t) for t in thermostats)
        ):
            return "radiator valve offline"
        if actual is None:
            return "no thermometer reading"
        if not (ROOM_TEMP_PLAUSIBLE_MIN <= actual <= ROOM_TEMP_PLAUSIBLE_MAX):
            return f"implausible reading {actual:.1f}"
        if room_id in self._room_sensor_fault:
            return "thermometer fault"
        return None

    def _boiler_setting(self, key: str, default: float) -> float:
        value = self._safe_float(self.config.get(key, default))
        return float(default) if value is None else value

    def _decide_boiler(self, raw_demand: bool) -> bool:
        """Apply cooling lock-out, run limit and anti short-cycling."""
        now_ts = dt_util.now().timestamp()
        demand = raw_demand
        reason = "room calling" if raw_demand else "no room calling"

        if demand and self._is_cooling_active():
            demand, reason = False, "cooling active"

        if (
            demand
            and self.overheat_rooms
            and self.config.get(CONF_OVERHEAT_BLOCKS_BOILER, DEFAULT_OVERHEAT_BLOCKS_BOILER)
        ):
            demand = False
            reason = "overheat protection: " + ", ".join(self.overheat_rooms)

        max_run = self._boiler_setting(CONF_BOILER_MAX_RUN_MINUTES, DEFAULT_BOILER_MAX_RUN_MINUTES)
        rest = self._boiler_setting(CONF_BOILER_REST_MINUTES, DEFAULT_BOILER_REST_MINUTES)
        if now_ts < self._boiler_rest_until:
            if demand:
                demand, reason = False, "resting after run limit"
        elif demand and max_run > 0 and self._boiler_on_since is not None:
            if now_ts - self._boiler_on_since >= max_run * 60:
                self._boiler_rest_until = now_ts + rest * 60
                demand, reason = False, "run limit reached"
                self._notify(
                    "Heating run limit",
                    f"The boiler has been on for {int(max_run)} minutes without a break. "
                    f"It is resting for {int(rest)} minutes. Rooms calling: "
                    f"{', '.join(self.boiler_calling_rooms) or 'none'}.",
                )

        # Anti short-cycling, only for ordinary demand changes.
        if demand != self._boiler_on and reason in ("room calling", "no room calling"):
            held = now_ts - self._boiler_changed_at
            min_on = self._boiler_setting(CONF_BOILER_MIN_ON_MINUTES, DEFAULT_BOILER_MIN_ON_MINUTES) * 60
            min_off = self._boiler_setting(CONF_BOILER_MIN_OFF_MINUTES, DEFAULT_BOILER_MIN_OFF_MINUTES) * 60
            if self._boiler_on and held < min_on:
                demand, reason = True, "minimum on time"
            elif not self._boiler_on and held < min_off and self._boiler_changed_at:
                demand, reason = False, "minimum off time"

        if demand != self._boiler_on:
            self._boiler_on = demand
            self._boiler_changed_at = now_ts
            self._record("boiler", f"Boiler {'ON' if demand else 'OFF'} ({reason})",
                         rooms=list(self.boiler_calling_rooms))
        if demand:
            if self._boiler_on_since is None:
                self._boiler_on_since = now_ts
        else:
            self._boiler_on_since = None

        changed = demand != self.boiler_demand or reason != self.boiler_reason
        self.boiler_demand = demand
        self.boiler_reason = reason
        if changed:
            async_dispatcher_send(self.hass, SIGNAL_DECISIONS_UPDATED)
        return demand

    def _enforce_main_switch(self, entity_id: str, turn_on: bool) -> None:
        """Keep the boiler relay matching the decision, even after a restart
        or a manual change, re-sending at most every 60 seconds."""
        if self.is_watch_only():
            # Smartdome may still own the relay, so only record changes in
            # our own decision rather than fighting the relay's real state.
            self._turn_switch_if_needed(entity_id, turn_on)
            return
        state = self.hass.states.get(entity_id)
        if state is not None and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            if (state.state == "on") == turn_on:
                self._desired_targets[entity_id] = 1.0 if turn_on else 0.0
                return
            now_ts = dt_util.now().timestamp()
            if now_ts - self._last_command_sent_at.get(entity_id, 0.0) >= 60:
                self._desired_targets.pop(entity_id, None)
                self._last_command_sent_at[entity_id] = now_ts
        self._turn_switch_if_needed(entity_id, turn_on)

    def _is_cooling_active(self) -> bool:
        """Prüfen ob der Kühlmodus aktiv ist (manuell oder automatisch)."""
        if self.config.get(CONF_COOLING_ENABLED, DEFAULT_COOLING_ENABLED):
            return True
        if self.config.get(CONF_COOLING_AUTO, DEFAULT_COOLING_AUTO):
            outdoor_sensor = self.config.get(CONF_OUTDOOR_SENSOR, "")
            threshold = float(self.config.get(CONF_COOLING_THRESHOLD, DEFAULT_COOLING_THRESHOLD))
            if outdoor_sensor:
                sensor_state = self.hass.states.get(outdoor_sensor)
                if sensor_state is not None:
                    try:
                        return float(sensor_state.state) >= threshold
                    except (ValueError, TypeError):
                        pass
        return False

    def _get_heating_mode(self) -> str:
        """Globalen Heizmodus lesen."""
        return str(self.config.get(CONF_HEATING_MODE, DEFAULT_HEATING_MODE))

    def _get_room_heating_mode(self, room: dict[str, Any]) -> str:
        """Heizmodus für einen Raum lesen (room-Override oder globaler Modus)."""
        room_mode = str(room.get(CONF_ROOM_HEATING_MODE, "")).strip()
        if room_mode in (HEATING_MODE_COMFORT, HEATING_MODE_BALANCED, HEATING_MODE_ENERGY, HEATING_MODE_ADAPTIVE):
            return room_mode
        return self._get_heating_mode()

    def _get_energy_residual_heat_hold_seconds(self) -> int:
        """Nachlaufzeit im Energy Mode."""
        value = self._safe_float(
            self.config.get(
                CONF_ENERGY_RESIDUAL_HEAT_HOLD,
                DEFAULT_ENERGY_RESIDUAL_HEAT_HOLD,
            )
        )
        if value is None:
            return int(DEFAULT_ENERGY_RESIDUAL_HEAT_HOLD)
        return max(0, int(value))

    def _get_bucket_key(self, duration_secs: float) -> str:
        """Bucket-Schlüssel anhand der Heizdauer bestimmen."""
        if duration_secs < ADAPTIVE_BUCKET_SHORT_MAX_SECS:
            return "short"
        if duration_secs < ADAPTIVE_BUCKET_MEDIUM_MAX_SECS:
            return "medium"
        return "long"

    def _get_learned_overshoot_for_bucket(
        self,
        room: dict[str, Any],
        bucket: str,
    ) -> float:
        """Gelernten Overshoot-Wert für einen bestimmten Bucket lesen."""
        key_map = {
            "short": (CONF_ROOM_LEARNED_OVERSHOOT_SHORT, DEFAULT_ADAPTIVE_OVERSHOOT_SHORT),
            "medium": (CONF_ROOM_LEARNED_OVERSHOOT_MEDIUM, DEFAULT_ADAPTIVE_OVERSHOOT_MEDIUM),
            "long": (CONF_ROOM_LEARNED_OVERSHOOT_LONG, DEFAULT_ADAPTIVE_OVERSHOOT_LONG),
        }
        key, default = key_map[bucket]
        return float(room.get(key, default))

    def _get_predicted_overshoot(self, room: dict[str, Any], tolerance: float) -> float:
        """Vorhergesagten Overshoot anhand der aktuellen Heizdauer bestimmen.

        Wird auf tolerance * 0.9 begrenzt damit die Stoppbedingung immer
        oberhalb der Startbedingung liegt und keine sofortige Oszillation
        entsteht.
        """
        start_ts = room.get(CONF_ROOM_CYCLE_START_TS)
        if start_ts is None:
            bucket = "medium"
        else:
            duration = dt_util.now().timestamp() - float(start_ts)
            bucket = self._get_bucket_key(duration)

        predicted = self._get_learned_overshoot_for_bucket(room, bucket)
        return min(predicted, tolerance * 0.9)

    def _get_idle_target_for_room(
        self,
        room_id: str,
        room: dict[str, Any],
        thermostat_id: str,
        target_temp: float,
    ) -> float:
        """Fester Idle-Sollwert je nach Modus."""
        mode = self._get_room_heating_mode(room)
        min_temp = self._thermostat_min_temp(thermostat_id)
        step = self._thermostat_target_step(thermostat_id)

        if mode == HEATING_MODE_COMFORT:
            return self._round_to_step(target_temp, step)

        if mode == HEATING_MODE_BALANCED:
            return self._round_to_step(max(min_temp, target_temp - 1.0), step)

        if mode == HEATING_MODE_ENERGY:
            return self._round_to_step(min_temp, step)

        if mode == HEATING_MODE_ADAPTIVE:
            avg_learned = (
                self._get_learned_overshoot_for_bucket(room, "short")
                + self._get_learned_overshoot_for_bucket(room, "medium")
                + self._get_learned_overshoot_for_bucket(room, "long")
            ) / 3.0
            avg_learned = max(0.2, min(1.0, avg_learned))
            return self._round_to_step(max(min_temp, target_temp - avg_learned), step)

        return self._round_to_step(target_temp, step)

    def _get_heating_target_for_room(
        self,
        thermostat_id: str,
        target_temp: float,
        boost_delta: float,
    ) -> float:
        """Fester Heiz-Sollwert."""
        step = self._thermostat_target_step(thermostat_id)
        return self._round_to_step(target_temp + boost_delta, step)

    def _get_residual_hold_target_for_room(
        self,
        thermostat_id: str,
        target_temp: float,
    ) -> float:
        """Fester Sollwert während Restwärme-Nachlauf."""
        step = self._thermostat_target_step(thermostat_id)
        return self._round_to_step(target_temp, step)

    def _reset_runtime_states(self) -> None:
        """Laufzeit-Heizzustände zurücksetzen."""
        for room in self._active_rooms().values():
            room[CONF_ROOM_HEATING_CYCLE_ACTIVE] = False
            room[CONF_ROOM_CYCLE_TARGET_TEMP] = None
            room[CONF_ROOM_CYCLE_PEAK_TEMP] = None
            room[CONF_ROOM_CYCLE_PEAKED] = False

        self._desired_targets.clear()
        self._last_computed_targets.clear()
        self._room_state.clear()
        self._last_room_states.clear()
        self._residual_heat_hold_until.clear()
        self._last_command_sent_at.clear()
        self._room_sensor_missing_since.clear()
        self._room_sensor_fault.clear()
        self._outdoor_cutoff_latched = False
        self._last_applied_room_state.clear()
        self._circuit_heating_active.clear()
        self._last_hvac_mode.clear()
        self._last_fan_mode.clear()
        self._last_preset_mode.clear()
        self._switch_command_sent_at.clear()

    def _restore_non_boost_targets(self) -> None:
        """Thermostate beim Deaktivieren auf normale Zielwerte zurücksetzen."""
        rooms = self._active_rooms()

        for room_id, room in rooms.items():
            # Relais regeln nicht selbst → beim Deaktivieren ausschalten
            for actuator in self._room_switch_actuators(room):
                self._set_room_switch_if_needed(room, actuator, False, force=True)

            thermostats = self._room_thermostats(room)
            if not thermostats:
                continue

            target = self._effective_target_for_room(room)
            min_interval = self._get_min_command_interval_for_room(room)
            for thermostat in thermostats:
                idle_target = self._get_idle_target_for_room(
                    room_id,
                    room,
                    thermostat,
                    target,
                )
                self._set_temp_if_needed(
                    thermostat,
                    idle_target,
                    min_interval=min_interval,
                )

        circuits = self.config.get(CONF_CIRCUITS, {})
        if circuits and isinstance(circuits, dict):
            for circuit in circuits.values():
                if not isinstance(circuit, dict):
                    continue
                ct = self._as_entity_id(circuit.get(CONF_CIRCUIT_MAIN_THERMOSTAT))
                if not ct:
                    continue
                self._set_temp_if_needed(ct, self._thermostat_min_temp(ct))
        else:
            main_thermostat = self._as_entity_id(self.config.get(CONF_MAIN_THERMOSTAT))
            if main_thermostat:
                self._set_temp_if_needed(
                    main_thermostat, self._thermostat_min_temp(main_thermostat)
                )

    def _update_room_state(
        self,
        room_id: str,
        room: dict[str, Any],
        target: float,
        actual: float | None,
        pause_active: bool,
        tolerance: float,
        predicted_overshoot: float = 0.0,
    ) -> str:
        """Raumzustand bestimmen und nur bei echten Zustandswechseln ändern."""
        current_state = self._room_state.get(room_id, ROOM_STATE_IDLE)
        mode = self._get_room_heating_mode(room)
        now_ts = dt_util.now().timestamp()

        if pause_active:
            self._room_state[room_id] = ROOM_STATE_IDLE
            self._residual_heat_hold_until.pop(room_id, None)
            return ROOM_STATE_IDLE

        if actual is None:
            # Sensor vorübergehend nicht verfügbar: aktuellen Zustand einfrieren.
            # Wenn der Raum bereits heizte, weiter heizen – nicht abrupt stoppen,
            # nur weil ein Sensor kurz "unavailable" meldet.
            # Heizung STARTEN ohne Sensor ist nicht erlaubt (bleibt IDLE).
            # Fehlt der Messwert eines eingetragenen Sensors länger als 5 min,
            # gilt der Raum als gestört und heizt nicht mehr (kein Dauer-Boost).
            # Räume ohne eingetragenen Sensor sind davon nicht betroffen.
            if self._room_sensor_ids(room):
                missing_since = self._room_sensor_missing_since.setdefault(
                    room_id, now_ts
                )
                if now_ts - missing_since >= 300:
                    if room_id not in self._room_sensor_fault:
                        _LOGGER.warning(
                            "%s: room thermometer has sent nothing for 5 minutes, heating stopped for this room",
                            room.get("label", room_id),
                        )
                    self._room_sensor_fault.add(room_id)
                    self._room_state[room_id] = ROOM_STATE_IDLE
                    self._residual_heat_hold_until.pop(room_id, None)
                    return ROOM_STATE_IDLE
            return self._room_state.get(room_id, ROOM_STATE_IDLE)

        self._room_sensor_missing_since.pop(room_id, None)
        self._room_sensor_fault.discard(room_id)

        if current_state == ROOM_STATE_IDLE:
            if actual < (target - tolerance):
                self._room_state[room_id] = ROOM_STATE_HEATING
                self._residual_heat_hold_until.pop(room_id, None)
                return ROOM_STATE_HEATING

        stop_at = target - predicted_overshoot
        if current_state == ROOM_STATE_HEATING and actual >= stop_at:
            if mode == HEATING_MODE_ENERGY:
                hold_seconds = self._get_energy_residual_heat_hold_seconds()
                if hold_seconds > 0:
                    self._residual_heat_hold_until[room_id] = now_ts + hold_seconds
                    self._room_state[room_id] = ROOM_STATE_RESIDUAL_HOLD
                    return ROOM_STATE_RESIDUAL_HOLD

            self._room_state[room_id] = ROOM_STATE_IDLE
            return ROOM_STATE_IDLE

        if current_state == ROOM_STATE_RESIDUAL_HOLD:
            hold_until = self._residual_heat_hold_until.get(room_id, 0.0)
            if now_ts >= hold_until:
                self._residual_heat_hold_until.pop(room_id, None)
                self._room_state[room_id] = ROOM_STATE_IDLE
                return ROOM_STATE_IDLE

        return self._room_state.get(room_id, ROOM_STATE_IDLE)

    def _start_room_heating_cycle(
        self,
        room: dict[str, Any],
        target_temp: float,
        current_temp: float | None,
    ) -> None:
        """Heizzyklus für Lernlogik starten oder fortführen."""
        if current_temp is None:
            return

        if room.get(CONF_ROOM_HEATING_CYCLE_ACTIVE):
            if room.get(CONF_ROOM_CYCLE_PEAKED):
                # Previous cycle peaked but never finished (temperature didn't
                # drop back below target before the next heat request came in).
                # Force-finish it so learning is recorded, then start fresh.
                self._finish_room_heating_cycle(room)
            else:
                peak = room.get(CONF_ROOM_CYCLE_PEAK_TEMP)
                if peak is None or current_temp > peak:
                    room[CONF_ROOM_CYCLE_PEAK_TEMP] = current_temp
                return

        room[CONF_ROOM_HEATING_CYCLE_ACTIVE] = True
        room[CONF_ROOM_CYCLE_TARGET_TEMP] = target_temp
        room[CONF_ROOM_CYCLE_PEAK_TEMP] = current_temp
        room[CONF_ROOM_CYCLE_START_TS] = dt_util.now().timestamp()

    def _update_room_cycle_peak(
        self,
        room: dict[str, Any],
        current_temp: float | None,
    ) -> None:
        """Maximale Temperatur während/kurz nach Heizphase nachführen."""
        if current_temp is None:
            return

        if not room.get(CONF_ROOM_HEATING_CYCLE_ACTIVE):
            return

        peak = room.get(CONF_ROOM_CYCLE_PEAK_TEMP)
        if peak is None or current_temp > peak:
            room[CONF_ROOM_CYCLE_PEAK_TEMP] = current_temp

    def _finish_room_heating_cycle(self, room: dict[str, Any]) -> None:
        """Overshoot messen, richtigen Bucket updaten und Werte persistieren."""
        if not room.get(CONF_ROOM_HEATING_CYCLE_ACTIVE):
            return

        target = room.get(CONF_ROOM_CYCLE_TARGET_TEMP)
        peak = room.get(CONF_ROOM_CYCLE_PEAK_TEMP)
        start_ts = room.get(CONF_ROOM_CYCLE_START_TS)

        if target is not None and peak is not None and start_ts is not None:
            duration = dt_util.now().timestamp() - float(start_ts)
            overshoot = max(0.0, float(peak) - float(target))
            bucket = self._get_bucket_key(duration)

            key_map = {
                "short": (CONF_ROOM_LEARNED_OVERSHOOT_SHORT, DEFAULT_ADAPTIVE_OVERSHOOT_SHORT),
                "medium": (CONF_ROOM_LEARNED_OVERSHOOT_MEDIUM, DEFAULT_ADAPTIVE_OVERSHOOT_MEDIUM),
                "long": (CONF_ROOM_LEARNED_OVERSHOOT_LONG, DEFAULT_ADAPTIVE_OVERSHOOT_LONG),
            }
            key, default = key_map[bucket]
            old_value = float(room.get(key, default))
            new_value = (old_value * 0.7) + (overshoot * 0.3)
            room[key] = round(new_value, 2)

            # Durchschnitt aller Buckets als Anzeigewert speichern
            avg = (
                self._get_learned_overshoot_for_bucket(room, "short")
                + self._get_learned_overshoot_for_bucket(room, "medium")
                + self._get_learned_overshoot_for_bucket(room, "long")
            ) / 3.0
            room[CONF_ROOM_LEARNED_OVERSHOOT] = round(avg, 2)

            self._persist_learned_values()

        room[CONF_ROOM_HEATING_CYCLE_ACTIVE] = False
        room[CONF_ROOM_CYCLE_TARGET_TEMP] = None
        room[CONF_ROOM_CYCLE_PEAK_TEMP] = None
        room[CONF_ROOM_CYCLE_START_TS] = None
        room[CONF_ROOM_CYCLE_PEAKED] = False

    def _is_outdoor_cutoff_active(self) -> bool:
        """Prüfen ob die Außentemperatur-Abschaltung aktiv ist."""
        if not bool(
            self.config.get(CONF_OUTDOOR_TEMP_CUTOFF_ENABLED, DEFAULT_OUTDOOR_TEMP_CUTOFF_ENABLED)
        ):
            return False
        outdoor_sensor = self._as_entity_id(self.config.get(CONF_OUTDOOR_SENSOR))
        if not outdoor_sensor:
            return False
        outdoor_temp = self._get_state_float(outdoor_sensor)
        if outdoor_temp is None:
            return False
        cutoff = self._safe_float(
            self.config.get(CONF_OUTDOOR_TEMP_CUTOFF, DEFAULT_OUTDOOR_TEMP_CUTOFF)
        )
        if cutoff is None:
            cutoff = float(DEFAULT_OUTDOOR_TEMP_CUTOFF)
        hysteresis = self._safe_float(
            self.config.get(
                CONF_OUTDOOR_CUTOFF_HYSTERESIS, DEFAULT_OUTDOOR_CUTOFF_HYSTERESIS
            )
        )
        if hysteresis is None:
            hysteresis = float(DEFAULT_OUTDOOR_CUTOFF_HYSTERESIS)
        hysteresis = max(0.0, hysteresis)
        # Einschalten ab cutoff, wieder freigeben erst unter cutoff - hysterese,
        # damit die Sperre bei schwankender Außentemperatur nicht flattert.
        if self._outdoor_cutoff_latched:
            if outdoor_temp < cutoff - hysteresis:
                self._outdoor_cutoff_latched = False
        elif outdoor_temp >= cutoff:
            self._outdoor_cutoff_latched = True
        return self._outdoor_cutoff_latched

    def _outdoor_min_room_temperature(self) -> float | None:
        """Mindest-Raumtemperatur während der Außensperre (None = aus)."""
        minimum = self._safe_float(
            self.config.get(
                CONF_OUTDOOR_MIN_ROOM_TEMPERATURE, DEFAULT_OUTDOOR_MIN_ROOM_TEMPERATURE
            )
        )
        if minimum is None or minimum <= 0:
            return None
        return minimum

    def _evaluate(self) -> None:
        """Heizlogik auswerten."""
        if not self._enabled:
            return

        rooms = self._active_rooms()
        self._collect_valve_answers()

        boost_delta = self._safe_float(
            self.config.get(CONF_BOOST_DELTA, DEFAULT_BOOST_DELTA)
        )
        tolerance = self._safe_float(
            self.config.get(CONF_TOLERANCE, DEFAULT_TOLERANCE)
        )

        if boost_delta is None:
            boost_delta = float(DEFAULT_BOOST_DELTA)
        if tolerance is None:
            tolerance = float(DEFAULT_TOLERANCE)

        room_states: dict[str, dict[str, Any]] = {}

        outdoor_cutoff_active = self._is_outdoor_cutoff_active()
        outdoor_minimum = (
            self._outdoor_min_room_temperature() if outdoor_cutoff_active else None
        )
        if outdoor_cutoff_active:
            _LOGGER.debug(
                "Außentemperatur-Abschaltung aktiv – Mindesttemperatur: %s",
                outdoor_minimum,
            )

        for room_id, room in rooms.items():
            actual = self._room_temp(room)
            target = self._effective_target_for_room(room)
            pause_active = self._window_pause_active(room_id, room)
            mode = self._get_room_heating_mode(room)
            room_tolerance = self._room_tolerance(room, tolerance)

            predicted_overshoot = (
                self._get_predicted_overshoot(room, room_tolerance)
                if mode == HEATING_MODE_ADAPTIVE
                else 0.0
            )

            # Bei Außensperre mit Mindesttemperatur wird nur bis zu dieser
            # reduzierten Temperatur geregelt. Die Zustandsmaschine wird genau
            # einmal gegen den wirksamen Sollwert ausgewertet.
            control_target = (
                min(target, outdoor_minimum) if outdoor_minimum is not None else target
            )
            minimum_active = outdoor_minimum is not None and control_target < target

            state = self._update_room_state(
                room_id=room_id,
                room=room,
                target=control_target,
                actual=actual,
                pause_active=pause_active,
                tolerance=room_tolerance,
                predicted_overshoot=0.0 if minimum_active else predicted_overshoot,
            )

            # Außentemperatur-Abschaltung ohne Mindesttemperatur: Heizung
            # unterdrücken, Raumthermostate auf normalem Idle-Sollwert belassen.
            if (
                outdoor_cutoff_active
                and outdoor_minimum is None
                and state == ROOM_STATE_HEATING
            ):
                state = ROOM_STATE_IDLE
                self._room_state[room_id] = ROOM_STATE_IDLE

            block_reason = (
                self._room_boiler_block_reason(room_id, room, actual)
                if state == ROOM_STATE_HEATING
                else None
            )
            room_states[room_id] = {
                "boiler_block_reason": block_reason,
                "actual": actual,
                "target": target,
                "control_target": control_target,
                "state": state,
                "pause_active": pause_active,
                "outdoor_cutoff_active": outdoor_cutoff_active,
                "outdoor_minimum_active": minimum_active,
            }

            if state == ROOM_STATE_HEATING:
                self._start_room_heating_cycle(room, target, actual)
            else:
                self._update_room_cycle_peak(room, actual)
                if room.get(CONF_ROOM_HEATING_CYCLE_ACTIVE) and actual is not None:
                    start_ts = room.get(CONF_ROOM_CYCLE_START_TS)
                    cycle_age = (dt_util.now().timestamp() - float(start_ts)) if start_ts is not None else 0.0
                    if actual >= target:
                        # Temperature crossed target: mark peak phase reached.
                        room[CONF_ROOM_CYCLE_PEAKED] = True
                    elif room.get(CONF_ROOM_CYCLE_PEAKED):
                        # Temperature has peaked above target and is now declining
                        # below it → full overshoot captured, finish the cycle.
                        self._finish_room_heating_cycle(room)
                    elif cycle_age > 7200:
                        # Safety: target never reached within 2 h – finish to
                        # avoid stale state.
                        self._finish_room_heating_cycle(room)

        self._check_valves_and_overheat(rooms, room_states)

        # Any thermostat entity that is already managed as a room thermostat
        # handles its own idle setpoint via the room step (_get_idle_target_for_room).
        # If the main thermostat entity is one of these, skip it here to avoid
        # both code paths fighting each other.  This applies to all control
        # profiles (self-regulating and non-self-regulating alike).
        room_managed_thermostats = {
            thermostat
            for room in rooms.values()
            for thermostat in (
                self._room_thermostats(room) + self._room_switch_actuators(room)
            )
        }

        circuits = self.config.get(CONF_CIRCUITS, {})
        if circuits and isinstance(circuits, dict):
            # Multi-circuit mode: each circuit controls its own main thermostat or switch
            for circuit_id, circuit in circuits.items():
                if not isinstance(circuit, dict):
                    continue
                if not circuit.get(CONF_CIRCUIT_ENABLED, True):
                    # Disabled circuit: ensure its output is off
                    circuit_control_type = circuit.get(CONF_CIRCUIT_CONTROL_TYPE, "thermostat")
                    if circuit_control_type == CONTROL_TYPE_SWITCH:
                        ct = self._as_entity_id(circuit.get(CONF_CIRCUIT_MAIN_SWITCH))
                    else:
                        ct = self._as_entity_id(circuit.get(CONF_CIRCUIT_MAIN_THERMOSTAT))
                    if ct:
                        self._desired_targets.pop(ct, None)
                        if circuit_control_type == CONTROL_TYPE_SWITCH:
                            self._turn_switch_if_needed(ct, False)
                        else:
                            self._set_temp_if_needed(ct, self._thermostat_min_temp(ct))
                    continue
                circuit_control_type = circuit.get(CONF_CIRCUIT_CONTROL_TYPE, "thermostat")
                if circuit_control_type == CONTROL_TYPE_SWITCH:
                    ct = self._as_entity_id(circuit.get(CONF_CIRCUIT_MAIN_SWITCH))
                else:
                    ct = self._as_entity_id(circuit.get(CONF_CIRCUIT_MAIN_THERMOSTAT))
                if not ct or ct in room_managed_thermostats:
                    continue
                circuit_room_states = {
                    rid: rs for rid, rs in room_states.items()
                    if rooms[rid].get(CONF_ROOM_CIRCUIT_ID) == circuit_id
                }
                if not circuit_room_states:
                    # Keine Räume in diesem Kreis → Schalten ausschalten / min_temp
                    self._desired_targets.pop(ct, None)
                    if circuit_control_type == CONTROL_TYPE_SWITCH:
                        self._turn_switch_if_needed(ct, False)
                    else:
                        self._set_temp_if_needed(ct, self._thermostat_min_temp(ct))
                    continue
                # RESIDUAL_HOLD zählt ebenfalls als "braucht Wärme":
                # Im Energy-Modus halten Räume den Heizkreis nach Zielerreichung
                # noch kurz aktiv, damit Restwärme verteilt wird.
                any_circuit_needs_heat = any(
                    rs["state"] in (ROOM_STATE_HEATING, ROOM_STATE_RESIDUAL_HOLD)
                    and not rs.get("boiler_block_reason")
                    for rs in circuit_room_states.values()
                ) and not self._is_cooling_active()
                # Übergang heating → idle: _desired_targets löschen damit
                # Befehl garantiert gesendet wird.
                was_heating = self._circuit_heating_active.get(circuit_id, False)
                if was_heating and not any_circuit_needs_heat:
                    _LOGGER.debug(
                        "Heizkreis '%s' schaltet auf IDLE. Raumzustände: %s",
                        circuit.get(CONF_CIRCUIT_LABEL, circuit_id),
                        {rid: rs["state"] for rid, rs in circuit_room_states.items()},
                    )
                    self._desired_targets.pop(ct, None)
                elif not was_heating and any_circuit_needs_heat:
                    _LOGGER.debug(
                        "Heizkreis '%s' schaltet auf HEATING. Raumzustände: %s",
                        circuit.get(CONF_CIRCUIT_LABEL, circuit_id),
                        {rid: rs["state"] for rid, rs in circuit_room_states.items()},
                    )
                self._circuit_heating_active[circuit_id] = any_circuit_needs_heat

                if circuit_control_type == CONTROL_TYPE_SWITCH:
                    self._turn_switch_if_needed(ct, any_circuit_needs_heat)
                else:
                    # Read circuit sensor once – used for both heating and idle target.
                    ct_sensor_id = self._as_entity_id(
                        circuit.get(CONF_CIRCUIT_MAIN_SENSOR)
                    )
                    ct_current = (
                        self._get_state_float(ct_sensor_id) if ct_sensor_id else None
                    )
                    if ct_current is None:
                        ct_state = self.hass.states.get(ct)
                        if ct_state:
                            ct_current = self._safe_float(
                                ct_state.attributes.get("current_temperature")
                            )
                    if any_circuit_needs_heat:
                        # Dynamic boost: setpoint = current sensor + boost_delta so the
                        # heating circuit turns ON reliably regardless of room targets.
                        if ct_current is not None:
                            circuit_target = ct_current + boost_delta
                        else:
                            circuit_target = (
                                max(rs["target"] for rs in circuit_room_states.values())
                                + boost_delta
                            )
                    else:
                        # Idle: set 5°C below current sensor so the circuit shuts off
                        # reliably even if the thermostat has no min_temp attribute.
                        if ct_current is not None:
                            circuit_target = ct_current - 5.0
                        else:
                            circuit_target = self._thermostat_min_temp(ct)
                    self._set_temp_if_needed(ct, circuit_target)
        else:
            # Single-circuit fallback: use global main_thermostat or main_switch
            self.boiler_calling_rooms = [
                rooms[rid].get("label", rid)
                for rid, rs in room_states.items()
                if rs["state"] == ROOM_STATE_HEATING and not rs["boiler_block_reason"]
            ]
            self.boiler_blocked_rooms = {
                rooms[rid].get("label", rid): rs["boiler_block_reason"]
                for rid, rs in room_states.items()
                if rs["state"] == ROOM_STATE_HEATING and rs["boiler_block_reason"]
            }
            any_room_needs_heat = self._decide_boiler(bool(self.boiler_calling_rooms))
            main_control_type = self.config.get(CONF_MAIN_CONTROL_TYPE, "thermostat")
            if main_control_type == CONTROL_TYPE_SWITCH:
                main_entity = self._as_entity_id(self.config.get(CONF_MAIN_SWITCH))
            else:
                main_entity = self._as_entity_id(self.config.get(CONF_MAIN_THERMOSTAT))
            if main_entity and main_entity not in room_managed_thermostats:
                # Übergang heating → idle: _desired_targets löschen damit
                # Befehl garantiert gesendet wird.
                was_heating = self._circuit_heating_active.get(main_entity, False)
                if was_heating and not any_room_needs_heat:
                    self._desired_targets.pop(main_entity, None)
                self._circuit_heating_active[main_entity] = any_room_needs_heat

                if main_control_type == CONTROL_TYPE_SWITCH:
                    self._enforce_main_switch(main_entity, any_room_needs_heat)
                else:
                    # Read main sensor once – used for both heating and idle target.
                    main_sensor_id = self._as_entity_id(
                        self.config.get(CONF_MAIN_SENSOR)
                    )
                    main_current = (
                        self._get_state_float(main_sensor_id)
                        if main_sensor_id
                        else None
                    )
                    if main_current is None:
                        mt_state = self.hass.states.get(main_entity)
                        if mt_state:
                            main_current = self._safe_float(
                                mt_state.attributes.get("current_temperature")
                            )
                    if any_room_needs_heat:
                        # Dynamic boost: setpoint = current sensor + boost_delta so the
                        # heating circuit turns ON reliably regardless of room targets.
                        if main_current is not None:
                            main_target = main_current + boost_delta
                        else:
                            main_target = (
                                max(rs["target"] for rs in room_states.values())
                                + boost_delta
                            )
                    else:
                        # Idle: set 5°C below current sensor so the circuit shuts off
                        # reliably even if the thermostat has no min_temp attribute.
                        if main_current is not None:
                            main_target = main_current - 5.0
                        else:
                            main_target = self._thermostat_min_temp(main_entity)
                    self._set_temp_if_needed(main_entity, main_target)

        for room_id, room in rooms.items():
            thermostats = self._room_thermostats(room)
            climate_entity = self._as_entity_id(room.get(CONF_ROOM_CLIMATE_ENTITY, ""))
            use_climate = bool(room.get(CONF_ROOM_USE_CLIMATE, False))
            cooling_active = self._is_cooling_active()

            # --- Schalter-Aktoren (Relais, z.B. Fußbodenheizung) ---
            # An nur im Zustand HEATING; Restwärme-Halten, Leerlauf, Kühlen
            # und Heizen über Klimaanlage → aus. Fensterpause schaltet sofort.
            switch_actuators = self._room_switch_actuators(room)
            if switch_actuators:
                rstate = room_states.get(room_id, {})
                relay_on = (
                    rstate.get("state") == ROOM_STATE_HEATING
                    and not rstate.get("pause_active")
                    and not cooling_active
                    and not (climate_entity and use_climate)
                )
                for actuator in switch_actuators:
                    self._set_room_switch_if_needed(
                        room,
                        actuator,
                        relay_on,
                        force=bool(rstate.get("pause_active")),
                    )

            # --- Klimaanlage / Kühllogik (#69 + #70) ---
            if climate_entity:
                rstate = room_states.get(room_id, {})
                if cooling_active:
                    # Kühlmodus: Klimaanlage übernimmt
                    hvac_mode = str(room.get(CONF_ROOM_CLIMATE_HVAC_MODE, DEFAULT_ROOM_CLIMATE_HVAC_MODE))
                    fan_mode = str(room.get(CONF_ROOM_CLIMATE_FAN_MODE, DEFAULT_ROOM_CLIMATE_FAN_MODE))
                    preset = str(room.get(CONF_ROOM_CLIMATE_PRESET, DEFAULT_ROOM_CLIMATE_PRESET))
                    cool_target = float(room.get(CONF_ROOM_COOL_TARGET_DAY, DEFAULT_ROOM_COOL_TARGET_DAY))
                    self._set_hvac_mode_if_needed(climate_entity, hvac_mode)
                    if fan_mode:
                        self._set_fan_mode_if_needed(climate_entity, fan_mode)
                    if preset:
                        self._set_preset_mode_if_needed(climate_entity, preset)
                    self._set_temp_if_needed(climate_entity, cool_target)
                    # Heizventile ausschalten
                    for thermostat in thermostats:
                        self._set_temp_if_needed(
                            thermostat, self._thermostat_min_temp(thermostat)
                        )
                    continue
                elif use_climate:
                    # Heizen via Klimaanlage – Fensterpause, Sensorausfall und
                    # Außensperre gelten wie bei den Heizkörperventilen.
                    if (
                        rstate.get("pause_active")
                        or room_id in self._room_sensor_fault
                        or (
                            rstate.get("outdoor_cutoff_active")
                            and outdoor_minimum is None
                        )
                    ):
                        self._set_hvac_mode_if_needed(climate_entity, "off")
                    else:
                        heat_target = float(
                            rstate.get(
                                "control_target",
                                room.get(CONF_ROOM_TARGET_DAY, DEFAULT_TARGET_DAY),
                            )
                        )
                        self._set_hvac_mode_if_needed(climate_entity, "heat")
                        self._set_temp_if_needed(climate_entity, heat_target)
                    # Heizventile ausschalten
                    for thermostat in thermostats:
                        self._set_temp_if_needed(
                            thermostat, self._thermostat_min_temp(thermostat)
                        )
                    continue
                else:
                    # Klimaanlage vorhanden aber nicht verwendet → ausschalten
                    self._set_hvac_mode_if_needed(climate_entity, "off")

            # --- Bestehende Thermostat-Logik (unverändert, je Heizkörperventil) ---
            if not thermostats:
                continue

            room_state = room_states[room_id]
            target = room_state["target"]
            state = room_state["state"]
            min_interval = self._get_min_command_interval_for_room(room)
            thermostat_offset = float(
                room.get(CONF_ROOM_THERMOSTAT_OFFSET, DEFAULT_ROOM_THERMOSTAT_OFFSET)
            )
            effective_state = ROOM_STATE_IDLE
            minimum_closes_valve = (
                room_state["outdoor_minimum_active"]
                and room_state["actual"] is not None
                and state != ROOM_STATE_HEATING
            )

            for thermostat in thermostats:
                if room_state["pause_active"]:
                    room_target = self._thermostat_min_temp(thermostat)
                    effective_state = ROOM_STATE_WINDOW_PAUSE
                elif room_id in self._room_sensor_fault:
                    # Raumsensor ausgefallen → nicht blind weiterheizen
                    room_target = self._thermostat_min_temp(thermostat)
                    effective_state = ROOM_STATE_IDLE
                elif state == ROOM_STATE_HEATING:
                    heating_target = room_state["control_target"]
                    if self._is_self_regulating_room(room):
                        room_target = self._round_to_step(
                            heating_target,
                            self._thermostat_target_step(thermostat),
                        )
                    else:
                        room_target = self._get_heating_target_for_room(
                            thermostat,
                            heating_target,
                            boost_delta,
                        )
                    effective_state = ROOM_STATE_HEATING
                elif state == ROOM_STATE_RESIDUAL_HOLD:
                    room_target = self._get_residual_hold_target_for_room(
                        thermostat,
                        target,
                    )
                    effective_state = ROOM_STATE_RESIDUAL_HOLD
                elif minimum_closes_valve:
                    # Außensperre mit Mindesttemperatur: Ventil zu, bis die
                    # Mindesttemperatur unterschritten wird.
                    room_target = self._thermostat_min_temp(thermostat)
                    effective_state = ROOM_STATE_IDLE
                else:
                    # Ohne Raumsensor regelt das Ventil selbst – bei aktiver
                    # Mindesttemperatur dann auf diese statt auf den Sollwert.
                    room_target = self._get_idle_target_for_room(
                        room_id,
                        room,
                        thermostat,
                        room_state["control_target"],
                    )
                    effective_state = ROOM_STATE_IDLE

                on_off = self._is_on_off_room(room)
                if on_off:
                    # Room sensor decides, valve is a tap: fully open while
                    # the room heats (or dumps residual heat), shut otherwise.
                    # The valve's own thermometer never gets a say.
                    room_target = (
                        min(ON_OFF_OPEN_TEMP, self._thermostat_max_temp(thermostat))
                        if effective_state in (ROOM_STATE_HEATING, ROOM_STATE_RESIDUAL_HOLD)
                        else self._thermostat_min_temp(thermostat)
                    )

                at_min_temp = (
                    room_state["pause_active"]
                    or room_id in self._room_sensor_fault
                    or minimum_closes_valve
                )
                if not on_off and not at_min_temp and thermostat_offset != 0.0:
                    room_target = room_target + thermostat_offset

                desired = self._round_to_step(
                    float(room_target),
                    self._thermostat_target_step(thermostat),
                )

                if self._is_self_regulating_room(room):
                    last_state = self._last_applied_room_state.get(room_id)
                    state_changed = last_state != effective_state
                    force_send = self._should_force_send_for_self_regulating(
                        thermostat,
                        desired,
                    )

                    if state_changed:
                        # Zustandswechsel (z.B. idle→heating) immer sofort senden –
                        # CCU-Verzögerung spielt hier keine Rolle.
                        self._set_temp_if_needed(thermostat, room_target, min_interval=0.0)
                    elif force_send:
                        # Zielwert hat sich geändert, aber kein Zustandswechsel →
                        # Cooldown respektieren, damit CCU-Polling-Verzögerung keine
                        # Befehlsflut auslöst.
                        self._set_temp_if_needed(thermostat, room_target, min_interval=min_interval)
                else:
                    if on_off:
                        self._resync_on_off_valve(thermostat, desired)
                    self._set_temp_if_needed(
                        thermostat,
                        room_target,
                        min_interval=min_interval,
                    )

            # Raumzustand erst nach Verarbeitung ALLER Ventile aktualisieren, damit
            # jedes Ventil den Zustandswechsel (state_changed) korrekt erkennt.
            self._last_applied_room_state[room_id] = effective_state

        self._turn_off_disabled_room_switches()

        self._last_room_states = room_states
        async_dispatcher_send(self.hass, SIGNAL_ROOM_STATE_UPDATED, room_states)

        if self._state_callback is not None:
            self._state_callback(dict(self._room_state))

    @callback
    def _on_state_change(self, event: Event) -> None:
        """Bei Sensor-Änderung sofort neu bewerten."""
        self._evaluate()

    @callback
    def _on_minute_tick(self, now) -> None:
        """Zyklische Auswertung jede Minute."""
        self._evaluate()
