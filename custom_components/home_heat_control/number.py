"""Number-Entities für Home Heat Control."""
from __future__ import annotations

import logging

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CONF_ROOM_BOOST_AMOUNT,
    CONF_ROOM_BOOST_MINUTES,
    DEFAULT_ROOM_BOOST_AMOUNT,
    DEFAULT_ROOM_BOOST_MINUTES,
    CONF_VACATION_TEMPERATURE,
    DATA_CONTROLLER,
    DATA_ENABLED,
    DEFAULT_ENABLED,
    DEFAULT_VACATION_TEMPERATURE,
    DOMAIN,
)

from .helpers import hhc_device_info

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Number-Entities für einen Config Entry anlegen."""
    async_add_entities(
        [
            SmartHeatingVacationTemperatureNumber(hass, entry),
            ConfigNumber(
                hass, entry, CONF_ROOM_BOOST_AMOUNT, DEFAULT_ROOM_BOOST_AMOUNT,
                name="Boost amount", icon="mdi:thermometer-plus",
                minimum=0.5, maximum=5.0, step=0.5, unit=UnitOfTemperature.CELSIUS,
            ),
            ConfigNumber(
                hass, entry, CONF_ROOM_BOOST_MINUTES, DEFAULT_ROOM_BOOST_MINUTES,
                name="Boost time", icon="mdi:timer-outline",
                minimum=15, maximum=240, step=15, unit="min",
            ),
            *hot_water_numbers(hass, entry),
            *immersion_numbers(hass, entry),
        ],
        True,
    )


class SmartHeatingVacationTemperatureNumber(NumberEntity):
    """Globale Urlaubstemperatur als Home-Assistant-Number-Entity."""

    _attr_has_entity_name = True
    _attr_name = "Vacation Temperature"
    _attr_icon = "mdi:thermometer"
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.CONFIG

    _attr_native_min_value = 5.0
    _attr_native_max_value = 20.0
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_vacation_temperature"
        self._attr_device_info = hhc_device_info(entry)

    @property
    def available(self) -> bool:
        """Entity ist verfügbar, solange der Config Entry geladen ist."""
        return self._entry.entry_id in self.hass.data.get(DOMAIN, {})

    def _get_entry_data(self) -> dict | None:
        """Entry-Daten aus hass.data holen."""
        return self.hass.data.get(DOMAIN, {}).get(self._entry.entry_id)

    def _get_config(self) -> dict:
        """Aktuelle Config des Entries holen."""
        entry_data = self._get_entry_data()
        if entry_data is None:
            return {}
        return dict(entry_data.get("config", {}))

    def _push_state(self, cfg: dict) -> None:
        """Globalen UI-State aktualisieren."""
        state_cfg = dict(cfg)
        state_cfg.setdefault(DATA_ENABLED, DEFAULT_ENABLED)

        self.hass.states.async_set(
            f"{DOMAIN}.config",
            "active" if state_cfg.get(DATA_ENABLED, DEFAULT_ENABLED) else "disabled",
            attributes=state_cfg,
        )

    @property
    def native_value(self) -> float:
        """Aktuellen Wert der Urlaubstemperatur zurückgeben."""
        config = self._get_config()
        return float(
            config.get(
                CONF_VACATION_TEMPERATURE,
                DEFAULT_VACATION_TEMPERATURE,
            )
        )

    async def async_set_native_value(self, value: float) -> None:
        """Urlaubstemperatur setzen, speichern und Controller informieren."""
        entry_data = self._get_entry_data()
        if entry_data is None:
            _LOGGER.warning(
                "No entry data for %s, value not saved",
                self._entry.entry_id,
            )
            return

        config = self._get_config()
        config[CONF_VACATION_TEMPERATURE] = float(value)

        entry_data["config"] = config
        self.hass.config_entries.async_update_entry(self._entry, data=config)

        controller = entry_data.get(DATA_CONTROLLER)
        if controller is not None:
            controller.update_config(config)
            controller.set_enabled(bool(config.get(DATA_ENABLED, DEFAULT_ENABLED)))

        self._push_state(config)

        _LOGGER.info(
            "Vacation temperature set to %.1f °C",
            float(value),
        )

        self.async_write_ha_state()


class ConfigNumber(SmartHeatingVacationTemperatureNumber):
    """A box for one numeric setting, saved straight into the config."""

    _attr_mode = NumberMode.BOX
    _attr_entity_category = None

    def __init__(
        self, hass, entry, key, default, *, name, icon, minimum, maximum, step, unit
    ) -> None:
        super().__init__(hass, entry)
        self._key = key
        self._default = default
        self._attr_name = name
        self._attr_icon = icon
        self._attr_native_min_value = minimum
        self._attr_native_max_value = maximum
        self._attr_native_step = step
        self._attr_native_unit_of_measurement = unit
        self._attr_unique_id = f"{entry.entry_id}_{key}"

    @property
    def native_value(self) -> float:
        return float(self._get_config().get(self._key, self._default))

    async def async_set_native_value(self, value: float) -> None:
        entry_data = self._get_entry_data()
        if entry_data is None:
            return
        config = self._get_config()
        config[self._key] = float(value)
        entry_data["config"] = config
        self.hass.config_entries.async_update_entry(self._entry, data=config)
        controller = entry_data.get(DATA_CONTROLLER)
        if controller is not None:
            # Only the setting changes, so skip the full controller reset.
            controller.config[self._key] = float(value)
        self._push_state(config)
        self.async_write_ha_state()


# ---------------------------------------------------------------------------
# Hot water boxes
# ---------------------------------------------------------------------------

from homeassistant.exceptions import ServiceValidationError  # noqa: E402

from .hot_water import CONF_HOT_WATER, HOT_WATER_DEFAULTS  # noqa: E402

# key, name, icon, min, max, step, unit
HOT_WATER_BOXES = [
    ("target", "Hot water target", "mdi:water-thermometer", 40, 65, 0.5, UnitOfTemperature.CELSIUS),
    ("restart_below", "Hot water restart below", "mdi:water-thermometer-outline", 35, 64, 0.5, UnitOfTemperature.CELSIUS),
    ("topup_below", "Hot water top-up below", "mdi:water-alert", 30, 60, 0.5, UnitOfTemperature.CELSIUS),
    ("topup_until", "Hot water top-up until", "mdi:water-check", 35, 65, 0.5, UnitOfTemperature.CELSIUS),
    ("boost_target", "Hot water boost target", "mdi:water-boiler-alert", 40, 65, 0.5, UnitOfTemperature.CELSIUS),
    ("boost_minutes", "Hot water boost time", "mdi:timer-outline", 15, 180, 15, "min"),
    ("hygiene_target", "Hot water hygiene target", "mdi:bacteria-outline", 60, 65, 0.5, UnitOfTemperature.CELSIUS),
    ("hygiene_hold_minutes", "Hot water hygiene hold time", "mdi:timer-sand", 10, 120, 5, "min"),
    ("max_temp", "Hot water maximum", "mdi:thermometer-alert", 45, 70, 0.5, UnitOfTemperature.CELSIUS),
]

# Pairs that must stay in order: (lower key, higher key)
HOT_WATER_ORDER = [
    ("restart_below", "target"),
    ("topup_below", "topup_until"),
    ("target", "max_temp"),
    ("topup_until", "max_temp"),
    ("boost_target", "max_temp"),
    ("hygiene_target", "max_temp"),
]

HOT_WATER_LABELS = {key: name for key, name, *_ in HOT_WATER_BOXES}


def hot_water_numbers(hass, entry):
    return [HotWaterNumber(hass, entry, *box) for box in HOT_WATER_BOXES]


class HotWaterNumber(SmartHeatingVacationTemperatureNumber):
    """One setting kept in a section of the config (hot water by default)."""

    _attr_mode = NumberMode.BOX
    _attr_entity_category = None
    SECTION = CONF_HOT_WATER
    DEFAULTS = HOT_WATER_DEFAULTS
    ORDER = HOT_WATER_ORDER
    LABELS = HOT_WATER_LABELS
    UID_PREFIX = "hot_water"
    CONTROLLER_ATTR = "hot_water"

    def __init__(self, hass, entry, key, name, icon, minimum, maximum, step, unit) -> None:
        super().__init__(hass, entry)
        self._key = key
        self._attr_name = name
        self._attr_icon = icon
        self._attr_native_min_value = minimum
        self._attr_native_max_value = maximum
        self._attr_native_step = step
        self._attr_native_unit_of_measurement = unit
        self._attr_unique_id = f"{entry.entry_id}_{self.UID_PREFIX}_{key}"

    def _hot_water(self) -> dict:
        merged = dict(self.DEFAULTS)
        merged.update(self._get_config().get(self.SECTION) or {})
        return merged

    @property
    def native_value(self) -> float:
        return float(self._hot_water()[self._key])

    async def async_set_native_value(self, value: float) -> None:
        entry_data = self._get_entry_data()
        if entry_data is None:
            return
        proposed = self._hot_water()
        proposed[self._key] = float(value)
        for low, high in self.ORDER:
            if self._key not in (low, high):
                continue
            if float(proposed[low]) >= float(proposed[high]):
                raise ServiceValidationError(
                    f"{self.LABELS[low]} ({float(proposed[low]):g}) must be lower than "
                    f"{self.LABELS[high]} ({float(proposed[high]):g})."
                )
        config = self._get_config()
        section = dict(config.get(self.SECTION) or {})
        section[self._key] = float(value)
        config[self.SECTION] = section
        entry_data["config"] = config
        self.hass.config_entries.async_update_entry(self._entry, data=config)
        controller = entry_data.get(DATA_CONTROLLER)
        if controller is not None:
            controller.config[self.SECTION] = section
            getattr(controller, self.CONTROLLER_ATTR).evaluate()
        self._push_state(config)
        self.async_write_ha_state()


# ---------------------------------------------------------------------------
# Immersion boxes
# ---------------------------------------------------------------------------

from .immersion import CONF_IMMERSION, IMMERSION_DEFAULTS  # noqa: E402

IMMERSION_BOXES = [
    ("start_below", "Immersion start below", "mdi:water-thermometer-outline", 30, 65, 0.5, UnitOfTemperature.CELSIUS),
    ("stop_at", "Immersion stop at", "mdi:water-thermometer", 40, 70, 0.5, UnitOfTemperature.CELSIUS),
    ("boost_minutes", "Immersion boost time", "mdi:timer-outline", 15, 240, 15, "min"),
    ("solar_start_below", "Immersion solar start below", "mdi:solar-power", 30, 65, 0.5, UnitOfTemperature.CELSIUS),
    ("solar_min_export_w", "Immersion solar minimum export", "mdi:transmission-tower-export", 500, 6000, 100, "W"),
    ("solar_battery_min", "Immersion solar battery minimum", "mdi:battery-high", 0, 100, 5, "%"),
]
IMMERSION_ORDER = [("start_below", "stop_at"), ("solar_start_below", "stop_at")]
IMMERSION_LABELS = {key: name for key, name, *_ in IMMERSION_BOXES}


class ImmersionNumber(HotWaterNumber):
    SECTION = CONF_IMMERSION
    DEFAULTS = IMMERSION_DEFAULTS
    ORDER = IMMERSION_ORDER
    LABELS = IMMERSION_LABELS
    UID_PREFIX = "immersion"
    CONTROLLER_ATTR = "immersion"


def immersion_numbers(hass, entry):
    return [ImmersionNumber(hass, entry, *box) for box in IMMERSION_BOXES]
