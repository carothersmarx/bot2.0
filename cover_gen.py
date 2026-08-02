from __future__ import annotations

from dataclasses import dataclass
import io
from pathlib import Path
from typing import NamedTuple

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

Image.MAX_IMAGE_PIXELS = None  # our own large-but-trusted template assets

ASSETS_DIR = Path(__file__).parent / "assets"
FONT_PATH = ASSETS_DIR / "fonts" / "Sen-Bold.ttf"


LEFT_FRAC = 0.043
RIGHT_FRAC = 1.0 - LEFT_FRAC
TOP_FRAC = 0.705
BOTTOM_FRAC = 0.900

TEXT_COLOR = (255, 255, 255, 255)
LINE_SPACING = 1.08  # multiplier on font size
MAX_FONT_FRAC = (
    0.24  # size used for short titles, as a fraction of box height
)
MIN_FONT_FRAC = (
    0.095  # smallest we'll shrink to before ellipsizing - stays IG-readable
)
MAX_LINES = (
    4  # cap wrapped lines; beyond this we ellipsize instead of shrinking further
)
FONT_SCALE_MIN = 0.5
FONT_SCALE_MAX = 1.5

BLUR_RADIUS_FRAC = 0.02  # of canvas width, for the "contain" mode backdrop
CONTAIN_DIM_FACTOR = 0.55  # how much to darken the blurred backdrop

MAX_PHOTO_DIM = 3000  # downscale huge phone/camera photos before any processing
OUTPUT_MAX_DIM = 2000  # final upload is capped to this on the longest side
PNG_COMPRESS_LEVEL = 3


CATEGORIES = {
    "teknologi": {"label": "Teknologi", "file": "teknologi.png"},
    "gaming": {"label": "Gaming", "file": "gaming.png"},
    "kreasi": {"label": "Kreasi", "file": "kreasi.png"},
    "media": {"label": "Media", "file": "media.png"},
    "otomotif": {"label": "Otomotif", "file": "otomotif.png"},
    "pop_kultur": {"label": "Pop Kultur", "file": "pop_kultur.png"},
}


class Box(NamedTuple):
  left: int
  top: int
  right: int
  bottom: int

  @property
  def width(self) -> int:
    return self.right - self.left

  @property
  def height(self) -> int:
    return self.bottom - self.top


@dataclass
class RenderOptions:
  category: str
  title: str
  photo_bytes: bytes | None = None
  preserve_aspect: bool = (
      False  # False = cover/crop-to-fill, True = contain + blur backdrop
  )
  image_offset_x: float = (
      0.0  # -1..1, pan the crop window horizontally (cover mode only)
  )
  image_offset_y: float = (
      0.0  # -1..1, pan the crop window vertically (cover mode only)
  )
  font_scale: float = 1.0  # manual multiplier on top of the auto-fit size
  text_offset_x: int = 0  # px, at the template's working resolution
  text_offset_y: int = 0  # px, at the template's working resolution


class UnknownCategoryError(ValueError):
  pass


def _template_path(category: str) -> Path:
  if category not in CATEGORIES:
    raise UnknownCategoryError(
        f"Unknown category '{category}'. Valid: {', '.join(CATEGORIES)}"
    )
  return ASSETS_DIR / "templates" / CATEGORIES[category]["file"]


_TEMPLATE_CACHE: dict[str, Image.Image] = {}


def _load_template(category: str) -> Image.Image:
  cached = _TEMPLATE_CACHE.get(category)
  if cached is None:
    cached = Image.open(_template_path(category)).convert("RGBA")
    cached.load()
    _TEMPLATE_CACHE[category] = cached
  return cached.copy()


def preload_templates() -> None:
  for category in CATEGORIES:
    _load_template(category)


def canvas_size(category: str) -> tuple[int, int]:
  if category not in _TEMPLATE_CACHE:
    _load_template(category)
  return _TEMPLATE_CACHE[category].size


def _text_box(size: tuple[int, int]) -> Box:
  w, h = size
  return Box(
      left=round(LEFT_FRAC * w),
      top=round(TOP_FRAC * h),
      right=round(RIGHT_FRAC * w),
      bottom=round(BOTTOM_FRAC * h),
  )


# Photo background


def _cover_fit(
    photo: Image.Image, size: tuple[int, int], offset_x: float, offset_y: float
) -> Image.Image:
  target_w, target_h = size
  target_ratio = target_w / target_h
  pw, ph = photo.size
  photo_ratio = pw / ph

  if photo_ratio > target_ratio:
    new_w = round(ph * target_ratio)
    max_shift = (pw - new_w) / 2
    cx = pw / 2 - offset_x * max_shift
    left = round(cx - new_w / 2)
    left = max(0, min(left, pw - new_w))
    box = (left, 0, left + new_w, ph)
  else:
    new_h = round(pw / target_ratio)
    max_shift = (ph - new_h) / 2
    cy = ph / 2 - offset_y * max_shift
    top = round(cy - new_h / 2)
    top = max(0, min(top, ph - new_h))
    box = (0, top, pw, top + new_h)

  cropped = photo.crop(box)
  return cropped.resize(size, Image.LANCZOS)


def _contain_fit(photo: Image.Image, size: tuple[int, int]) -> Image.Image:
  target_w, target_h = size

  backdrop = _cover_fit(photo, size, 0.0, 0.0)
  blur_radius = max(1, round(BLUR_RADIUS_FRAC * target_w))
  backdrop = backdrop.filter(ImageFilter.GaussianBlur(blur_radius))
  dark = Image.new("RGB", size, (0, 0, 0))
  backdrop = Image.blend(backdrop, dark, 1 - CONTAIN_DIM_FACTOR)

  fitted = ImageOps.contain(photo, size, Image.LANCZOS)
  paste_x = (target_w - fitted.width) // 2
  paste_y = (target_h - fitted.height) // 2
  backdrop.paste(fitted, (paste_x, paste_y))
  return backdrop


def _build_background(opts: RenderOptions, size: tuple[int, int]) -> Image.Image:
  if not opts.photo_bytes:
    return Image.new("RGB", size, (10, 10, 10))

  # Open image and immediately call .load() so pixel data is fully read into RAM
  photo = Image.open(io.BytesIO(opts.photo_bytes))
  photo.load()
  photo = ImageOps.exif_transpose(photo).convert("RGB")

  if max(photo.size) > MAX_PHOTO_DIM:
    ratio = MAX_PHOTO_DIM / max(photo.size)
    photo = photo.resize(
        (round(photo.width * ratio), round(photo.height * ratio)),
        Image.LANCZOS,
    )

  if opts.preserve_aspect:
    return _contain_fit(photo, size)
  return _cover_fit(photo, size, opts.image_offset_x, opts.image_offset_y)


# Text fitting


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
) -> list[str]:
  words = text.split()
  if not words:
    return []

  lines: list[str] = []
  current = words[0]

  def width_of(s: str) -> int:
    return draw.textbbox((0, 0), s, font=font)[2]

  def split_long_word(word: str) -> list[str]:
    pieces: list[str] = []
    chunk = ""
    for ch in word:
      if width_of(chunk + ch) <= max_width or not chunk:
        chunk += ch
      else:
        pieces.append(chunk)
        chunk = ch
    if chunk:
      pieces.append(chunk)
    return pieces

  if width_of(current) > max_width:
    pieces = split_long_word(current)
    lines.extend(pieces[:-1])
    current = pieces[-1]

  for word in words[1:]:
    candidate = f"{current} {word}"
    if width_of(candidate) <= max_width:
      current = candidate
      continue

    lines.append(current)
    if width_of(word) > max_width:
      pieces = split_long_word(word)
      lines.extend(pieces[:-1])
      current = pieces[-1]
    else:
      current = word

  lines.append(current)
  return lines


_BASE_FONT: ImageFont.FreeTypeFont | None = None


def _base_font() -> ImageFont.FreeTypeFont:
  global _BASE_FONT
  if _BASE_FONT is None:
    _BASE_FONT = ImageFont.truetype(str(FONT_PATH), 100)
  return _BASE_FONT


def _fits(
    draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, box: Box
) -> tuple[bool, list[str]]:
  lines = _wrap_text(draw, text, font, box.width)
  line_h = int(font.size * LINE_SPACING)
  total_h = line_h * len(lines)
  return (len(lines) <= MAX_LINES and total_h <= box.height), lines


def _fit_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    box: Box,
    font_scale: float,
) -> tuple[list[str], ImageFont.FreeTypeFont, bool]:
  max_font_px = max(1, round(MAX_FONT_FRAC * box.height * font_scale))
  min_font_px = max(1, round(MIN_FONT_FRAC * box.height * font_scale))
  min_font_px = min(min_font_px, max_font_px)

  base = _base_font()
  best: tuple[list[str], ImageFont.FreeTypeFont] | None = None

  lo, hi = min_font_px, max_font_px
  while lo <= hi:
    mid = (lo + hi) // 2
    font = base.font_variant(size=mid)
    ok, lines = _fits(draw, text, font, box)
    if ok:
      best = (lines, font)
      lo = mid + 1
    else:
      hi = mid - 1

  if best is not None:
    return best[0], best[1], False

  font = base.font_variant(size=min_font_px)
  line_h = int(min_font_px * LINE_SPACING)
  max_lines = min(MAX_LINES, max(1, box.height // line_h))

  lines = _wrap_text(draw, text, font, box.width)
  truncated = len(lines) > max_lines
  lines = lines[:max_lines]

  if truncated and lines:
    last = lines[-1]

    def width_of(s: str) -> int:
      return draw.textbbox((0, 0), s, font=font)[2]

    while last and width_of(last + "...") > box.width:
      last = last[:-1].rstrip()
    lines[-1] = (last + "...") if last else "..."

  return lines, font, truncated


# Public entry points


def render_cover(opts: RenderOptions) -> Image.Image:
  template = _load_template(opts.category)
  size = template.size

  background = _build_background(opts, size).convert("RGBA")
  canvas = Image.alpha_composite(background, template)

  box = _text_box(size)
  draw = ImageDraw.Draw(canvas)
  font_scale = max(FONT_SCALE_MIN, min(FONT_SCALE_MAX, opts.font_scale))
  lines, font, _truncated = _fit_text(draw, opts.title, box, font_scale)

  line_h = int(font.size * LINE_SPACING)
  total_h = line_h * len(lines)

  start_y = box.top + (box.height - total_h) // 2 + opts.text_offset_y

  y = start_y
  for line in lines:
    x = box.left + opts.text_offset_x
    draw.text((x, y), line, font=font, fill=TEXT_COLOR)
    y += line_h

  return canvas.convert("RGB")


def render_cover_bytes(opts: RenderOptions) -> bytes:
  img = render_cover(opts)
  buf = io.BytesIO()
  if max(img.size) > OUTPUT_MAX_DIM:
    ratio = OUTPUT_MAX_DIM / max(img.size)
    img = img.resize(
        (round(img.width * ratio), round(img.height * ratio)), Image.LANCZOS
    )
  img.save(buf, format="PNG", optimize=False, compress_level=PNG_COMPRESS_LEVEL)
  return buf.getvalue()