"""Import a new set of parrot pose images (transparent PNGs) into src/parrot/assets/poses.

    python scripts/import_poses.py <folder>            # files named side.png, toward.png, fly_up.png, ...

For every pose that has a new image:
  * the new bird is aligned to the old pose's framing (same height, feet / body centre on the same spot), so
    the animation engine's positions stay valid
  * the eyes are found again in the new art (darkest round blob near the old eye) and the head / neck markers
    move with them; blink frames are dropped (the engine draws eyelids itself, perfectly in register)
  * the canvas becomes 1024 px for Retina sharpness

The previous art is kept in art/poses_v1 (in the repo, not shipped) the first time this runs.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
POSES = ROOT / "src" / "parrot" / "assets" / "poses"
BACKUP = ROOT / "art" / "poses_v1"            # kept in the repo, not shipped in the app
CANVAS = 1024
FLIGHT = ("fly_up", "fly_mid", "fly_down")


def alpha_bbox(im: Image.Image, thr: int = 24):
    return im.getchannel("A").point(lambda v: 255 if v > thr else 0).getbbox()


def find_eye(im: Image.Image, x: float, y: float, r: float) -> tuple[float, float, float] | None:
    """Darkest round blob within ~3 eye-radii of (x, y): returns its centre and radius."""
    a = np.asarray(im.convert("RGBA")).astype(np.float32)
    h, w = a.shape[:2]
    win = int(max(8, r * 3.2))
    x0, x1 = max(0, int(x - win)), min(w, int(x + win))
    y0, y1 = max(0, int(y - win)), min(h, int(y + win))
    sub = a[y0:y1, x0:x1]
    lum = 0.3 * sub[..., 0] + 0.59 * sub[..., 1] + 0.11 * sub[..., 2]
    dark = (lum < 55) & (sub[..., 3] > 200)
    if dark.sum() < 4:
        return None
    # largest connected dark blob
    from collections import deque
    seen = np.zeros_like(dark)
    best = None
    for sy, sx in zip(*np.nonzero(dark)):
        if seen[sy, sx]:
            continue
        q, pts = deque([(sy, sx)]), []
        seen[sy, sx] = True
        while q:
            cy, cx = q.popleft()
            pts.append((cy, cx))
            for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                if 0 <= ny < dark.shape[0] and 0 <= nx < dark.shape[1] and dark[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    q.append((ny, nx))
        if best is None or len(pts) > len(best):
            best = pts
    ys, xs = np.array([p[0] for p in best]), np.array([p[1] for p in best])
    ex, ey = float(xs.mean() + x0), float(ys.mean() + y0)
    er = float(max(np.ptp(xs), np.ptp(ys)) / 2 + 1)
    if abs(ex - x) > r * 3 or abs(ey - y) > r * 3:
        return None
    return ex, ey, max(er, r * 0.6)


EXTRA = {"peck": "side"}     # new poses with no original: aligned exactly like the pose they were edited from


def place(new: Image.Image, params: tuple) -> Image.Image:
    """Apply an alignment (crop box, scale, x, y) found for another pose to an image of the same canvas."""
    nb, scale, x, y = params
    full = new.resize((max(1, round(new.width * scale)), max(1, round(new.height * scale))), Image.LANCZOS)
    out = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    out.alpha_composite(full, (round(x - nb[0] * scale), round(y - nb[1] * scale)))
    return out


def align(new: Image.Image, old: Image.Image, flight: bool, params_out: dict | None = None,
          key: str = "") -> Image.Image:
    """Scale/translate `new` onto a CANVAS so its bird matches the old bird's height and anchor."""
    ob = alpha_bbox(old)                     # in old canvas coordinates
    k_old = CANVAS / old.width
    ob = [v * k_old for v in ob]
    nb = alpha_bbox(new)
    bird = new.crop(nb)
    scale = (ob[3] - ob[1]) / bird.height
    bird = bird.resize((max(1, round(bird.width * scale)), max(1, round(bird.height * scale))), Image.LANCZOS)
    out = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    if flight:                               # flight: centre on the old body centre
        x = (ob[0] + ob[2]) / 2 - bird.width / 2
        y = (ob[1] + ob[3]) / 2 - bird.height / 2
    else:                                    # perched: same bottom (feet) and same horizontal centre
        x = (ob[0] + ob[2]) / 2 - bird.width / 2
        y = ob[3] - bird.height
    out.alpha_composite(bird, (round(x), round(y)))
    if params_out is not None:
        params_out[key] = (nb, scale, x, y)
    return out


def main(folder: str):
    src = Path(folder).expanduser()
    meta = json.loads((POSES / "poses.json").read_text())
    old_canvas = meta["canvas"]
    k = CANVAS / old_canvas
    if not BACKUP.exists():
        shutil.copytree(POSES, BACKUP)
        print("kept the previous art in", BACKUP)
    old_dir = BACKUP
    new_poses = {}
    params: dict = {}
    for name, info in meta["poses"].items():
        if name in EXTRA:
            continue
        info = json.loads(json.dumps(info))
        # scale every coordinate to the new canvas
        for key in ("head", "neck", "eye"):
            if key in info:
                info[key] = [v * k for v in info[key]]
        if "eyes" in info:
            info["eyes"] = [[v * k for v in e] for e in info["eyes"]]
        f = src / f"{name}.png"
        if name.endswith("_blink"):
            continue                          # eyelids are drawn by the engine
        old_img = Image.open(old_dir / info["file"]).convert("RGBA")
        if f.exists():
            img = align(Image.open(f).convert("RGBA"), old_img, name in FLIGHT, params, name)
            # find the eyes again, move head / neck by the same amount
            if info.get("eyes"):
                found = []
                for ex, ey, er in info["eyes"]:
                    hit = find_eye(img, ex, ey, er)
                    found.append(list(hit) if hit else [ex, ey, er])
                dx = float(np.mean([a[0] - b[0] for a, b in zip(found, info["eyes"])]))
                dy = float(np.mean([a[1] - b[1] for a, b in zip(found, info["eyes"])]))
                info["eyes"] = found
                info["eye"] = found[0]
                if "head" in info:
                    info["head"] = [info["head"][0] + dx, info["head"][1] + dy, info["head"][2]]
                if "neck" in info:
                    info["neck"] = [info["neck"][0] + dx * 0.5, info["neck"][1] + dy * 0.5]
            print(f"{name:10s} new art")
        else:
            img = old_img.resize((CANVAS, CANVAS), Image.LANCZOS)
            print(f"{name:10s} kept (no new image)")
        img.save(POSES / info["file"])
        new_poses[name] = info
    for name, base in EXTRA.items():
        f = src / f"{name}.png"
        if f.exists() and base in params:
            place(Image.open(f).convert("RGBA"), params[base]).save(POSES / f"{name}.png")
            new_poses[name] = {"file": f"{name}.png", "kind": "perched", "base": base}
            print(f"{name:10s} new art (aligned like {base})")
        elif name in meta["poses"]:
            new_poses[name] = meta["poses"][name]
    for name in list(meta["poses"]):
        if name.endswith("_blink"):
            (POSES / meta["poses"][name]["file"]).unlink(missing_ok=True)
    meta["poses"] = new_poses
    meta["canvas"] = CANVAS
    meta["feet"] = [v * k for v in meta["feet"]]
    (POSES / "poses.json").write_text(json.dumps(meta, indent=1))
    print("done:", len(new_poses), "poses")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "~/Downloads/parrot-poses")
