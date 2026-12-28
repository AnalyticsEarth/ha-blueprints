# Changelog

## 2026-12-27 (energy)

### Added

- **Home battery off-peak charge and export cycle**: optional *Keep in the
  evening* and *Evening use by the house*. Battery export is blocked in the
  hours before the window once only enough charge is left to run the house, so
  an evening export does not end with the house on peak-rate electricity. Off
  by default; needs the *Allow export* select.

### Fixed

- **Home battery off-peak charge and export cycle**: with a *Charger power
  sensor*, a smart-charging slot now ends when the car stops charging. The
  Octopus dispatching sensor can stay on for another half hour at the peak
  rate, and the house ran from the grid until it turned off.

## 2026-12-24 (energy)

### Added

- **Home battery off-peak charge and export cycle**: optional
  *Free-electricity session* calendar or binary sensor. During a session
  outside the off-peak window, the battery charges and the charger is turned
  on, as in a smart-charging slot.
- **Home battery off-peak charge and export cycle**: optional export before a
  free-electricity session, and a small capped export during saving sessions
  with the charger paused and smart-charging slots ignored. Both can set
  temporary prices, 20 minutes ahead by default, through the Powerwall Price
  Guide integration. They need
  two new phase helper options, `free_export` and `saving_export`. The export
  before a free session stops early enough to run the house until it starts
  (*Keep for the house*).

## 2026-12-23 (energy)

### Added

- **Home battery off-peak charge and export cycle**: optional *Charger power
  sensor* and *Count planned slots while the car charges*. A smart-charging
  slot in the Octopus `planned_dispatches` attribute counts as active once
  the car is drawing power, so the battery still charges during slots when
  the Octopus API fails to confirm them (KT-CT-4360 / KT-CT-4340). A short
  pause in charging does not end the slot.

### Changed

- **Home battery off-peak charge and export cycle**: while the car is plugged
  in, Octopus dispatches are refreshed every 5 minutes when a slot is active
  or due within 30 minutes, instead of every 15. The other refreshes run 30 s
  after each battery check, and a change to the planned slots triggers a
  check straight away.

## 2026-12-20 (energy)

### Added

- **Home battery off-peak charge and export cycle**: one automation that runs
  a home battery through the night via its backup reserve. It charges, then
  exports down to a floor that rises with the time left, then charges again
  so it is full by the end of the window. It charges outside the window only
  during smart-charging slots, and pauses the EV charger while exporting
  (even during a slot). It re-checks every 5 minutes, re-sends the reserve
  when a cloud reading is stale or the battery isn't doing what it should,
  and can refresh Intelligent Octopus dispatches within the integration's
  rate limit. After plug-in, it refreshes in a burst over the first 10
  minutes while Octopus sets the schedule, then every 15 minutes.

## 2026-12-14 (all remotes)

### Added

- **All remote blueprints**: optional *Scene retries* and *Scene retry delay*
  (under *Advanced*). After a scene is activated, the blueprint re-activates
  it a few seconds later so lights that missed the command catch up; Home
  Assistant only re-sends to lights not yet in the scene's state. A new press
  cancels pending retries. Off by default.

## 2026-11-14 (Philips Hue)

### Added

- **Philips Hue dimmer switch RWL020 / RWL021**: tap and hold scenes for the
  Up and Down buttons, so all four buttons can activate a scene on tap and on
  hold. Setting one replaces the default dimming for that gesture.

## 2026-11-08 (Philips Hue)

### Added

- **Philips Hue dimmer switch RWL020 / RWL021 (Hue Bridge)**: On (with Hue
  app-style scene cycling), Up / Down tap and hold dimming, Off, On hold for
  full brightness, per-gesture scene and custom action overrides, mirroring
  across switches. Responds on press by default to avoid the bridge's ~1 s
  event batching, and uses queued mode so bunched taps all run. Tested
  against a capture from a real RWL021.

## 2026-11-08 (real-device testing)

### Fixed

- All remote blueprints: the first press on a button that had never been used
  (entity state `unknown`) was ignored. Only `unavailable` is filtered now.

### Changed

- BILRESA scroll wheel: *Brightness per notch* default raised from 5 % to
  10 %. Real hardware sends one event per notch on slow turns and drops fast
  spins of more than 8 notches.
- Docs: added recorded event sequences for STYRBAR ("Remote Control N2"), the
  scroll wheel entity labels, and RODRET support in the dual button blueprint.
- Tests: replay real event captures (`tests/test_real_capture.py`).

## 2026-11-08

### Added

- **IKEA BILRESA dual button (Matter)**: on/off, hold to dim, double press for
  scene cycle or full/minimum brightness, per-gesture scene and custom action
  overrides, mirroring across multiple remotes.
- **IKEA BILRESA scroll wheel (Matter)**: one automation per channel; rotation
  controls brightness, colour temperature or a scene cycle, scaled by notches;
  press toggles, double press goes to full brightness; triple press and hold
  available for scenes and custom actions.
- **IKEA STYRBAR remote (Matter via DIRIGERA)**: up/down on/off and hold to
  dim, left/right scene cycle or colour temperature, duplicate-event debounce.
