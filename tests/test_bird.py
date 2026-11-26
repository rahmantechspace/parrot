import json
import random
import time

import numpy as np
import pytest
from PIL import ImageOps

from parrot.frontend.parrot import bird as birdmod
from parrot.frontend.parrot.bird import Bird

POSES = ["side", "side_talk", "toward", "toward_talk", "preen", "look_back", "happy", "fly_up", "fly_mid",
         "fly_down"]


@pytest.fixture(scope="module")
def art():
    return birdmod._art()


def test_poses_load(art):
    for name in POSES:
        assert name in art.poses, name
        im = art.images[name]
        assert im.mode == "RGBA" and im.size == (art.canvas, art.canvas)
        assert im.getchannel("A").getextrema()[1] >= 250
    folder = birdmod._assets_dir()
    total = sum(p.stat().st_size for p in folder.iterdir())
    assert total < 6 * 1024 * 1024
    man = json.loads((folder / "poses.json").read_text())
    for name in ("side", "toward", "look_back", "happy", "preen"):
        assert man["poses"][name]["eye"], name


def test_blinks_close_the_eyes_and_nothing_else():
    """Blinks are drawn by the engine (eyelids in the bird's own eye-ring colour), always in register."""
    b = Bird(240, seed=1)
    for pose in ("side", "toward", "look_back"):
        open_ = np.asarray(birdmod._unpremul(b._variant(pose, "right", False, 0))).astype(int)
        shut = np.asarray(birdmod._unpremul(b._variant(pose, "right", True, 0))).astype(int)
        changed = np.abs(open_ - shut).sum(-1) > 30
        assert changed.sum() > 20, pose                      # the eye really closes
        assert changed.mean() < 0.01, pose                   # ...and only the eye changes


def test_perched_poses_share_feet(art):
    """Switching perched poses must not make the bird jump: the feet stay on the same spot."""
    fx, fy = art.manifest["feet"]
    for name in ("side", "toward", "preen", "look_back", "happy"):
        a = np.asarray(art.images[name]).astype(int)
        low = a[int(fy) - 25:int(fy) + 3]
        R, G, B, A = low[..., 0], low[..., 1], low[..., 2], low[..., 3]
        feet = (A > 200) & (R > G) & (R > B)            # pinkish toes (tail tips are green/blue)
        xs = np.nonzero(feet)[1]
        assert len(xs) > 20, name
        assert abs(xs.mean() - fx) < art.canvas * 0.06, name


@pytest.mark.parametrize("size", [64, 100, 125])
def test_frame_size(size):
    b = Bird(size, seed=1)
    for state in birdmod.STATES:
        b.set_state(state)
        for i in range(5):
            im = b.frame(10 + i / 30, 0.3)
            assert im.size == (size, size) and im.mode == "RGBA"
            assert im.getbbox() is not None


def test_invalid_args():
    b = Bird(80, seed=1)
    with pytest.raises(ValueError):
        b.set_state("dancing")
    with pytest.raises(ValueError):
        b.face("up")


def test_happy_and_confused_return_to_idle():
    b = Bird(80, seed=2)
    b.frame(0.0)
    b.set_state("happy")
    b.frame(1.0)
    assert b.state == "happy"
    assert b._choose(1.2)[0] == "happy"
    for i in range(60):
        b.frame(1.0 + i / 30)
    assert b.state == "idle"
    b.set_state("confused")
    b.frame(5.0)
    assert b.state == "confused"
    for i in range(60):
        b.frame(5.0 + i / 30)
    assert b.state == "idle"


def _blink_starts(seed, seconds=60.0, state="idle"):
    b = Bird(64, rng=random.Random(seed))
    b.set_state(state)
    starts, prev = [], False
    for i in range(int(seconds * 30)):
        t = 100 + i / 30
        b.frame(t)
        closed = b._key[2]
        if closed and not prev:
            starts.append(t)
        prev = closed
    return starts


def test_blink_scheduling_seeded():
    a = _blink_starts(11)
    assert a == _blink_starts(11)            # deterministic
    assert a != _blink_starts(12)
    assert 8 <= len(a) <= 40                 # every 2-6 s, sometimes double
    gaps = np.diff(a)
    assert gaps.max() < 7.0
    # listening blinks more often
    assert len(_blink_starts(11, state="listening")) > len(a) * 0.9


def test_paused_eyes_closed():
    b = Bird(80, seed=3)
    b.set_state("paused")
    for i in range(30):
        b.frame(i / 30)
        assert b._key[2] is True


def test_facing_mirror():
    r, lb = Bird(100, seed=4), Bird(100, seed=4)
    r.face("right")
    lb.face("left")
    for i in range(20):                     # let the turn finish
        r.frame(i / 30)
        lb.frame(i / 30)
    assert lb._key[1] == "left" and r._key[1] == "right"
    vr = r._variant("side", "right", False, 0).convert("RGBA")
    vl = lb._variant("side", "left", False, 0).convert("RGBA")
    assert np.array_equal(np.asarray(ImageOps.mirror(vr)), np.asarray(vl))
    fr = np.asarray(ImageOps.mirror(r.frame(1.0))).astype(int)
    fl = np.asarray(lb.frame(1.0)).astype(int)
    assert np.abs(fr[..., 3] - fl[..., 3]).mean() < 12


def test_turn_passes_through_three_quarter_pose():
    b = Bird(80, seed=5)
    b.frame(0.0)
    b.face("left")
    b.frame(0.03)
    assert b._key[0] == "toward"
    for i in range(10):
        b.frame(0.06 + i / 30)
    assert b.facing == "left" and b._key[1] == "left"


def test_look_at_sets_facing():
    b = Bird(100, seed=6)
    b.look_at(400, 50)
    b.frame(0.0)
    for i in range(10):
        b.frame(0.03 * (i + 1))
    assert b.facing == "right"
    b.look_at(50, 50)
    b.frame(1.0)
    assert b.facing == "toward"


def test_flying_flaps_and_faces_travel():
    b = Bird(80, seed=7)
    b.face("left")
    b.set_state("flying")
    seen = set()
    for i in range(30):
        b.frame(i / 30)
        seen.add(b._key[0])
    assert {"fly_up", "fly_down"} <= seen
    assert b._key[1] == "left"


def test_talking_beak_follows_level():
    b = Bird(80, seed=8)
    b.set_state("talking")
    b.face("right")
    opened = []
    for i in range(60):
        lvl = 0.9 if (i // 4) % 2 == 0 else 0.0
        b.frame(i / 30, lvl)
        opened.append(b._key[0].endswith("_talk"))
    assert any(opened) and not all(opened)
    # no level -> synthetic speech rhythm still moves the beak
    b2 = Bird(80, seed=8)
    b2.set_state("talking")
    keys = set()
    for i in range(60):
        b2.frame(i / 30, 0.0)
        keys.add(b2._key[0])
    assert "side_talk" in keys and "side" in keys


def test_idle_is_varied():
    b = Bird(64, seed=9)
    poses = set()
    for i in range(120 * 30):
        b.frame(i / 30)
        poses.add(b._key[0])
        if b._act:
            poses.add("act:" + b._act.name)
    assert {"preen", "look_back", "toward"} <= poses
    assert len([p for p in poses if p.startswith("act:")]) >= 4


def test_performance_budget():
    b = Bird(100, seed=10)
    b.frame(0.0)
    t = time.perf_counter()
    for i, st in enumerate(["idle"] * 100 + ["listening"] * 50 + ["talking"] * 50 + ["flying"] * 50 + ["thinking"] * 50):
        if i % 50 == 0:
            b.set_state(st)
        b.frame(1 + i / 30, 0.4)
    assert time.perf_counter() - t < 1.5


def test_turning_completes_even_when_asked_every_frame():
    """face() is called every frame while the parrot chases something: the turn must still finish."""
    b = Bird(96, seed=3)
    t = 100.0
    b.frame(t)
    b._set_facing("left")
    for k in range(30):
        b.face("right")
        b.frame(t + k * 0.03)
    assert b.facing == "right" and b._turn is None
    assert b._choose(t + 1.0)[0] == "side"
