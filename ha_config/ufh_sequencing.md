# Underfloor heating zone sequencing

Kitchen and dining underfloor heating (TFHW ThermRite 4 port manifold, mixing
valve pump pack, Grundfos UPM3 Flex AS, no bypass). Home Heat Control decides
when each zone needs heat. `packages/ufh_zone_sequencing.yaml` turns that into a
safe order on the relays.

## What it does

**Start.** A zone calls, so its actuators open. Once a calling zone's relays have
been on for 3 minutes (a TA230 takes about that long to open), the pump starts.
Home Heat fires the boiler through `switch.central_heating_relay_l1` as soon as
either zone calls. That's safe because the mixing valve can't send heat into the
floor until the pump runs.

**Stop.** Home Heat turns the boiler off when no room is calling. The pump stops
once the boiler relay is off, or after 5 minutes if the boiler stays on, for
example because other radiators are calling. Then the actuators close. If one
zone stops while the other is calling and open, the first zone closes straight
away and the pump keeps going through the other zone.

**Never.** The pump never runs while every actuator relay is off:

- It only starts when a calling zone has been open for 3 minutes.
- Actuators only close once the pump is off, or while the other zone is still
  open.
- The **UFH pump interlock** (`automation.ufh_pump_interlock`, live in Home
  Assistant since 2026-12-20, copy in `automations/ufh_pump_interlock.yaml`)
  is the only interlock, because none is fitted physically. Whatever turns the
  pump relay on, it is switched off within a second unless at least one
  actuator relay has been on for 3 minutes, and you get a notification. It
  checks on every change, every 30 seconds and at start-up. It was tested
  with the pump unplugged: switched on by hand with all actuators closed, the
  relay was off again 0.07 s later.
- If the pump relay will not turn off, the actuators stay open and you get a
  notification.

**Restarts.** No state is kept in the automations. They run at start-up and
every minute, and set the relays to what they should be. After a restart the
3 minute open timer starts again, so the pump can only restart late, never
early. Set **Power-on behaviour = off** on every relay in Zigbee2MQTT, so that
after a power cut nothing runs until Home Assistant says so. The hardwired high
limit stat on the mixed flow stays in series with the pump whatever Home
Assistant does.

**Leak.** All of this is live in Home Assistant since 2026-12-20, and copies are
in `automations/`. If the leak sensor under the manifold sees water, the **UFH
manifold leak trip** latches `input_boolean.ufh_leak_lockout`, stops the pump,
closes all four actuators, turns off `input_boolean.ufh_enabled` and sends a
critical notification. **UFH leak lockout enforce** then holds the pump and all
four actuators off while the lockout is on. It catches every attempt, by hand,
by an automation or by Home Heat, plus every 30 seconds and at start-up. A dry
sensor doesn't clear the lockout. After the repair, press
`input_button.ufh_leak_reset` (**UFH leak reset**). It only clears the lockout
if the sensor reads dry, and it tells you either way. The boiler is left to Home
Heat.

The sensor is the Sonoff Zigbee water leak sensor. Water bridging its two metal
contacts, or the WLDC200 cable plugged into it, sets it off. Lay the cable along
the cupboard floor under the manifold and pump pack.

## Entity mapping

Relays are Sonoff ZBMINIR2, one per actuator plus the pump, paired in
Zigbee2MQTT. The real relays are only named in the three switch groups at the
top of the package. If your names differ, change them there.

| Zone | Loop | Length | Relay (Z2M friendly name → entity) | Group |
| --- | --- | --- | --- | --- |
| 2 Dining | A-1 | 49 m | `ufh_a1_actuator` → `switch.ufh_a1_actuator` | `switch.ufh_dining_actuators` |
| 2 Dining | A-2 | 45 m | `ufh_a2_actuator` → `switch.ufh_a2_actuator` | `switch.ufh_dining_actuators` |
| 1 Kitchen | A-3 | 20 m | `ufh_a3_actuator` → `switch.ufh_a3_actuator` | `switch.ufh_kitchen_actuators` |
| 1 Kitchen | A-4 | 50 m | `ufh_a4_actuator` → `switch.ufh_a4_actuator` | `switch.ufh_kitchen_actuators` |
| Pump | UPM3 | | `ufh_pump_relay` → `switch.ufh_pump_relay` | `switch.ufh_pump` |
| Leak | Under manifold | | `ufh_manifold_leak` → `binary_sensor.ufh_manifold_leak_water_leak` | |
| Boiler | Existing | | `switch.central_heating_relay_l1` (owned by Home Heat) | |

A zone group is on when any of its relays is on, and turning it on or off
switches both of them. Until a zone's relays are paired its group shows as
unavailable, which the package treats as closed. So you can install it with
only Dining paired.

## Entities the package adds

| Entity | What it is |
| --- | --- |
| `input_boolean.ufh_leak_lockout` / `input_button.ufh_leak_reset` | Leak latch and its reset button (UI helpers, live) |
| `input_boolean.ufh_enabled` | Master switch. Starts **off** the first time and is restored after a restart. The leak trip turns it off |
| `input_boolean.ufh_kitchen_call` / `ufh_dining_call` | Zone calls, switched by Home Heat (the rooms' `switch_actuators`) |
| `switch.ufh_kitchen_actuators` / `ufh_dining_actuators` / `ufh_pump` | Groups over the real relays |
| `binary_sensor.ufh_kitchen_loops_open` / `ufh_dining_loops_open` | On once the zone's relays have been on for 3 minutes |
| `binary_sensor.ufh_pump_permitted` | UFH enabled and a calling zone is open |
| `automation.ufh_sequencer` | Opens, pumps and shuts down in order |

The pump interlock and the leak trip aren't part of the package. They're UI
automations that are already live (see above). Before installing the package,
delete the temporary `automation.ufh_pump_start_commissioning_test`, which
starts the pump 3 minutes after any actuator relay comes on.

Notifications go to `notify.mobile_app_iphone_jai`.

## Install

1. Pair the relays and the leak sensor in Zigbee2MQTT using the names above.
   On each relay set **Power-on behaviour** to **off** and leave **Detach relay
   mode** off.
2. If `configuration.yaml` doesn't load packages yet, add this once:
   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```
3. Copy `packages/ufh_zone_sequencing.yaml` to `/config/packages/`.
4. In **Tools**, **YAML** tab, run **Check configuration**, then restart.
5. Hook the zones into Home Heat (Tools, Actions). Dining has no Home Heat room
   yet:
   ```yaml
   action: home_heat_control.add_room
   data:
     room_id: dining
     label: Dining
     sensor: sensor.dining_room_temp_sensor_temperature
     target_day: 20
     target_night: 17
   ```
   ```yaml
   action: home_heat_control.update_room
   data:
     room_id: dining
     settings:
       switch_actuators: [input_boolean.ufh_dining_call]
       switch_min_on: 15
       switch_min_off: 15
   ```
   Once the kitchen loops are connected:
   ```yaml
   action: home_heat_control.update_room
   data:
     room_id: kitchen
     settings:
       switch_actuators: [input_boolean.ufh_kitchen_call]
       switch_min_on: 15
       switch_min_off: 15
   ```
   `switch_min_on` / `switch_min_off` (minutes) stop the floor cycling faster
   than the actuators and pump delay can follow.
   The Kitchen room currently averages in the dining room thermometer
   (`sensor.dining_room_temp_sensor_temperature` shows in its
   `sensor_readings`). Take it out of Kitchen's `extra_sensors` once Dining is
   its own room.
6. Check the decisions while still safe: with `input_boolean.ufh_enabled` off,
   Home Heat still switches the call booleans but no relay moves.
7. Turn on **UFH enabled**.

## Testing it by hand

With UFH enabled and Home Heat idle, turn on `input_boolean.ufh_dining_call`.
`switch.ufh_a1_actuator` and `_a2_` come on at once, and `switch.ufh_pump_relay`
follows about 3 minutes later. Turn the call off. With the boiler off, the pump
stops within a minute and the actuators follow. Turn the pump relay on by hand
with the actuators closed, and the interlock switches it off again.
Home Heat may switch the call back while you test. Switch on
`switch.home_heat_watch_only` for the test, or test while the rooms are
satisfied.
