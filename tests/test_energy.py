"""Behaviour tests for blueprints/automation/energy/home-battery-off-peak-cycle.yaml.

Times are UTC with a 23:30-05:30 window, a 30 %/h charge rate and a 20 minute
margin, so the export floor is 100 - 30 * (minutes_left - 20) / 60.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from homeassistant.core import ServiceCall
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import async_fire_time_changed

BP = "energy/home-battery-off-peak-cycle.yaml"
PHASES = ["idle", "slot_charge", "evening_export", "charge", "export", "final_charge"]
SOC, RESERVE, POWER = "sensor.pw_soc", "number.pw_reserve", "sensor.pw_power"
SLOT, CAR, PLUGGED, MODE = "binary_sensor.slot", "switch.car", "binary_sensor.plugged", "select.mode"
HELPER = "input_select.battery_phase"


def _at(hh: int, mm: int, ss: int = 0, day: int = 20) -> datetime:
    """A time on the night of 20 Dec (times before noon are the next morning)."""
    if hh < 12:
        day += 1
    return datetime(2026, 12, day, hh, mm, ss, tzinfo=timezone.utc)


class Night:
    def __init__(self, ha, freezer) -> None:
        self.ha, self.hass, self.freezer = ha, ha.hass, freezer
        self.reserve_calls: list[float] = []
        self.car_calls: list[str] = []
        self.refreshes = 0
        self.custom: list[dict[str, Any]] = []

    async def setup(self, at: datetime, phase: str = "idle", soc: float = 10,
                    reserve: float = 0, power: float = 0.0, slot: str = "off",
                    car: str = "off", plugged: str = "on", **inputs: Any) -> None:
        hass = self.hass
        await hass.config.async_set_time_zone("UTC")
        self.freezer.move_to(at)
        assert await async_setup_component(
            hass, "input_select",
            {"input_select": {"battery_phase": {"options": PHASES, "initial": phase}}})
        hass.states.async_set(SOC, str(soc), {"device_class": "battery", "unit_of_measurement": "%"})
        hass.states.async_set(RESERVE, str(reserve))
        hass.states.async_set(POWER, str(power), {"device_class": "power", "unit_of_measurement": "kW"})
        hass.states.async_set(SLOT, slot)
        hass.states.async_set(CAR, car)
        hass.states.async_set(PLUGGED, plugged)
        hass.states.async_set(MODE, "Boost")

        async def set_value(call: ServiceCall) -> None:
            self.reserve_calls.append(float(call.data["value"]))
            hass.states.async_set(RESERVE, str(float(call.data["value"])))

        async def turn(call: ServiceCall) -> None:
            state = "on" if call.service == "turn_on" else "off"
            self.car_calls.append(state)
            hass.states.async_set(CAR, state)

        async def refresh(call: ServiceCall) -> None:
            self.refreshes += 1

        async def custom(call: ServiceCall) -> None:
            self.custom.append(dict(call.data))

        hass.services.async_register("number", "set_value", set_value)
        hass.services.async_register("switch", "turn_on", turn)
        hass.services.async_register("switch", "turn_off", turn)
        hass.services.async_register("octopus_energy", "refresh_intelligent_dispatches", refresh)
        hass.services.async_register("test", "custom", custom)

        base = {
            "soc_sensor": SOC, "reserve_number": RESERVE, "battery_power_sensor": POWER,
            "slot_sensor": SLOT, "car_switch": CAR, "phase_helper": HELPER,
            "car_retry_seconds": 0,
        }
        base.update(inputs)
        await self.ha.setup(BP, base)
        self.reset()

    def reset(self) -> None:
        self.reserve_calls.clear()
        self.car_calls.clear()
        self.refreshes = 0

    async def at(self, when: datetime) -> None:
        """Move the clock to `when` and fire any time triggers due."""
        self.freezer.move_to(when)
        async_fire_time_changed(self.hass, when)
        await self.hass.async_block_till_done()

    async def set(self, entity_id: str, state: Any) -> None:
        old = self.hass.states.get(entity_id)
        self.hass.states.async_set(entity_id, str(state), old.attributes if old else {})
        await self.hass.async_block_till_done()

    @property
    def phase(self) -> str:
        return self.hass.states.get(HELPER).state

    @property
    def reserve(self) -> float:
        return float(self.hass.states.get(RESERVE).state)

    @property
    def car(self) -> str:
        return self.hass.states.get(CAR).state


@pytest.fixture
async def night(ha, freezer):
    n = Night(ha, freezer)
    yield n
    # detach the time triggers so no timers linger after the test
    if ha.hass.states.get("automation.under_test"):
        await ha.hass.services.async_call(
            "automation", "turn_off", {"entity_id": "automation.under_test"}, blocking=True)
        await ha.hass.async_block_till_done()


async def test_window_start_charges_battery_and_allows_car(night):
    await night.setup(_at(23, 29, 30), soc=1)
    await night.at(_at(23, 30))
    assert night.phase == "charge"
    assert night.reserve == 100
    assert night.car == "on"


async def test_full_battery_exports_down_to_floor_with_car_paused(night):
    await night.setup(_at(2, 29, 30), phase="charge", soc=99.5, reserve=100, car="on")
    await night.at(_at(2, 30))
    assert night.phase == "export"
    # 180 min left: floor = 100 - 30 * 160 / 60 = 20
    assert night.reserve == 20
    assert night.car == "off"
    assert night.car_calls == ["off"]


async def test_export_reserve_follows_rising_floor(night):
    await night.setup(_at(2, 59, 30), phase="export", soc=80, reserve=20, power=5.0)
    await night.at(_at(3, 0))
    # 150 min left: floor = 100 - 30 * 130 / 60 = 35
    assert night.phase == "export"
    assert night.reserve_calls == [35]


async def test_export_ends_when_floor_reaches_charge(night):
    await night.setup(_at(3, 44, 30), phase="export", soc=55, reserve=55, power=5.0)
    await night.at(_at(3, 45))
    # 105 min left: floor = 100 - 30 * 85 / 60 = 57.5
    assert night.phase == "final_charge"
    assert night.reserve == 100
    assert night.car == "on"


async def test_slot_ending_inside_window_does_not_stop_charging(night):
    """The 01:30 race: a car slot ending inside the window changes nothing."""
    await night.setup(_at(1, 29, 50), phase="charge", soc=70, reserve=100,
                      power=-5.0, slot="on", car="on")
    await night.set(SLOT, "off")
    await night.at(_at(1, 30))
    assert night.phase == "charge"
    assert night.reserve_calls == []
    assert night.car_calls == []


async def test_slot_outside_window_charges_then_idles(night):
    await night.setup(_at(19, 33), soc=0)
    await night.set(SLOT, "on")
    assert night.phase == "slot_charge"
    assert night.reserve == 100
    assert night.car == "on"
    night.reset()
    await night.at(_at(21, 0))
    await night.set(SLOT, "off")
    assert night.phase == "idle"
    assert night.reserve == 0
    assert night.car == "off"


async def test_idle_does_not_fight_charger_after_plug_in(night):
    await night.setup(_at(18, 0), soc=50)
    await night.set(CAR, "on")  # charger resumes when the car is plugged in
    await night.at(_at(18, 5))
    assert night.car == "on"
    assert night.car_calls == []


async def test_car_stays_paused_during_export_even_in_a_slot(night):
    await night.setup(_at(2, 44, 30), phase="export", soc=80, reserve=25, power=5.0)
    await night.set(SLOT, "on")
    await night.set(CAR, "on")  # the slot resumes the charger
    await night.at(_at(2, 45))
    assert night.phase == "export"
    assert night.car == "off"


async def test_late_charge_skips_export(night):
    await night.setup(_at(2, 59, 30), phase="charge", soc=30, reserve=100,
                      power=-5.0, car="on")
    await night.at(_at(3, 0))
    # needs 70 / 30 h + 20 min = 160 min, only 150 left
    assert night.phase == "final_charge"
    await night.set(SOC, 100)
    await night.at(_at(5, 0))
    assert night.phase == "final_charge"
    assert night.reserve == 100


async def test_late_full_battery_still_exports_a_little(night):
    await night.setup(_at(4, 9, 30), phase="charge", soc=99.5, reserve=100, car="on")
    await night.at(_at(4, 10))
    # 80 min left: floor = 100 - 30 * 60 / 60 = 70, room for 29.5 %
    assert night.phase == "export"
    assert night.reserve == 70


async def test_too_late_to_export(night):
    await night.setup(_at(4, 54, 30), phase="charge", soc=99.5, reserve=100, car="on")
    await night.at(_at(4, 55))
    # 35 min left: floor = 92.5, export would be only 7 %
    assert night.phase == "final_charge"
    assert night.car == "on"


async def test_evening_export_above_threshold(night):
    await night.setup(_at(22, 32, 30), soc=45, reserve=100, phase="slot_charge",
                      slot="on", car="on", evening_export=True,
                      evening_export_time="22:33:00", evening_export_soc=40)
    await night.at(_at(22, 33))
    assert night.phase == "evening_export"
    assert night.reserve == 0
    assert night.car == "off"
    # a slot starting later does not resume charging
    await night.set(SLOT, "off")
    await night.set(SLOT, "on")
    assert night.phase == "evening_export"
    await night.at(_at(23, 30))
    assert night.phase == "charge"
    assert night.reserve == 100
    assert night.car == "on"


async def test_evening_export_below_threshold_does_nothing(night):
    await night.setup(_at(22, 32, 30), soc=30, evening_export=True,
                      evening_export_time="22:33:00", evening_export_soc=40)
    await night.at(_at(22, 33))
    assert night.phase == "idle"
    await night.set(SOC, 45)  # rising later does not start it
    await night.at(_at(22, 40))
    assert night.phase == "idle"


async def test_resends_reserve_when_readback_reverts(night):
    await night.setup(_at(0, 9, 30), phase="charge", soc=40, reserve=100, power=-5.0, car="on")
    await night.set(RESERVE, 0)  # a stale poll from the cloud
    await night.at(_at(0, 10))
    assert night.reserve_calls == [100]


async def test_resends_reserve_when_battery_does_not_export(night):
    await night.setup(_at(2, 30), phase="charge", soc=99.5, reserve=100)
    await night.at(_at(2, 30, 1))
    assert night.phase == "export"
    night.reset()
    await night.at(_at(2, 35))  # too soon to judge
    assert night.reserve_calls == []
    await night.at(_at(2, 40))  # the floor rose to 25: a new value, not a resend
    assert night.reserve_calls == [25]
    await night.at(_at(2, 45))  # 15 min in and power still 0: re-send
    assert night.reserve_calls == [25, 25]


async def test_no_resend_without_power_sensor_when_readback_matches(night):
    await night.setup(_at(2, 30), phase="charge", soc=99.5, reserve=100,
                      battery_power_sensor=[])
    await night.at(_at(2, 30, 1))
    night.reset()
    await night.at(_at(2, 40))
    await night.at(_at(2, 45))
    assert night.reserve_calls == [25]


async def test_missed_window_start_recovers_at_next_check(night):
    """Home Assistant was down at 23:30: the next 5-minute check catches up."""
    await night.setup(_at(2, 0, 30), phase="idle", soc=50)
    await night.at(_at(2, 5))
    assert night.phase == "charge"
    assert night.reserve == 100


async def test_unavailable_soc_keeps_phase(night):
    await night.setup(_at(3, 0), phase="export", soc=80, reserve=35, power=5.0)
    await night.set(SOC, "unavailable")
    await night.at(_at(3, 5))
    assert night.phase == "export"


async def test_window_end_idles_and_reports_shortfall(night):
    await night.setup(_at(5, 29, 30), phase="final_charge", soc=80, reserve=100, car="on",
                      shortfall_action=[{"action": "test.custom",
                                         "data": {"soc": "{{ soc }}", "target": "{{ target }}"}}])
    await night.at(_at(5, 30))
    assert night.phase == "idle"
    assert night.reserve == 0
    assert night.car == "off"
    assert night.custom == [{"soc": 80.0, "target": 100}]


async def test_no_shortfall_when_full(night):
    await night.setup(_at(5, 29, 30), phase="final_charge", soc=100, reserve=100,
                      shortfall_action=[{"action": "test.custom"}])
    await night.at(_at(5, 30))
    assert night.custom == []


async def test_dispatch_refresh_burst_after_plug_in(night):
    await night.setup(_at(18, 0, 30), plugged="off", refresh_dispatches=True,
                      car_plugged_sensor=PLUGGED, charge_mode_select=MODE)
    await night.set(PLUGGED, "on")  # plugged in at 18:00:30
    await night.at(_at(18, 1, 5))
    assert night.refreshes == 1  # 30 s
    await night.at(_at(18, 4, 5))
    assert night.refreshes == 4  # 1.5, 2.5, 3.5 min
    await night.at(_at(18, 10, 35))
    assert night.refreshes == 7  # 5, 7.5, 10 min
    await night.at(_at(18, 14, 59))
    assert night.refreshes == 7  # the burst is over
    await night.at(_at(18, 15))
    assert night.refreshes == 8  # back to every 15 minutes
    await night.at(_at(18, 29, 59))
    assert night.refreshes == 8
    await night.at(_at(18, 30))
    assert night.refreshes == 9
    await night.set(MODE, "Eco")
    assert night.refreshes == 10


async def test_burst_stops_when_unplugged(night):
    await night.setup(_at(18, 0, 30), plugged="off", refresh_dispatches=True,
                      car_plugged_sensor=PLUGGED)
    await night.set(PLUGGED, "on")
    await night.at(_at(18, 2, 5))
    assert night.refreshes == 2
    await night.set(PLUGGED, "off")
    await night.at(_at(18, 2, 40))
    assert night.refreshes == 3  # the unplug refresh
    await night.at(_at(18, 14, 0))
    assert night.refreshes == 3


async def test_reconnect_does_not_start_a_burst(night):
    await night.setup(_at(18, 0, 30), plugged="on", refresh_dispatches=True,
                      car_plugged_sensor=PLUGGED)
    await night.set(PLUGGED, "unavailable")
    await night.set(PLUGGED, "on")
    await night.at(_at(18, 11, 0))
    assert night.refreshes == 0


async def test_no_dispatch_refresh_when_unplugged_or_disabled(night):
    await night.setup(_at(18, 14, 30), plugged="off", refresh_dispatches=True,
                      car_plugged_sensor=PLUGGED)
    await night.at(_at(18, 15))
    assert night.refreshes == 0


async def test_dispatch_refresh_off_by_default(night):
    await night.setup(_at(18, 0, 30), plugged="off", car_plugged_sensor=PLUGGED)
    await night.set(PLUGGED, "on")
    await night.at(_at(18, 11, 0))
    assert night.refreshes == 0


async def test_minimal_setup_loads(night):
    """Only the required inputs: battery, reserve and helper."""
    await night.setup(_at(23, 29, 30), soc=1, battery_power_sensor=[], slot_sensor=[],
                      car_switch=[])
    await night.at(_at(23, 30))
    assert night.phase == "charge"
    assert night.reserve == 100


async def test_full_night_simulation(night):
    """Charge, export, charge again: ends full with a real export in between."""
    await night.setup(_at(23, 29, 30), soc=0, car="on")
    soc, t = 0.0, _at(23, 30)
    exported = 0.0
    while t < _at(5, 30):
        await night.at(t)
        if night.reserve > soc:
            step = min(33 / 12, night.reserve - soc)  # 33 %/h, 5 min ticks
            power = -5.0
        else:
            step = -min(37 / 12, soc - night.reserve)
            power = 5.0
            exported += -step
        soc = max(0.0, min(100.0, soc + step))
        await night.set(SOC, round(soc, 1))
        await night.set(POWER, power)
        t += timedelta(minutes=5)
    await night.at(_at(5, 30))
    assert soc >= 99
    assert exported > 40
