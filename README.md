# Home Heat Control

Room heating, boiler and hot water control for one house, built from
[Smartdome Heat Control](https://github.com/19DMO89/smartdome_heat_control) v3.9.0
(MIT licence, see `LICENSE.smartdome`).

It only changes when this repository changes. Smartdome updates never reach it.

## What is different from Smartdome

- **No room discovery.** Rooms are only ever added on purpose. The Reload rooms
  button and the discovery steps are gone, and the reload service just
  re-applies the saved settings.
- **Watch only mode.** `switch.home_heat_watch_only` (on by default). It works out
  every decision but sends nothing. Each command it would have sent is listed on
  `sensor.home_heat_decisions`.
- **Boiler safety rules.**
  - A room can only call the boiler if it has a radiator valve and its
    thermometer reads between 5 and 35 °C with no fault.
  - Room targets are capped at `max_room_target` (default 24 °C).
  - After `boiler_max_run_minutes` of non-stop demand (default 240), the boiler
    rests for `boiler_rest_minutes` (default 20) and an alert is raised.
  - Minimum boiler on and off times (default 3 minutes each).
  - No boiler demand while cooling is on.
  - The relay is checked against the decision every minute, so a restart or a
    manual change cannot leave it on.
- **Hot water control.** One controller owns the hot water relay: schedule, boost,
  top-up and a hard maximum (see below).
- **English only**, and entities all start with `home_heat_`.
- Cooling and air conditioning support is kept for when the units are fitted.

## Entities

| Entity | What it shows |
| --- | --- |
| `binary_sensor.home_heat_boiler_demand` | Whether the boiler should be on, with the rooms calling and any rooms blocked |
| `binary_sensor.home_heat_hot_water_demand` | Whether the hot water should be on, why, tank temperature, boost time left |
| `sensor.home_heat_decisions` | Latest decision, with the last 40 as an attribute |
| `switch.home_heat_watch_only` | On: decide but do not act |
| `climate.home_heat_<room>_heating` | One heating card per room |
| `button.home_heat_<room>_boost` | Boost that room. Press again to cancel |
| `number.home_heat_boost_amount` | How much a boost adds (0.5 to 5 °C, default 2) |
| `number.home_heat_boost_time` | How long a boost lasts (15 to 240 min, default 60) |

A boost adds the Boost amount to the room's current target for the Boost time,
then ends by itself. It never goes above `max_room_target`, still pauses for open
windows, and shows as `boost_minutes_left` on the room status sensor. Services:
`home_heat_control.boost_room` (`room_id`, optional `amount` and `minutes`) and
`home_heat_control.cancel_room_boost`. Boosts end if Home Assistant restarts.

A room can have extra thermometers in `extra_sensors` (a list), combined with
its main `sensor`. `sensor_mode` is `average` (default) or `coldest`. A missing
or implausible reading is left out, so one failed sensor does not stop the room.
Each room status sensor lists every reading under `sensor_readings`.

For a change to one room use `home_heat_control.update_room`. `update_config`
replaces the whole room list.

## Valve control profiles

Each room's `control_profile` sets how its radiator valves are driven.

| Profile | What the valve gets |
| --- | --- |
| `standard` | The room target plus `thermostat_offset`. The valve then regulates on its own thermometer. |
| `self_regulating` | The room target, sent less often, for valves behind a slow hub. |
| `on_off` | 30 °C (or the valve's maximum if lower) while the room heats or holds residual heat, its minimum (normally 5 °C) the rest of the time. |

Use `on_off` when the room has its own thermometer. A valve thermometer sits
next to a hot radiator and reads several degrees above the room, so with
`standard` the valve shuts while the room is still cold and keeps the boiler
calling. With `on_off` only the room sensor decides and the valve is a tap.
`thermostat_offset` is ignored. A room with no sensor keeps the standard
behaviour. If a valve shows the wrong setpoint for 5 minutes (a lost command or
a Zigbee rejoin) the setpoint is sent again. A valve that clamps its minimum
(antifrost often holds 8 °C) still counts as closed and is left alone. A valve that comes back on its own
setpoint after a battery change is put back.

```
home_heat_control.update_room
  room_id: office
  settings: {"control_profile": "on_off"}
```

## Hot water

Set under `hot_water` in the configuration (`update_config` service). Defaults
match the automations it replaces:

| Key | Default | Meaning |
| --- | --- | --- |
| `enabled` | false | Hot water is left alone until this is true |
| `relay` | `switch.central_heating_relay_l2` | Hot water relay |
| `sensor` | `sensor.hot_water_tank_temperature` | Tank thermometer |
| `schedule` | `schedule.hot_water_schedule` | Heating windows |
| `boost_button` | `input_button.hot_water_boost` | Pressing it starts a boost |
| `target` / `restart_below` | 58 / 57 | Inside a schedule window |
| `topup_below` / `topup_until` | 49 / 55 | Outside a schedule window |
| `boost_target` / `boost_minutes` | 60 / 60 | Boost |
| `max_temp` | 62 | Never heats at or above this |
| `max_run_minutes` / `rest_minutes` | 120 / 20 | Run limit |

Most of these can also be changed from boxes: `number.home_heat_hot_water_target`,
`_restart_below`, `_top_up_below`, `_top_up_until`, `_boost_target`, `_boost_time`
and `_maximum`. A box refuses a value that would put the settings out of order,
for example a target at or above the maximum.

Services: `home_heat_control.hot_water_boost` (optional `minutes`) and
`home_heat_control.hot_water_cancel_boost`.

The relay is switched off if the tank thermometer stops reporting.

## Immersion heater

Off by default. Switch on `switch.home_heat_immersion_control` to let Home Heat
Control own `switch.immersion_heater` (turn off any automations that switch it).

- **Daily window** (`time.home_heat_immersion_window_start` / `_end`, default
  11:59 to 13:00): heats if the tank is below *start below* (55 °C) and keeps
  going until *stop at* (59 °C) or the window ends.
- **Boost**: `home_heat_control.immersion_boost` (optional `minutes`), or the
  button in the panel. Stops at *stop at* or when the time runs out.
- **Solar surplus** (`switch.home_heat_immersion_solar_surplus`, off): needs
  `solar_export_sensor` (and ideally `solar_import_sensor`,
  `solar_battery_sensor`) set in the `immersion` config. Starts after export
  has been above the minimum for 5 minutes, the battery is full enough and the
  tank is below *solar start below*; stops after 2 minutes of grid import above
  200 W.
- Safety: off with no tank reading, off at *stop at*, 120 minute run limit
  with a 30 minute rest and an alert, and at least 2 minutes between switches.
- `binary_sensor.home_heat_immersion_demand` shows the decision, reason, power
  draw and tank temperature.

## Extra Home Assistant config

`ha_config/` holds YAML that is installed by hand, not by HACS. At the moment
that is the underfloor heating mixing valve commissioning tracker. See
[`ha_config/README.md`](ha_config/README.md).

## Install

HACS, Custom repositories, add this repository as an Integration, install, restart
Home Assistant, then Settings, Devices and services, Add integration, Home Heat Control.
It starts with no rooms and in watch-only mode.

## Tests

```
pip install pytest-homeassistant-custom-component
pytest
```
