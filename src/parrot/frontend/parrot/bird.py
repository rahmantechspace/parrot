"""The living bird: a pose-based, behaviour-driven parrot.

Unlike :mod:`parrot.mascot` (one picture, procedurally wobbled), this module
switches between several illustrated poses of the same parrot (profile, head
tilt, preening, looking back, happy, two flight frames) and layers small,
bird-like motions on top:

* quick head *saccades* (parrots move their heads in jerks, not sine waves),
  pre-rendered as tiny head-rotation warps of every pose;
* blinks (procedural eyelid over each pose's eye, from the manifest),
  sometimes doubled;
* breathing, weight shifts, little hops, foot shuffles, feather fluffing;
* beak open/closed while talking (driven by the TTS level or a speech rhythm);
* crossfades of ~100 ms between poses and a turn *through* the 3/4 pose when
  switching facing, so nothing pops.

Everything is pre-scaled to ``size_px`` so :meth:`Bird.frame` only blends two
small images and applies one affine transform (well under 1 ms at 100 px).

Typical use (Tk thread, ~30 fps)::

    bird = Bird(size_px)
    bird.set_state("listening"); bird.face("right")
    img = bird.frame(time.time(), level)      # RGBA size_px x size_px
"""

from __future__ import annotations

import json
import math
import random
import threading
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

STATES = ("idle", "listening", "talking", "thinking", "flying", "happy", "confused", "paused")
DIRECTIONS = ("left", "right", "toward")

# head rotation (degrees, positive = beak up for a right-facing bird) per saccade index
HEAD_ANGLES = {-2: -13.0, -1: -6.0, 0: 0.0, 1: 6.0, 2: 13.0}

FLAP_HZ = 6.5       # wingbeats per second while flying
FADE_POSE = 0.11      # crossfade between poses
FADE_HEAD = 0.05      # head saccade
FADE_BLINK = 0.035
FADE_BEAK = 0.03


def _assets_dir() -> Path:
    from parrot import config
    return Path(config.resource_path("poses"))


# --------------------------------------------------------------------------- art
_ART = None
_ART_LOCK = threading.Lock()


_TIPS: dict[int, dict[str, tuple]] = {}


def _beak_tips(art) -> dict[str, tuple]:
    """Beak tip of every (right-facing) pose: the front-most opaque pixel of the head region."""
    tips = _TIPS.get(id(art))
    if tips is None:
        tips = {}
        for name, im in art.images.items():
            a = np.asarray(im.getchannel("A").resize((256, 256), Image.BILINEAR)) > 128
            rows = a if name == "peck" else a[: int(256 * (0.55 if name.startswith("fly") else 0.6))]
            cols = np.nonzero(rows.any(axis=0))[0]
            if not len(cols):
                continue
            if name == "peck":
                # head down: the beak tip is the lowest point of the head (everything in front of the feet)
                front = a[:, int(256 * 0.64):]
                ys = np.nonzero(front.any(axis=1))[0]
                y = int(ys.max())
                xs = np.nonzero(front[max(0, y - 2):y + 1].any(axis=0))[0] + int(256 * 0.64)
                tips[name] = ((float(xs.mean()) + 0.5) / 256, (y + 0.5) / 256)
                continue
            x = int(cols.max())
            ys = np.nonzero(rows[:, x])[0]
            tips[name] = ((x + 0.5) / 256, (float(ys.mean()) + 0.5) / 256)
        _TIPS[id(art)] = tips
    return tips


class _Art:
    """Full-resolution poses + manifest, loaded once per process."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.manifest = json.loads((folder / "poses.json").read_text(encoding="utf-8"))
        self.canvas = int(self.manifest["canvas"])
        self.poses: dict[str, dict] = self.manifest["poses"]
        self.images: dict[str, Image.Image] = {}
        for name, info in self.poses.items():
            self.images[name] = Image.open(folder / info["file"]).convert("RGBA")


def _art(folder: Path | None = None) -> _Art:
    global _ART
    with _ART_LOCK:
        if folder is not None:
            return _Art(Path(folder))
        if _ART is None:
            _ART = _Art(_assets_dir())
        return _ART


def _premul(img: Image.Image) -> Image.Image:
    return img.convert("RGBa")


def _unpremul(img: Image.Image) -> Image.Image:
    return img.convert("RGBA")


def _head_warp(img: Image.Image, info: dict, angle_deg: float) -> Image.Image:
    """Rotate the head of ``img`` (canvas coordinates from ``info``) about the neck."""
    if not angle_deg or "head" not in info:
        return img
    arr = np.asarray(img).astype(np.float32)
    arr[..., :3] *= arr[..., 3:4] / 255.0
    h, w = arr.shape[:2]
    s = w / info["_canvas"]
    hx, hy, hr = (v * s for v in info["head"])
    nx, ny = (v * s for v in info.get("neck", (hx, hy + hr)))
    Y, X = np.mgrid[0:h, 0:w].astype(np.float32)
    d = np.sqrt((X - hx) ** 2 + (Y - hy) ** 2)
    m = np.clip(1.0 - (d - hr) / (hr * 0.9), 0.0, 1.0)
    m = m * m * (3 - 2 * m)                    # smoothstep falloff into the neck
    th = -math.radians(angle_deg)              # +angle = beak up (counter-clockwise on screen)
    ct, st = math.cos(th), math.sin(th)
    # inverse map: source = R(-th) * (dst - n) + n, blended by mask
    dx, dy = X - nx, Y - ny
    sx = ct * dx + st * dy + nx
    sy = -st * dx + ct * dy + ny
    sx = X + m * (sx - X)
    sy = Y + m * (sy - Y)
    sx = np.clip(sx, 0, w - 1.001)
    sy = np.clip(sy, 0, h - 1.001)
    x0, y0 = sx.astype(np.int32), sy.astype(np.int32)
    fx, fy = (sx - x0)[..., None], (sy - y0)[..., None]
    out = (arr[y0, x0] * (1 - fx) * (1 - fy) + arr[y0, x0 + 1] * fx * (1 - fy)
           + arr[y0 + 1, x0] * (1 - fx) * fy + arr[y0 + 1, x0 + 1] * fx * fy)
    a = out[..., 3:4]
    rgb = np.where(a > 0, out[..., :3] * 255.0 / np.maximum(a, 1e-3), 0)
    return Image.fromarray(np.concatenate([np.clip(rgb, 0, 255), a], -1).astype(np.uint8), "RGBA")


def _eyelid(img: Image.Image, info: dict, eyes=None) -> Image.Image:
    """Close the pose's eyes (canvas coords, ``info['eyes']``) the way a parrot does: pale eyelid skin in the
    colour of the bird's own eye-ring, softly shaded, with a thin closed-eye slit."""
    eyes = eyes if eyes is not None else (info.get("eyes") or ([info["eye"]] if info.get("eye") else []))
    if not eyes:
        return img
    out = img.copy()
    s = img.width / info["_canvas"]
    arr = np.asarray(img).astype(np.float32)
    h, w = arr.shape[:2]
    Y, X = np.mgrid[0:h, 0:w]
    lum = arr[..., :3].mean(-1)
    ss = 4                                               # supersample the lid for smooth edges
    lid = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    dr = ImageDraw.Draw(lid)
    for eye in eyes:
        ex, ey, er = eye[0] * s, eye[1] * s, eye[2] * s
        d = np.sqrt((X - ex) ** 2 + (Y - ey) ** 2)
        # the pale skin ring right around the eye gives the eyelid colour
        ring = (d > er * 1.05) & (d < er * 1.75) & (arr[..., 3] > 200) & (lum > 150)
        skin = np.median(arr[ring][:, :3], axis=0) if ring.sum() > 3 else np.array([228, 222, 210], np.float32)
        top = tuple(int(min(255, c * 1.0)) for c in skin)
        bottom = tuple(int(c * 0.80) for c in skin)
        r = er * 1.10
        steps = 12
        for i in range(steps):                           # vertical shading, lighter on top
            t = i / (steps - 1)
            col = tuple(int(top[k] + (bottom[k] - top[k]) * t) for k in range(3))
            y0 = ey - r + 2 * r * i / steps
            y1 = ey - r + 2 * r * (i + 1) / steps + 1
            band = Image.new("L", lid.size, 0)
            ImageDraw.Draw(band).ellipse(((ex - r) * ss, (ey - r) * ss, (ex + r) * ss, (ey + r) * ss), fill=255)
            clip = Image.new("L", lid.size, 0)
            ImageDraw.Draw(clip).rectangle((0, y0 * ss, lid.width, y1 * ss), fill=255)
            mask = Image.fromarray(np.minimum(np.asarray(band), np.asarray(clip)))
            lid.paste(col + (255,), (0, 0), mask)
        # the closed-eye slit: a thin dark line, gently curved, a little below the middle
        lw = max(1, int(round(er * 0.16 * ss)))
        dark = tuple(int(c * 0.30) for c in skin) + (235,)
        dr.arc(((ex - r * 0.82) * ss, (ey - r * 0.55) * ss, (ex + r * 0.82) * ss, (ey + r * 0.45) * ss),
               20, 160, fill=dark, width=lw)
    lid = lid.resize((w, h), Image.LANCZOS)
    la = np.minimum(np.asarray(lid.getchannel("A")), np.asarray(img.getchannel("A")))
    lid.putalpha(Image.fromarray(la.astype(np.uint8)))
    out.alpha_composite(lid)
    return out


# --------------------------------------------------------------------------- engine
@dataclass
class _Act:
    name: str
    start: float
    end: float
    data: dict = field(default_factory=dict)


class Bird:
    """Behaviour + rendering of the desktop parrot. Not thread-safe: use from one thread."""

    def __init__(self, size_px: int, rng: random.Random | None = None,
                 seed: int | None = None, assets: Path | None = None):
        self.size = int(size_px)
        self.rng = rng or random.Random(seed)
        art = _art(assets)
        self._art = art
        self.poses = art.poses
        self._canvas = art.canvas
        # anchor of the feet in output pixels (transform pivot for breathing / hops)
        fx, fy = self.manifest_feet = art.manifest.get("feet", (art.canvas / 2, art.canvas * 0.9))
        k = self.size / art.canvas
        self._feet = (fx * k, fy * k)
        # pre-scaled base images (premultiplied) for both directions
        self._var: dict[tuple, Image.Image] = {}
        self._work = min(art.canvas, max(self.size * 2, 64))   # resolution used for warps / eyelids
        self._src_work: dict[str, Image.Image] = {}
        for name, im in art.images.items():
            self.poses[name]["_canvas"] = art.canvas
            self._src_work[name] = im.resize((self._work, self._work), Image.LANCZOS)
        for name in self.poses:
            if name.endswith("_blink"):
                continue
            for d in ("right", "left"):
                self._variant(name, d, False, 0)

        # state
        self.state = "idle"
        self._pending_state: str | None = "idle"
        self._state_t0 = 0.0
        self.facing = "right"          # "left" | "right" | "toward"
        self._body_dir = "right"       # last left/right (for toward->side)
        self._turn: _Act | None = None
        self._pending_face: str | None = None
        self._now = None
        self._level = 0.0
        # micro-behaviour schedulers
        self._next_blink = None
        self._blinks: list = []        # (start, end) windows
        self._act: _Act | None = None
        self._next_act = None
        self._head = 0
        self._next_head = None
        self._next_preen = None
        self._mouth = False
        self._mouth_next = 0.0
        self._fluff = 0.0
        self._gaze_up = False
        self._voiced_at = -1e9
        # rendering
        self._key = None
        self._shown: Image.Image | None = None     # base image currently displayed (premultiplied)
        self._fade_from: Image.Image | None = None
        self._fade_t0 = 0.0
        self._fade_dur = 0.0
        self._last_frame_t = None
        self._wobble_phase = self.rng.random() * 10

    # ------------------------------------------------------------ public API
    def set_state(self, state: str) -> None:
        if state not in STATES:
            raise ValueError(f"unknown bird state {state!r}")
        if state != self.state or state in ("happy", "confused"):
            self._pending_state = state

    def beak_tip(self) -> tuple[float, float]:
        """Where the beak tip is in the current frame, as fractions of the frame (for drawing a carried bug)."""
        pose = getattr(self, "pose_now", "side")
        fx, fy = _beak_tips(self._art).get(pose) or _beak_tips(self._art).get("side", (0.68, 0.28))
        return (fx if self._body_dir == "right" else 1 - fx), fy

    def hold_still(self, now: float, seconds: float = 1.0) -> None:
        """No idle fidgeting (hops, stretches, turning round) for a while: something else is directing the bird."""
        if self._act is not None and self._act.name not in ("peck", "look_back", "tilt"):
            self._act = None
        self._next_act = max(self._next_act or 0.0, now + seconds)
        self._pending_face = None if self._pending_face == "toward" else self._pending_face

    def do(self, action: str, seconds: float, now: float) -> None:
        """Start an idle behaviour right away ("preen", "look_back", "fluff", "tilt", "stretch");
        the bird's own idle choices resume afterwards."""
        self._act = _Act(action, now, now + seconds)
        self._next_act = now + seconds + self._r(1.5, 3.0)

    def faces(self, direction: str) -> bool:
        """Is the bird facing that way now, with no turn under way or waiting?"""
        return self.facing == direction and self._turn is None and self._pending_face is None

    def face(self, direction: str) -> None:
        if direction not in DIRECTIONS:
            raise ValueError(f"unknown direction {direction!r}")
        if self._turn is not None and self._turn.data.get("to") == direction:
            return                                    # already turning that way
        if direction != self.facing and direction != self._pending_face:
            self._pending_face = direction

    def look_at(self, x: float, y: float, cx: float | None = None, cy: float | None = None) -> None:
        """Glance at a point given in the bird frame's pixel coordinates (may lie outside it).

        ``cx, cy`` is the bird's own position in the same coordinates (default:
        frame centre). Points roughly in front of the bird face "toward", others
        turn the bird left/right; points well above tilt the head up.
        """
        cx = self.size / 2 if cx is None else cx
        cy = self.size / 2 if cy is None else cy
        dx, dy = x - cx, y - cy
        if abs(dx) < self.size * 0.35:
            self.face("toward")
        else:
            self.face("right" if dx > 0 else "left")
        self._gaze_up = dy < -self.size * 0.8

    # ------------------------------------------------------------ rendering helpers
    def _variant(self, pose: str, d: str, blink: bool, head: int) -> Image.Image:
        key = (pose, d, blink, head)
        im = self._var.get(key)
        if im is None:
            if d == "left":
                im = self._variant(pose, "right", blink, head).transpose(Image.FLIP_LEFT_RIGHT)
                self._var[key] = im
                return im
            else:
                info = self.poses[pose]
                art_blink = blink and (pose + "_blink") in self.poses
                src = self._src_work[pose + "_blink" if art_blink else pose]
                if blink and not art_blink:
                    src = _eyelid(src, info)
                if head and info.get("head"):
                    src = _head_warp(src, info, HEAD_ANGLES[head])
                if src.size != (self.size, self.size):
                    src = src.resize((self.size, self.size), Image.LANCZOS)
            im = _premul(src)
            self._var[key] = im
        return im

    # ------------------------------------------------------------ scheduling
    def _r(self, a: float, b: float) -> float:
        return self.rng.uniform(a, b)

    def _enter_state(self, state: str, now: float) -> None:
        prev = self.state
        self.state = state
        self._state_t0 = now
        self._act = None
        self._head = 0
        self._mouth = False
        if state == "idle":
            self._next_act = now + self._r(1.5, 4.0)
            self._next_head = now + self._r(0.6, 2.0)
            if self._next_preen is None:
                self._next_preen = now + self._r(18, 35)
        elif state == "listening":
            self._next_act = now + self._r(1.0, 2.5)
            self._next_head = now + self._r(0.4, 1.2)
            self._head = 1
        elif state == "thinking":
            self._next_act = now + self._r(1.2, 2.2)
            self._next_head = now + self._r(0.8, 1.6)
            self._head = 2
        elif state == "talking":
            self._next_head = now + self._r(0.3, 0.9)
            self._mouth_next = now
        elif state == "happy":
            self._act = _Act("hop", now, now + 0.8, {"h": 0.16})
        elif state == "confused":
            self._act = _Act("shake", now, now + 0.55)
        elif state == "flying" and prev != "flying":
            self._act = _Act("takeoff", now, now + 0.14)
        if prev == "flying" and state != "flying":
            # touch-down: wings still half open, knees absorb the landing
            self._act = _Act("land", now, now + 0.38)
        if state != "paused" and self._next_blink is None:
            self._next_blink = now + self._r(0.5, 2.0)

    def _schedule_blink(self, now: float) -> None:
        if self.state == "listening":
            gap = self._r(1.2, 3.5)
        elif self.state == "flying":
            gap = self._r(3.0, 6.0)
        else:
            gap = self._r(2.0, 6.0)
        self._next_blink = now + gap

    def _update_blinks(self, now: float) -> bool:
        if self.state == "paused":
            return True
        if self._next_blink is None:
            self._schedule_blink(now)
        if now >= self._next_blink:
            dur = self._r(0.09, 0.15)
            self._blinks.append((self._next_blink, self._next_blink + dur))
            if self.rng.random() < 0.22:                        # double blink
                t2 = self._next_blink + dur + self._r(0.08, 0.14)
                self._blinks.append((t2, t2 + self._r(0.08, 0.12)))
            self._schedule_blink(max(now, self._blinks[-1][1]))
        self._blinks = [b for b in self._blinks if b[1] > now]
        return any(a <= now < b for a, b in self._blinks)

    def _idle_pick(self, now: float) -> None:
        """Choose the next idle micro-behaviour."""
        r = self.rng.random()
        if self._next_preen is not None and now >= self._next_preen:
            self._act = _Act("preen", now, now + self._r(1.2, 2.2))
            self._next_preen = now + self._r(20, 40)
        elif r < 0.20:
            self._act = _Act("tilt", now, now + self._r(1.0, 2.6))
        elif r < 0.37:
            self._act = _Act("look_back", now, now + self._r(0.9, 2.2))
        elif r < 0.50:
            # turn around (to the other side, or glance at the viewer)
            opts = ["left", "right", "toward"]
            opts.remove(self.facing)
            self._pending_face = self.rng.choice(opts) if self.facing != "toward" else self._body_dir
            self._act = None
        elif r < 0.62:
            self._act = _Act("shuffle", now, now + 0.45, {"dir": self.rng.choice((-1, 1))})
        elif r < 0.70:
            self._act = _Act("hop", now, now + 0.42, {"h": 0.06})
        elif r < 0.78:
            self._act = _Act("fluff", now, now + self._r(0.7, 1.2))
        elif r < 0.85:
            self._act = _Act("stretch", now, now + self._r(0.6, 1.0))
        else:
            self._act = None          # just sit there for a while
        self._next_act = now + self._r(2.5, 6.5) + (self._act.end - now if self._act else 0)

    def _update(self, now: float, level: float) -> None:
        if self._pending_state is not None:
            st, self._pending_state = self._pending_state, None
            self._enter_state(st, now)
        # facing changes pass through the 3/4 pose for a moment
        if self._turn is not None and now >= self._turn.end:      # finish a turn before starting another
            if self._turn.data.get("to"):
                self._set_facing(self._turn.data["to"])
            self._turn = None
        if self._pending_face is not None and (self._turn is None or now >= self._turn.end):
            new = self._pending_face
            self._pending_face = None
            if self.state == "flying" and new == "toward":
                new = self._body_dir
            if new != self.facing:
                via = self.facing in ("left", "right") and new in ("left", "right")
                self._turn = _Act("turn", now, now + (0.16 if via else 0.0), {"to": new})
                if not via:
                    self._set_facing(new)
        if self._turn is not None and now >= self._turn.end:
            if self._turn.data.get("to"):
                self._set_facing(self._turn.data["to"])
            self._turn = None

        self._level += (level - self._level) * (0.5 if level > self._level else 0.2)
        st = self.state
        if self._act is not None and now >= self._act.end:
            done = self._act.name
            self._act = None
            if st == "happy" and done == "hop":
                self._act = _Act("glow", now, now + 0.25)
            elif st == "happy" and done == "glow":
                self._enter_state("idle", now)
            elif st == "confused" and done == "shake":
                self._act = _Act("ponder", now, now + 0.7)
            elif st == "confused" and done == "ponder":
                self._enter_state("idle", now)
        st = self.state

        if st == "idle":
            if self._act is None and now >= self._next_act:
                self._idle_pick(now)
            if now >= self._next_head:
                self._head = self.rng.choice((-1, 0, 0, 1, 1)) if self._act is None else 0
                self._next_head = now + self._r(0.5, 2.8)
        elif st == "listening":
            if now >= self._next_head:
                self._head = 2 if self._gaze_up else self.rng.choice((0, 1, 1, 2, -1))
                self._next_head = now + self._r(0.6, 2.2)
            if self._act is None and now >= self._next_act:
                self._act = _Act("tilt", now, now + self._r(0.8, 1.8)) if self.facing != "toward" else None
                self._next_act = now + self._r(2.0, 4.5)
        elif st == "thinking":
            if now >= self._next_head:
                self._head = self.rng.choice((2, 2, 1, 0))
                self._next_head = now + self._r(1.0, 2.2)
            if self._act is None and now >= self._next_act:
                self._act = _Act(self.rng.choice(("look_back", "tilt")), now, now + self._r(1.0, 2.0))
                self._next_act = now + self._r(2.5, 4.5)
        elif st == "talking":
            if level - self._level > 0.22 and now - getattr(self, "_nod_at", -1e9) > 0.45:
                # an emphasised syllable: a quick nod (beak up), like a bird putting weight on a word
                self._nod_at = now
                self._head = 1 if self._head != 1 else 2
                self._next_head = now + self._r(0.18, 0.3)
            elif now >= self._next_head:
                self._head = self.rng.choice((-1, 0, 1, 1))
                self._next_head = now + self._r(0.35, 1.1)
            if level > 0.02:
                self._voiced_at = now
            if now - self._voiced_at < 0.6:
                thr = 0.10 if self._mouth else 0.18
                self._mouth = level > thr
            elif now >= self._mouth_next:
                # synthetic syllables: ~4.5 Hz with occasional pauses between words
                self._mouth = not self._mouth
                if self._mouth:
                    self._mouth_next = now + self._r(0.08, 0.16)
                else:
                    self._mouth_next = now + (self._r(0.25, 0.5) if self.rng.random() < 0.18 else self._r(0.07, 0.13))
        if st == "listening":
            self._fluff += (min(1.0, self._level * 1.6) - self._fluff) * 0.3
        elif not (self._act and self._act.name == "fluff"):
            self._fluff *= 0.85

    def _set_facing(self, d: str) -> None:
        self.facing = d
        if d in ("left", "right"):
            self._body_dir = d

    # ------------------------------------------------------------ pose selection
    def _choose(self, now: float) -> tuple[str, str, int, bool]:
        """(pose, direction, head index, mouth open)"""
        st, act = self.state, self._act
        d = self._body_dir
        head = self._head
        mouth = False
        if act is not None and act.name in ("takeoff", "land", "stretch"):
            return "happy", d, 0, False
        if st == "flying":
            cyc = ("fly_up", "fly_mid", "fly_down", "fly_mid") if "fly_mid" in self.poses else ("fly_up", "fly_down")
            k = int((now - self._state_t0) * FLAP_HZ * len(cyc)) % len(cyc)
            return cyc[k], d, 0, False
        if self._turn is not None and self._turn.end > now:
            return "toward", d, 0, False
        facing_toward = self.facing == "toward"
        pose = "toward" if facing_toward else "side"
        if st == "paused":
            return pose, d, -1, False
        if act is not None:
            n = act.name
            if n == "preen":
                return "preen", d, 0, False
            if n == "peck":                       # beak to the ground (art pose, or a head-down dip without it)
                return ("peck", d, 0, False) if "peck" in self.poses else ("side", d, -2, False)
            if n == "look_back":
                return "look_back", d, 0, False
            if n in ("tilt", "ponder"):
                return "toward", d, 1 if n == "ponder" else head, False
            if n in ("hop", "glow") and st == "happy":
                return "happy", d, 0, False
            if n == "shake":
                k = int((now - act.start) * 16) % 2
                return pose, d, (2 if k else -2) if not facing_toward else (1 if k else -1), False
        if st == "talking":
            mouth = self._mouth
        if facing_toward:
            head = max(-1, min(1, head))
        return pose, d, head, mouth

    # ------------------------------------------------------------ frame
    def frame(self, now: float, level: float = 0.0) -> Image.Image:
        self._update(now, max(0.0, min(1.0, float(level))))
        pose, d, head, mouth = self._choose(now)
        if mouth:
            pose = {"side": "side_talk", "toward": "toward_talk"}.get(pose, pose)
            if pose not in self.poses:
                pose = pose.replace("_talk", "")
        if pose not in self.poses:
            pose = "side"
        self.pose_now = pose
        blink = self._update_blinks(now) and (bool(self.poses[pose].get("eye")) or (pose + "_blink") in self.poses)
        if self.state == "flying":
            blink = False
        key = (pose, d, blink, head)
        target = self._variant(*key)
        if key != self._key:
            if self._key is not None and self._shown is not None:
                old = self._key
                if old[0] != pose or old[1] != d:
                    dur = 0.0 if self.state == "flying" and old[0].startswith("fly") and pose.startswith("fly") else FADE_POSE
                    if "peck" in (old[0], pose):
                        dur = 0.04                                   # a peck is a quick strike
                    if {old[0], pose} <= {"side", "side_talk", "toward", "toward_talk"} and old[1] == d \
                            and old[0].split("_")[0] == pose.split("_")[0]:
                        dur = FADE_BEAK
                elif old[3] != head:
                    dur = FADE_HEAD
                else:
                    dur = FADE_BLINK
                self._fade_from = self._shown
                self._fade_t0 = now
                self._fade_dur = dur
            self._key = key
        if self._fade_from is not None and self._fade_dur > 0 and now - self._fade_t0 < self._fade_dur:
            t = (now - self._fade_t0) / self._fade_dur
            t = t * t * (3 - 2 * t)
            base = Image.blend(self._fade_from, target, t)
        else:
            self._fade_from = None
            base = target
        self._shown = base
        return self._transform(base, now)

    def _transform(self, base: Image.Image, now: float) -> Image.Image:
        """Breathing, hops, sway and fluff as one affine transform about the feet."""
        st, act = self.state, self._act
        t = now - self._state_t0
        ph = now + self._wobble_phase
        size = self.size
        fx, fy = self._feet
        # breathing (slow & deep when asleep)
        if st == "paused":
            sy = 1.0 + 0.018 * math.sin(ph * 2 * math.pi * 0.28)
        else:
            rate = 0.75 + (0.5 if st in ("talking", "listening") else 0.0)
            sy = 1.0 + 0.011 * math.sin(ph * 2 * math.pi * rate) + 0.004 * math.sin(ph * 5.3)
        sx = 1.0 + 0.4 * (sy - 1.0)
        fluff = self._fluff
        if act is not None and act.name == "fluff":
            u = (now - act.start) / max(1e-3, act.end - act.start)
            fluff = max(fluff, math.sin(math.pi * min(1.0, u)) ** 0.6)
        sx += 0.045 * fluff
        sy += 0.025 * fluff
        dx = dy = 0.0
        rot = 0.0
        if st == "flying":
            phase = t * FLAP_HZ * 2 * math.pi
            dy = -0.03 * size * math.sin(phase) - 0.02 * size * math.sin(t * 1.3)
            rot = 3.0 * math.sin(t * 1.7)
            sx = sy = 1.0
        else:
            # gentle weight shift
            rot = 1.2 * math.sin(ph * 0.9) + 0.6 * math.sin(ph * 2.3 + 1)
            if st == "paused":
                rot = 0.8 * math.sin(ph * 0.5)
                dy = 0.01 * size
        if act is not None:
            u = (now - act.start) / max(1e-3, act.end - act.start)
            u = min(max(u, 0.0), 1.0)
            if act.name == "hop":
                h = act.data.get("h", 0.08)
                dy -= h * size * 4 * u * (1 - u)
                squash = math.exp(-((u - 0.0) ** 2) / 0.004) + math.exp(-((u - 1.0) ** 2) / 0.004)
                sy *= 1 - 0.06 * squash
                sx *= 1 + 0.04 * squash
            elif act.name in ("land", "takeoff"):
                k = math.sin(math.pi * u)
                sy *= 1 - 0.07 * k
                sx *= 1 + 0.05 * k
                if act.name == "land":
                    dy -= 0.05 * size * (1 - u) ** 2
            elif act.name == "stretch":
                sy *= 1 + 0.03 * math.sin(math.pi * u)
            elif act.name == "shuffle":
                step = act.data.get("dir", 1) * (-1 if self._body_dir == "left" else 1)
                dx += step * 0.03 * size * math.sin(math.pi * u)
                dy -= 0.018 * size * abs(math.sin(2 * math.pi * u))
                rot += step * 3.0 * math.sin(2 * math.pi * u)
        if st == "talking":
            dy -= 0.012 * size * (self._level if self._level > 0.02 else (0.6 if self._mouth else 0.0))
        if st == "paused":
            sx += 0.035
            sy += 0.01
        if self._body_dir == "left":
            rot = -rot
        if abs(sx - 1) < 1e-4 and abs(sy - 1) < 1e-4 and abs(rot) < 0.05 and abs(dx) < 0.05 and abs(dy) < 0.05:
            return _unpremul(base)
        # inverse affine (output -> input) about the feet: p_in = R^-1 S^-1 (p_out - f - d) + f
        th = math.radians(rot)
        c, s_ = math.cos(th), math.sin(th)
        # forward M = R * S ; inverse = S^-1 * R^-1
        a = c / sx
        b = s_ / sx
        d_ = -s_ / sy
        e = c / sy
        ox, oy = fx + dx, fy + dy
        cc = fx - (a * ox + b * oy)
        ff = fy - (d_ * ox + e * oy)
        out = base.transform((size, size), Image.AFFINE, (a, b, cc, d_, e, ff), resample=Image.BILINEAR)
        return _unpremul(out)
