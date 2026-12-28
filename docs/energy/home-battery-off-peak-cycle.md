# Home battery off-peak charge and export cycle

[![Import](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FAnalyticsEarth%2Fha-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fenergy%2Fhome-battery-off-peak-cycle.yaml)

Blueprint: [`blueprints/automation/energy/home-battery-off-peak-cycle.yaml`](../../blueprints/automation/energy/home-battery-off-peak-cycle.yaml)

Uses a home battery for export arbitrage overnight on a tariff with a cheap
off-peak window, and still has it full when the window ends. It was built for
a Tesla Powerwall (Tesla Fleet integration), Intelligent Octopus Go (Octopus
Energy integration) and a Hypervolt charger. It works with any battery that
exposes a backup-reserve number, and any charger with an on/off switch.

The battery is controlled only through its backup reserve:

- A reserve above the current charge makes it charge from the grid (grid
  charging must be allowed).
- A low reserve lets it discharge and export down to that level.

## What it does

| Phase | When | Reserve | Charger |
| --- | --- | --- | --- |
| `idle` | Outside the window, no slot or free session | Idle reserve (default 0) | Turned off once, when a slot or the window ends |
| `slot_charge` | Outside the window, smart-charging slot or free-electricity session active | 100 | On |
| `evening_export` | Optional: from the evening time, if above the threshold | Idle reserve | **Off** (kept off, even in a slot) |
| `free_export` | Optional: just before a free-electricity session | *Keep before a free session* (default 5) | **Off** (kept off, even in a slot) |
| `saving_export` | Optional: during a saving session | Idle reserve | **Off** (kept off, even in a slot) |
| `charge` | Window start, until the battery is full | 100 | On |
| `export` | Battery full, export worth doing | The rising floor | **Off** (kept off, even in a slot) |
| `final_charge` | The floor has caught up with the battery | 100 | On |

Inside the window, smart-charging slots are ignored. A slot that ends at
01:30 no longer drops the reserve in the middle of the night.

### The rising floor

At any moment the floor is the lowest charge from which the battery can
still reach the target by the end of the window:

```text
floor = target - charge_rate × (minutes_left - margin) / 60
```

While the battery exports, the reserve follows this floor (rounded down to
the *Export reserve step*). If Home Assistant stops, the battery still stops
discharging at the last floor it was given. Once the battery's charge falls
to the floor, the phase changes to `final_charge` and the reserve goes to
100.

For example, with a 23:30–05:30 window, a 30 %/h charge rate and a 20 minute
margin, a battery that is empty at 23:30 does this:

- 23:30: charges at about 33 %/h and is full at about 02:30.
- 02:30: exports, with the reserve starting at 20 % and rising.
- About 03:40: the battery and the floor meet at about 55 %.
- About 05:00: the battery is full again.

That exports around 45 % of the battery. A fixed timetable (charge 23:30–01:30,
export 01:30–03:30, charge 03:30–05:30) either exports less or ends the night
short, because two hours of charging adds only about 66 %.

### Checks and retries

The automation re-evaluates every 5 minutes, when the window or the
evening-export time arrives, when the slot sensor or free-electricity
session changes and when Home Assistant starts. Each time it:

- re-sends the reserve if its reading differs from what it should be. Cloud
  integrations sometimes revert to a stale value.
- re-sends the reserve if, after *Re-send after* minutes in a phase, the
  power sensor shows the battery is not charging (or not exporting) when it
  should be.
- keeps the charger off while the battery exports.
- tries a charger command twice, waiting for the switch to change between
  attempts.

Every service call continues on error, so one failed cloud call does not stop
the rest.

## Setup

1. **Create the phase helper:** *Settings → Devices & services → Helpers →
   Create helper → Dropdown*, with exactly these options:
   `idle`, `slot_charge`, `evening_export`, `charge`, `export`,
   `final_charge`. Add `free_export` and `saving_export` if you use those
   features.
2. **Measure the charge rate:** look at how fast the battery's charge rises
   while it charges from the grid, in % per hour, and use a little less. For
   example, a Powerwall charging at 5 kW gains about 33 %/h, so use 30.
3. Create an automation from the blueprint:
   - **Battery:** the state-of-charge sensor, the backup reserve number and
     (recommended) the battery power sensor.
   - **Off-peak window and slots:** the window times. For Intelligent
     Octopus, the slot sensor is
     `binary_sensor.octopus_energy_<account>_intelligent_dispatching`. To
     charge during Octopus free-electricity sessions, also select
     `calendar.octopus_energy_<account>_octoplus_free_electricity_session`.
   - **EV charger:** the charger's on/off switch, and (recommended with
     Octopus) its power sensor.
4. Disable any older automations that change the reserve or the charger
   switch, so they don't fight this one.

### Octopus dispatch refresh

The Octopus Energy integration allows `refresh_intelligent_dispatches` 20
times an hour. After the car is plugged in, Octopus takes a few minutes to
publish its charging schedule. If you turn on *Refresh Intelligent Octopus
dispatches*, the automation refreshes:

- in a burst after the car is plugged in: at 0.5, 1.5, 2.5, 3.5, 5, 7.5 and
  10 minutes, stopping early if the car is unplugged. A sensor that comes
  back from `unavailable` does not count as a plug-in.
- while the car stays plugged in: every 5 minutes when a slot is active or
  starts within 30 minutes, otherwise every 15 minutes. These run 30 s after
  each battery check, so the next check uses the new data.
- 30 s after the car is unplugged,
- when the charger mode changes.

The first hour after plug-in, with a slot planned, has 16 refreshes (7 in
the burst, then 9 at 5-minute intervals).

This replaces separate "refresh every few minutes" automations, which hit the
limit and then fail when the refresh matters.

Slots get the faster rate because of how the integration confirms them. It
confirms a slot half an hour at a time, and only after a refresh that
succeeds while Octopus reports the charger as `SMART_CONTROL_IN_PROGRESS`.

### Planned slots while the car charges

The Octopus API sometimes fails to report the charger's status, with the
errors *Device status could not be fetched* (KT-CT-4360) and *Unable to fetch
planned dispatches* (KT-CT-4340). See
[BottlecapDave/HomeAssistant-OctopusEnergy#1949](https://github.com/BottlecapDave/HomeAssistant-OctopusEnergy/issues/1949).
While that happens, the dispatching sensor stays off, even though Octopus has
planned a slot and the car is charging in it.

If you select the *Charger power sensor*, the automation also counts a slot
when:

- a smart-charging slot in the sensor's `planned_dispatches` attribute covers
  the current time (bump and boost charges don't count), and
- the car has been drawing more than the *Car charging threshold* (1000 W by
  default) for a minute.

Once counted, the slot keeps counting through a pause in charging of up to
*Charging pause grace* (10 minutes). It stops when the planned slot ends.
Inside the off-peak window this check makes no difference, so the car is
still paused while the battery exports. Turn off *Count planned slots while
the car charges* to rely on the dispatching sensor alone.

### When a slot ends

The dispatching sensor can stay on for up to half an hour after the car's last
slot. Octopus then charges the peak rate, while the battery sits at a reserve
of 100 and the house (or the battery) uses the grid. With the *Charger power
sensor* selected, a slot ends once the car has stopped drawing power for the
*Charging pause grace*, and starts again if the car does. The car also has that
long to start at the beginning of a slot. If the power reading is unavailable,
the sensor decides.

### Free-electricity sessions

If you select a *Free-electricity session* calendar or binary sensor, a
session outside the off-peak window works like a smart-charging slot: the
reserve goes to 100 and the charger is turned on, then both go back to idle
when the session ends. For a calendar, the automation uses the event's start
and end times, so a session still starts at the next 5-minute check if the
calendar's state updates late.

Sessions inside the off-peak window make no difference, and an evening export
that is already running is not interrupted.

A separate automation that raises the reserve during a session won't work
alongside this one, because the next check puts the reserve back.

### Prices for the night export

A Powerwall in time-based control also needs a high sell price for the night
`export` phase. Its price guide should cover the time between the battery
being full and the final charge starting, for example 01:30–03:30 with a
23:30–05:30 window. Don't make that period much longer than the export needs.
In one test, a high price for most of the night made the Powerwall hold its
charge during an evening high-price period, probably because selling then no
longer looked better than selling later.

### Keeping charge for the evening

A high evening price can make the battery export until it is almost empty, and
the house then uses the grid at the peak rate until the window starts. Set
*Keep in the evening* (off by default, 10 % is a good start) to prevent that.
In the last 4 hours before the window, the *Allow export* select blocks export
once the battery is down to this level, plus *Evening use by the house* (10 %
per hour by default) for the time left, plus 10 minutes of export because the
charge reading can be out of date. The battery then only covers the house.

This also stops exports the battery starts by itself, not just the
`evening_export` phase. Export is allowed again if a smart-charging slot
starts, if the battery rises well above the level, and when the window starts.
It cannot help on a day when the house alone empties the battery.

Allow for a heavy load late in the evening, and for a low charge reading that
is too high. On one evening 25 % turned out to hold about 1.6 kWh, half of what
it should. 15 % for each setting covered all six evenings it was replayed against.

### Exporting around sessions

These are off by default. They need the matching options in the phase helper.

**Before a free-electricity session** (*Export before a free-electricity
session*): the battery empties to *Keep before a free session*, so it has room
to charge for free. The start time comes from the battery's charge and the
*Export rate*, rounded up to half an hour. For example, 80 % at 45 %/h starts
2 hours before the session. It is skipped if there is less than *Smallest
export worth doing* to export.

So that the house doesn't run from the grid before the session, the export
stops while there is still charge for it: *Keep for the house* (20 % per hour
by default) for the time left, on top of *Keep before a free session*, plus 10
minutes of export because the charge reading can be out of date. The *Allow
export* select then blocks export and the battery only covers the house until
the session starts. Without that select, the battery exports all the way down.

**During a saving session** (*Saving session calendar*): the charger is
paused and smart-charging slots do not charge the battery, so the house does
not import. The battery exports for *Saving session export time* (5 minutes by
default), then the *Allow export* select blocks export and the battery only
covers the house. Export is allowed again when the session ends. The
automation also allows export at all other times, so don't use this select to
block export by hand.

**Session prices:** a Powerwall in time-based control exports only when its
price guide makes that worthwhile, so in the daytime these features need *Set
session prices*. It uses the
[Powerwall Price Guide](https://github.com/AnalyticsEarth/ha-powerwall-price-guide)
integration to show the battery a high price while it should export and zero
during a free session. Prices are set 20 minutes ahead (*Set prices this
long before*) and the integration restores the originals afterwards. In tests a
Powerwall acted on new prices within 7 minutes. Don't set them hours ahead:
with 3 hours' notice it held its charge for the higher price, and the house ran
from the grid until the export began. If setting prices fails, the rest of the
automation carries on.

### Custom action

*When the battery misses its target* runs at the end of the window if the
battery is more than 2 % below the target, for example to send a
notification. The variables `soc` and `target` are available.

## Notes

- Times are in Home Assistant's local time zone. A window that crosses
  midnight is supported.
- Each export cycle adds a charge cycle to the battery. Raise *Smallest
  export worth doing* if the export rate is only just above the off-peak
  rate.
