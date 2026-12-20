# Home Assistant config

YAML that sits alongside the Home Heat Control integration. Nothing here is
installed by HACS: copy it into Home Assistant by hand.

## Mixing valve commissioning

The kitchen and dining underfloor heating has a thermostatic mixing valve that
is set by hand. While the screed and pipes are brought up to temperature, the
valve starts at **35 °C on day 1 and goes up 2 °C a day**. Home Assistant does
not touch the valve. It works out today's setting, shows it on a card, and sends
a reminder to Jason's iPhone each morning.

### Files

| File | What it is |
| --- | --- |
| `packages/ufh_mixing_valve_commissioning.yaml` | Helpers, the target sensor and the morning reminder |
| `dashboard/ufh_commissioning_card.yaml` | The dashboard card |

### Install

1. If `configuration.yaml` does not load packages yet, add this (once):
   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```
2. Copy `packages/ufh_mixing_valve_commissioning.yaml` to `/config/packages/`
   (File editor app or Samba share).
3. In **Tools**, **YAML** tab, run **Check configuration**, then restart Home
   Assistant (helpers from a new package need a restart the first time).
4. Add the card: edit a dashboard, **Add card**, **Manual**, and paste in
   `dashboard/ufh_commissioning_card.yaml`.

### Start commissioning

1. Set **UFH commissioning start date** to the day the valve goes to 35 °C.
2. Set **UFH commissioning reminder time** (for example 07:30).
3. Optional: set **UFH commissioning final target**. Leave it at 0 to keep
   rising 2 °C a day until you mark it complete.
4. Turn on **UFH commissioning in progress**.

### What you get

| Entity | What it does |
| --- | --- |
| `sensor.ufh_mixing_valve_target_today` | Today's valve setting in °C. Attributes: `day`, `yesterday`, `tomorrow`, `status`, `start_date`, `final_target`, `ceiling` |
| `input_boolean.ufh_commissioning_active` | On while commissioning. Turn off to mark it complete |
| `input_datetime.ufh_commissioning_start` | Day 1 |
| `input_datetime.ufh_commissioning_reminder_time` | When the morning reminder is sent |
| `input_number.ufh_commissioning_final_target` | Where to stop rising (0 = no final target) |
| `automation.ufh_commissioning_morning_reminder` | The daily notification |

`status` is one of `not_started` (start date is in the future), `rising`,
`final_target_reached`, `ceiling_reached` or `complete`.

- The sensor updates just after midnight, so the card always shows today's
  setting.
- The reminder says what to change the valve from and to, and tomorrow's value.
  It is sent to `notify.mobile_app_iphone_jai` (Jason's iPhone). To send it
  somewhere else, change `notify_action` at the top of the automation.
- On the first day the final target is reached, the reminder says it is the
  final setting. After that it stays quiet until you mark it complete.
- Every reminder has a **Mark complete** button. Tapping it turns off
  `input_boolean.ufh_commissioning_active` and the reminders stop.
- Whatever the final target says, the suggested setting never goes above
  55 °C (`ceiling` in the template). Keep it below the hardwired high limit
  pipe stat on the mixed flow, or the stat will stop the pump.
