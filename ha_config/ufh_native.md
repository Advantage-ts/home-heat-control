# Underfloor heating in Home Heat Control 1.7.0

UFH sequencing, the leak lockout, offline relay and TRV detection and overheat
protection now live inside the integration. This file covers the safety risks,
the fail-safe automation and the install steps. It replaces the YAML package
in PR #3.

## Safety risks and how each is handled

| # | Risk | Handled in the integration | Independent backstop |
|---|---|---|---|
| 1 | Pump runs against closed actuators (deadhead) | Pump only starts after an actuator has been on 180 s; turned off as soon as no actuator is open; actuators never close while the pump is on unless another zone is open | Live `UFH pump interlock` automation; pump's hardwired high-limit stat protects the floor, not the pump |
| 2 | Leak at the manifold | Wet sensor latches a lockout saved to storage, pump and actuators off, `input_boolean.ufh_leak_lockout` on, critical alert | Live `UFH manifold leak trip` and `UFH leak lockout enforce` automations act on their own |
| 3 | Lockout cleared while still wet | Reset refused unless the sensor reads dry | Live `UFH leak reset` automation has the same check |
| 4 | Leak sensor offline or battery flat | Alert when it goes unavailable | Check the battery entity; Z2M availability (see 10) |
| 5 | Pump relay drops off Zigbee | Alert after 120 s; actuators held open so a pump stuck on can never deadhead | Fail-safe turns everything off if Home Heat itself stops |
| 6 | Actuator relay drops off Zigbee | Alert after 120 s; that actuator does not count as open for the pump interlock | Pump interlock automation also only counts relays that are on |
| 7 | TRV drops off Zigbee or goes silent (Millie, 18 Dec) | Unavailable counts as offline at once. A quiet valve (480 min) is checked by nudging its setpoint one step and waiting 10 min for it to report back; no answer means offline; alert; a room whose valves are all offline cannot call | Overheat protection (8) |
| 8 | Room overheats through a stuck-open valve | Watchdog: a room 3 °C over target and not heating gets its TRVs checked at once (at most hourly). A TRV that does not answer, or still reports heating, holds the boiler off with a critical alert; releases 1 °C lower | Switchable with `switch.home_heat_overheat_protection` |
| 9 | Home Heat crashes, is unloaded or stops evaluating | Heartbeat sensor updated every minute | `home_heat_failsafe` automation turns pump, actuators, boiler, hot water and immersion off after 3 minutes without a heartbeat |
| 10 | Z2M shows stale state for a dead device | HA skips repeated identical MQTT states, so silence alone proves little; the valve check asks the TRV to answer instead | Optional: turn on Z2M availability and `last_seen` for earlier warnings |
| 11 | HA restart mid-sequence | Open timers restart from the relay state; lockout restored from storage; nothing turns on until the next evaluation | Pump interlock and lockout enforce automations run at HA start |
| 12 | Power cut | Relays come back off if the power-on behaviour is *off* | Check `select.ufh_actuator_N_power_on_behavior` and `select.ufh_pump_5_power_on_behavior` read *off* in HA |
| 13 | Boiler fires with no UFH flow | Boiler is driven by room demand like any other room; pump overrun of up to 5 min after the boiler stops | Mixing valve and hardwired high-limit stat on the pump |
| 14 | Floor too hot during commissioning | Mixing valve target tracked by the commissioning helpers (PR #2) | Manual mixing valve setting |
| 15 | Watch-only mode | Commands are recorded, not sent; alerts are still sent | Live automations keep working |
| 16 | Two boiler circuits | Overheat protection covers the single boiler circuit only | Alerts still sent |

## Fail-safe automation

`automations/home_heat_failsafe.yaml`. Install it only after 1.7.0 is running,
otherwise it will find no heartbeat and turn the heating off every 30 seconds.

## Entity ids on this install

The Home Heat device sits in the Boiler cupboard area, so HA gave the new
1.7.0 entities an area prefix: `switch.boiler_cupboard_home_heat_ufh_control`,
`switch.boiler_cupboard_home_heat_overheat_protection`,
`sensor.boiler_cupboard_home_heat_ufh_status`,
`sensor.boiler_cupboard_home_heat_heartbeat`,
`binary_sensor.boiler_cupboard_home_heat_ufh_leak_lockout` and
`button.boiler_cupboard_home_heat_ufh_leak_reset`. The README uses the
unprefixed names.

## Install and test steps

1. Install 1.7.0 and restart HA. It starts with UFH control off.
2. `home_heat_control.update_settings` with `notify_action: notify.mobile_app_iphone_jai`.
3. Add the Dining room (`add_room`, room id `dining`, sensor
   `sensor.dining_room_temp_sensor_temperature`) and remove that sensor from
   the Kitchen room's extra sensors.
4. Delete the temporary `UFH pump start (commissioning test)` automation.
5. Turn on `switch.home_heat_ufh_control`.
6. Install `home_heat_failsafe` and change the live `UFH leak reset`
   automation to also call `home_heat_control.ufh_leak_reset`.
7. Test: Dining call opens A-1/A-2, pump after 3 min; end the call and check
   the boiler, pump, actuator order; damp cloth on the leak sensor; disable the
   integration and check the fail-safe trips within about 3.5 minutes.
8. Keep `UFH pump interlock`, `UFH manifold leak trip` and
   `UFH leak lockout enforce` live as independent backstops.
