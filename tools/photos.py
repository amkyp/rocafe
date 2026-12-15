"""The photo preparation script: makes the menu's photo files and data/photos.js.

    python tools/photos.py FOLDER_OF_ORIGINALS

Each original named in ORIGINALS and present in the folder is made into
  img/NAME-{160,320}.{avif,webp}           the list photo, cut close to the item
  img/NAME-whole-32.webp                   a tiny whole copy, shown while the card's photo loads
  img/lg/NAME-{480,720,1080}.{avif,webp}   the item card's photo
Then every photo still without a 320 px list photo gets one from its card photo, and
data/photos.js is written from the files on disk. Originals are not kept in the repository.

Phones keep a photo for good once fetched (sw.js), so a changed picture takes a new NAME.

Needs Pillow (with AVIF) and numpy.
"""
import json
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
IMG = ROOT / "img"
LARGE = IMG / "lg"

LIST_WIDTHS = (160, 320)  # a 104 px list photo needs 312 px on a 3x screen
CARD_WIDTHS = (480, 720, 1080)
FORMATS = {"avif": {"quality": 63, "speed": 4}, "webp": {"quality": 80, "method": 6}}

# original file name -> NAME, the close cut (left, top, side) and, for an original that is not
# square, the card's cut; all in the original's pixels
ORIGINALS = {
    "هات-لوتوس.jpeg": ("ro-hot-lotus-1", (200, 960, 1110), (0, 500, 1792)),
    "اسپرسو.jpeg": ("ro-espresso-1", (390, 800, 1090), None),
    "کیک-شکلاتی.jpeg": ("ro-chocolate-cake-1", (630, 700, 1140), None),
    "کیک-سیب.jpeg": ("ro-apple-cake-1", (690, 770, 1120), None),
    "دمنوش-اپل-پارادایس.jpeg": ("ro-apple-paradise-2", (210, 60, 1670), None),
    "اسموتی-انبه.jpeg": ("ro-mango-smoothie-1", (560, 390, 1190), None),
    "شیر-چای-عسل-زعفران.jpeg": ("ro-saffron-honey-milk-tea-1", (420, 760, 1060), None),
    "قهوه-ترک.jpeg": ("ro-turkish-coffee-1", (370, 740, 1100), None),
    "آیس-کارامل-ماکیاتو.jpeg": ("ro-iced-caramel-1", (300, 270, 1320), None),
    "شیک-وانیل.jpeg": ("ro-vanilla-shake-1", (440, 270, 1320), None),
    "شیک-توت-فرنگی.jpeg": ("ro-strawberry-shake-1", (440, 270, 1320), None),
    "شیک-بلوبری-مارشمالو.jpeg": ("ro-blueberry-marshmallow-shake-1", (440, 270, 1320), None),
    "شیک-انبه.jpeg": ("ro-mango-shake-1", (440, 270, 1320), None),
    "شیک-پسته.jpeg": ("ro-pistachio-shake-1", (440, 270, 1320), None),
    "چای-کمر-باریک.jpeg": ("ro-persian-tea-glass-1", (320, 460, 1200), None),
    "هات-پسته.jpeg": ("ro-hot-pistachio-1", (310, 660, 1100), None),
}


def cut(image, box):
    left, top, side = box
    assert left >= 0 and top >= 0, box
    assert left + side <= image.width and top + side <= image.height, (box, image.size)
    return image.crop((left, top, left + side, top + side))


def save(image, folder, stem, width):
    small = image.resize((width, width), Image.Resampling.LANCZOS)
    for suffix, options in FORMATS.items():
        small.save(folder / f"{stem}-{width}.{suffix}", **options)


def prepare(path, name, close, card):
    image = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    whole = cut(image, card) if card else image
    assert whole.width == whole.height, f"{path.name} is not square and has no card cut"
    for width in LIST_WIDTHS:
        save(cut(image, close), IMG, name, width)
    for width in CARD_WIDTHS:
        save(whole, LARGE, name, width)
    whole.resize((32, 32), Image.Resampling.LANCZOS).save(
        IMG / f"{name}-whole-32.webp", quality=50, method=6
    )


def grey(image, width):
    return np.asarray(image.convert("L").resize((width, width), Image.Resampling.BOX), np.float32)


def find_cut(card, thumb):
    """Where in the card photo a close list photo was cut from: (left, top, side, error)."""
    probe = 40
    want = grey(thumb, probe)

    def best_at(side):
        size = round(card.width * probe / side)
        windows = np.lib.stride_tricks.sliding_window_view(grey(card, size), (probe, probe))
        error = np.abs(windows - want).mean(axis=(2, 3))
        y, x = np.unravel_index(error.argmin(), error.shape)
        scale = card.width / size
        return float(error[y, x]), round(x * scale), round(y * scale), round(side)

    coarse = min(best_at(side) for side in range(card.width // 4, card.width + 1, 12))
    near = range(coarse[3] - 12, min(coarse[3] + 12, card.width) + 1, 2)
    error, left, top, side = min(best_at(s) for s in near)
    side = min(side, card.width - left, card.height - top)
    return left, top, side, error


def fill_list_widths():
    """A 320 px list photo for the photos whose originals are not here."""
    for small in sorted(IMG.glob("*-160.webp")):
        name = small.name.removesuffix("-160.webp")
        if (IMG / f"{name}-320.webp").exists():
            continue
        widths = sorted(int(p.stem.rsplit("-", 1)[1]) for p in LARGE.glob(f"{name}-*.webp"))
        card = Image.open(LARGE / f"{name}-{widths[-1]}.webp").convert("RGB")
        if (IMG / f"{name}-whole-32.webp").exists():  # the list photo is a closer cut
            left, top, side, error = find_cut(card, Image.open(small))
            # mean grey-level difference: right cuts measure under 11, checked by eye
            assert error < 12,f"{name}: close cut not found (error {error:.1f})"
            print(f"{name}: cut {side} at {left},{top}, error {error:.1f}")
            card = cut(card, (left, top, side))
        save(card, IMG, name, 320)


def write_data():
    widths = {}
    for path in LARGE.glob("*.webp"):
        name, width = re.fullmatch(r"(.+)-(\d+)", path.stem).groups()
        widths.setdefault(name, []).append(int(width))
    for name in widths:
        for width in LIST_WIDTHS:
            for suffix in FORMATS:
                assert (IMG / f"{name}-{width}.{suffix}").exists(), (name, width, suffix)
    closer = sorted(p.name.removesuffix("-whole-32.webp") for p in IMG.glob("*-whole-32.webp"))
    cards = ",\n".join(f"  {json.dumps(n)}: {sorted(widths[n])}" for n in sorted(widths))
    text = f"""/* Made by the photo preparation script (tools/photos.py): do not edit by hand.
   Every photo is square, in these widths (px), as .avif and .webp: list photos all the same,
   card photos per photo. CLOSER: the photos whose list photo is cut closer to the item than
   its card photo. */
export const THUMB_WIDTHS = {list(LIST_WIDTHS)};
export const CLOSER = new Set({json.dumps(closer)});
export const CARD_WIDTHS = {{
{cards}
}};
"""
    (ROOT / "data" / "photos.js").write_text(text, encoding="utf-8", newline="\n")


def main():
    if len(sys.argv) > 1:
        folder = Path(sys.argv[1])
        found = [original for original in ORIGINALS if (folder / original).exists()]
        assert found, f"no known original in {folder}"
        for original in found:
            prepare(folder / original, *ORIGINALS[original])
        print(f"prepared {len(found)} of {len(ORIGINALS)} originals")
    fill_list_widths()
    write_data()


if __name__ == "__main__":
    main()
