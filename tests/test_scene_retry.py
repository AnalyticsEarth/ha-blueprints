"""The opt-in scene retry, shared by all remote blueprints.

After a scene is activated, the blueprint re-activates it `scene_retries` times,
`scene_retry_delay` seconds apart, so lights that missed the first command
catch up. A new press cancels pending retries; the releases of the press that
activated the scene do not.
"""

import asyncio

from homeassistant.core import ServiceCall

DELAY = 0.3  # seconds; real time, as the blueprint waits on a trigger timeout
SETTLE = DELAY + 0.25

HUE = "philips-hue/dimmer-switch-rwl021.yaml"
HUE_TYPES = ["initial_press", "repeat", "short_release", "long_press", "long_release"]
HUE_ON, HUE_UP, HUE_DOWN, HUE_OFF = (f"event.hue_button_{n}" for n in (1, 2, 3, 4))

STYRBAR = "ikea/styrbar-remote.yaml"
WHEEL = "ikea/bilresa-scroll-wheel.yaml"
DUAL = "ikea/bilresa-dual-button.yaml"
PRESS_TYPES = ["multi_press_1", "multi_press_2", "multi_press_3", "long_press", "long_release"]


async def _hue(ha, **inputs):
    for entity in (HUE_ON, HUE_UP, HUE_DOWN, HUE_OFF):
        ha.add_button(entity, HUE_TYPES)
    ha.light("light.a", brightness=128, color_temp_kelvin=3000)
    ha.live_scenes()
    base = {"on_buttons": [HUE_ON], "up_buttons": [HUE_UP],
            "down_buttons": [HUE_DOWN], "off_buttons": [HUE_OFF],
            "lights": ["light.a"], "scene_retry_delay": DELAY}
    base.update(inputs)
    await ha.setup(HUE, base)


async def _hue_tap(ha, entity, after=3.0):
    """A Hue tap: the release arrives about a second after the press."""
    await ha.press(entity, "initial_press", after=after, block=False)
    await ha.press(entity, "short_release", after=1.01, block=False)


async def test_off_by_default(ha):
    await _hue(ha, scene_off_tap="scene.off")
    await _hue_tap(ha, HUE_OFF)
    await asyncio.sleep(SETTLE)
    assert ha.scenes() == ["scene.off"]


async def test_scene_is_reactivated_after_the_delay(ha):
    await _hue(ha, scene_off_tap="scene.off", scene_retries=2)
    await _hue_tap(ha, HUE_OFF)
    assert ha.scenes() == ["scene.off"]  # the release did not cancel the retry
    # ~0.1 s has passed; retries are due at DELAY and 2 * DELAY
    await asyncio.sleep(DELAY)
    assert ha.scenes() == ["scene.off", "scene.off"]
    await asyncio.sleep(DELAY + 0.05)
    assert ha.scenes() == ["scene.off"] * 3
    await asyncio.sleep(SETTLE)
    assert ha.count("scene.turn_on") == 3


async def test_new_press_cancels_pending_retry(ha):
    await _hue(ha, scene_off_tap="scene.off", scene_on_tap="scene.on",
               scene_retries=1)
    await ha.press(HUE_OFF, "initial_press", block=False)
    await ha.press(HUE_ON, "initial_press", after=0.1, block=False)
    await asyncio.sleep(SETTLE)
    # Off's retry was dropped; On ran straight away and retried its own scene.
    assert ha.scenes() == ["scene.off", "scene.on", "scene.on"]


async def test_retries_the_scene_picked_from_the_cycle(ha):
    await _hue(ha, scene_cycle=["scene.a", "scene.b"], scene_retries=1)
    await _hue_tap(ha, HUE_ON)  # light.a is on: step to the first cycle scene
    await asyncio.sleep(SETTLE)
    assert ha.scenes() == ["scene.a", "scene.a"]


async def test_no_retry_without_a_scene(ha):
    await _hue(ha, scene_retries=1)
    await _hue_tap(ha, HUE_OFF)
    await asyncio.sleep(SETTLE)
    assert ha.count("light.turn_off") == 1
    assert ha.count("scene.turn_on") == 0


async def test_failed_retry_does_not_break_the_automation(ha):
    await _hue(ha, scene_off_tap="scene.off", scene_retries=1)
    calls = ha.calls["scene.turn_on"]

    async def flaky(call: ServiceCall) -> None:
        calls.append(call)
        if len(calls) > 1:
            raise RuntimeError("light did not answer")
        ha.hass.states.async_set("scene.off", "2099-01-01T00:00:00+00:00")

    ha.hass.services.async_register("scene", "turn_on", flaky)
    await _hue_tap(ha, HUE_OFF)
    await asyncio.sleep(SETTLE)
    assert ha.count("scene.turn_on") == 2
    assert ha.hass.states.get("automation.under_test").state == "on"


async def test_styrbar_side_scene(ha):
    for side in ("up", "down", "left", "right"):
        ha.add_button(f"event.styrbar_{side}", ["initial_press"])
    ha.live_scenes()
    await ha.setup(STYRBAR, {
        "up_buttons": ["event.styrbar_up"], "down_buttons": ["event.styrbar_down"],
        "left_buttons": ["event.styrbar_left"], "right_buttons": ["event.styrbar_right"],
        "scene_left_tap": "scene.warm", "scene_retries": 1,
        "scene_retry_delay": DELAY})
    await ha.press("event.styrbar_left", "initial_press", block=False)
    await asyncio.sleep(SETTLE)
    assert ha.scenes() == ["scene.warm", "scene.warm"]


async def test_wheel_hold_scene_survives_its_release(ha):
    for entity in ("event.wheel_cw", "event.wheel_ccw"):
        ha.add_button(entity, [f"multi_press_{n}" for n in range(1, 9)])
    ha.add_button("event.wheel_press", PRESS_TYPES)
    ha.live_scenes()
    await ha.setup(WHEEL, {
        "cw_entities": ["event.wheel_cw"], "ccw_entities": ["event.wheel_ccw"],
        "press_entities": ["event.wheel_press"], "scene_hold": "scene.off",
        "scene_retries": 1, "scene_retry_delay": DELAY})
    await ha.press("event.wheel_press", "long_press", block=False)
    await ha.press("event.wheel_press", "long_release", after=0.1, block=False)
    await asyncio.sleep(SETTLE)
    assert ha.scenes() == ["scene.off", "scene.off"]


async def test_wheel_rotation_cancels_retry(ha):
    for entity in ("event.wheel_cw", "event.wheel_ccw"):
        ha.add_button(entity, [f"multi_press_{n}" for n in range(1, 9)])
    ha.add_button("event.wheel_press", PRESS_TYPES)
    ha.light("light.a", brightness=128)
    ha.live_scenes()
    await ha.setup(WHEEL, {
        "cw_entities": ["event.wheel_cw"], "ccw_entities": ["event.wheel_ccw"],
        "press_entities": ["event.wheel_press"], "lights": ["light.a"],
        "scene_single": "scene.on", "scene_retries": 1, "scene_retry_delay": DELAY})
    await ha.press("event.wheel_press", "multi_press_1", block=False)
    await ha.press("event.wheel_cw", "multi_press_2", after=0.1, block=False)
    await asyncio.sleep(SETTLE)
    assert ha.scenes() == ["scene.on"]
    assert ha.count("light.turn_on") == 1  # the rotation ran without waiting


async def test_dual_button_scene(ha):
    for n in (1, 2):
        ha.add_button(f"event.dual_button_{n}", PRESS_TYPES)
    ha.live_scenes()
    await ha.setup(DUAL, {
        "button1": ["event.dual_button_1"], "button2": ["event.dual_button_2"],
        "scene_b2_single": "scene.off", "scene_retries": 1,
        "scene_retry_delay": DELAY})
    await ha.press("event.dual_button_2", "multi_press_1", block=False)
    await asyncio.sleep(SETTLE)
    assert ha.scenes() == ["scene.off", "scene.off"]
