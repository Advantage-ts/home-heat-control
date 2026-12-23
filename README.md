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
| `window1_start` / `_end`, `window2_start` / `_end` | 00:00 | Built-in heating windows. Same start and end means off |
| `schedule` | `schedule.hot_water_schedule` | Optional schedule helper, used as well as the built-in windows |
| `boost_button` | `input_button.hot_water_boost` | Pressing it starts a boost |
| `target` / `restart_below` | 58 / 57 | Inside a schedule window |
| `topup_below` / `topup_until` | 49 / 55 | Outside a schedule window |
| `boost_target` / `boost_minutes` | 60 / 60 | Boost |
| `hygiene_enabled` | true | Daily legionella control cycle |
| `hygiene_time` | 04:30 | When it starts |
| `hygiene_target` / `hygiene_hold_minutes` | 60 / 60 | Temperature, and how long to hold it without a break |
| `hygiene_timeout_minutes` | 240 | Alert if it is not done by then |
| `max_temp` | 62 | Never heats at or above this |
| `max_run_minutes` / `rest_minutes` | 120 / 20 | Run limit |

Most of these can also be changed from boxes: `number.home_heat_hot_water_target`,
`_restart_below`, `_top_up_below`, `_top_up_until`, `_boost_target`, `_boost_time`
and `_maximum`. A box refuses a value that would put the settings out of order,
for example a target at or above the maximum.

Services: `home_heat_control.hot_water_boost` (optional `minutes`) and
`home_heat_control.hot_water_cancel_boost`.

The relay is switched off if the tank thermometer stops reporting.

### Daily hygiene cycle

Once a day the tank is heated to 60 °C and held there for an hour, whatever the
schedule or top-up settings say. If it drops below 60 °C the hour starts again.
If the hold is not finished in 4 hours, or no cycle has finished for 36 hours,
an alert goes to `notify_action`. It also runs in away and vacation mode, and
does not run in watch-only mode. Progress and the last completed cycle are
attributes of `binary_sensor.home_heat_hot_water_demand`.

The cycle is only as good as the sensor: a sensor near the top of the cylinder
reads hotter than the bottom. Water at 60 °C scalds, so fit mixing valves.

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
- Fault alert: if the relay is on for `fault_minutes` (10) and the element has
  drawn less than `fault_min_w` (50 W) all that time. Set `fault_minutes` to 0
  to turn it off.
- `binary_sensor.home_heat_immersion_demand` shows the decision, reason, power
  draw and tank temperature.

## Underfloor heating zones

Off by default. Switch on `switch.home_heat_ufh_control` to let Home Heat
Control own the UFH relays. Defaults (change with `update_settings`, key `ufh`):

| Zone | Room | Actuator relays |
|---|---|---|
| dining | `dining` | `switch.ufh_a1_actuator`, `switch.ufh_a2_actuator` |
| kitchen | `kitchen` | `switch.ufh_a3_actuator`, `switch.ufh_a4_actuator` |

Pump `switch.ufh_pump_relay`, leak sensor `binary_sensor.ufh_manifold_leak_water_leak`.

- A zone calls when its room is heating (not paused, not blocked). Its
  actuators open first; the pump starts only once an actuator has been on for
  `open_seconds` (180). The boiler is called through the normal room logic.
- Shutdown runs boiler off, then pump overrun (up to `pump_overrun_seconds`,
  300, and only while the boiler may still be hot), then pump off, then the
  actuators close. Actuators are never closed while the pump is on unless
  another zone is open.
- Interlock: the pump is turned off whenever no actuator has been open for 180 s.
- Leak: a wet sensor latches a lockout (saved across restarts), turns the pump
  and actuators off, turns on `input_boolean.ufh_leak_lockout` and sends a
  critical alert. Only `button.home_heat_ufh_leak_reset` or the service
  `home_heat_control.ufh_leak_reset` clears it, and only when the sensor is dry.
- A relay that does not answer for `relay_offline_seconds` (120) raises an
  alert. If the pump relay is unreachable the actuators stay open so the pump
  can never deadhead.
- Entities: `sensor.home_heat_ufh_status`, `binary_sensor.home_heat_ufh_leak_lockout`,
  `button.home_heat_ufh_leak_reset`, `sensor.home_heat_heartbeat`.

## Offline radiator valves and overheat protection

- A TRV counts as offline when it has been missing, `unavailable` or
  `unknown` for 10 minutes, or fails a check. The 10 minutes covers the
  minute or so every Zigbee valve spends unavailable after an HA restart; no
  valve is checked in the first 10 minutes after a start either. Zigbee2MQTT can leave a dead TRV showing its last state for
  hours, which is what happened to Millie's room on 18 December 2026.
- **Valve check (overheat watchdog):** when a room is `overheat_margin` above
  target and not heating, or a valve has been quiet for `valve_offline_minutes`
  (480), Home Heat nudges that valve's setpoint up one step (it stays shut) and
  waits up to 10 minutes for the valve to report it back, then puts the
  setpoint back. No answer means offline until the valve reports again. Each
  valve is checked at most once an hour. In watch-only mode nothing is sent,
  so a valve quiet for `valve_offline_minutes` counts as offline instead.
- An offline valve raises an alert. A room whose only valves are offline
  cannot call for heat.
- Overheat: a room at or above target + `overheat_margin` (3 °C) with an
  offline valve, or a valve still reporting *heating* 15 minutes after the
  room stopped wanting heat (so a night setback is not a fault), raises a critical alert and (with `switch.home_heat_overheat_protection`
  on, the default) holds the boiler off until it is 1 °C below that line.
  This applies to the single boiler circuit only.
- Alerts are persistent notifications and, if `notify_action` is set, a
  critical push. They are sent even in watch-only mode.

`home_heat_control.update_settings` sets `notify_action`, `valve_offline_minutes`,
`overheat_margin`, `overheat_blocks_boiler` and `ufh` (merged key by key).

## Fail-safe automation

`ha_config/automations/home_heat_failsafe.yaml` runs outside the integration.
If `sensor.home_heat_heartbeat` is older than 3 minutes or unavailable, it
turns the UFH pump off, then the actuators, boiler, hot water and immersion,
and sends a critical push. See `ha_config/ufh_native.md`.

## Install

HACS, Custom repositories, add this repository as an Integration, install, restart
Home Assistant, then Settings, Devices and services, Add integration, Home Heat Control.
It starts with no rooms and in watch-only mode.

## Tests

```
pip install pytest-homeassistant-custom-component
pytest
```
