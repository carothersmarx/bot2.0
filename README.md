# Media Formasi Cover Generator (Discord bot)

Generates article covers from the team's category templates with an
auto-fitting headline - the title always shrinks (and, as a last resort,
gets ellipsized) to stay inside the safe text box, never overflowing.

## Setup

```bash
pip install -r requirements.txt
export DISCORD_BOT_TOKEN=your-bot-token-here
python bot.py
```

The bot needs the `applications.commands` and `bot` scopes and no
privileged intents (it only uses slash commands + buttons).

## Usage

```
/cover title:<your headline> category:<pick one> [photo] [fit]
```

- `photo` (optional) - attach an image to use as the background
- `fit` (optional, only matters with a photo) - "Crop to fill frame" (default)
  or "Keep full photo (blurred padding)"

This posts the rendered cover along with a control panel:

- **A− / A+** - shrink/grow the title font (still re-checked against the
  box on every press, so it can't be pushed into overflowing)
- **Text ⬅➡⬆⬇** - nudge the title block
- **Photo ⬅➡⬆⬇** - pan the crop window (crop-to-fill mode only; disabled
  if no photo was attached)
- **Fit: Crop to fill / Fit: Blur padding** - toggle the fit mode live
- **Reset** - back to the auto-fit default, centered photo
- **Done** - locks the panel

## Categories

| Choice      | Template file            |
|-------------|---------------------------|
| Teknologi   | `assets/templates/teknologi.png` |
| Gaming      | `assets/templates/gaming.png`    |
| Kreasi      | `assets/templates/kreasi.png`    |
| Media       | `assets/templates/media.png`     |
| Otomotif    | `assets/templates/otomotif.png`  |
| Pop Kultur  | `assets/templates/pop_kultur.png`|

## Font

Headline text is set in **Sen Bold** (`assets/fonts/Sen-Bold.ttf`), white,
left-aligned.

## Text box

Defined in `cover_gen.py` as `LEFT_FRAC` / `TOP_FRAC` / `RIGHT_FRAC` /
`BOTTOM_FRAC`. Top/bottom come straight from the measured boundary
(550,11040)-(1182,13992) on the original 12111x15699 canvas. The right
edge was mirrored from the left edge instead of using `1182` verbatim,
since that value only spans ~5% of the canvas width - too narrow for a
real headline and inconsistent with the wider box sketched out earlier.
**If the box looks off in testing, this is the one place to fix it** -
adjust `_LEFT_PX`/`_TOP_PX`/`_RIGHT_PX`/`_BOTTOM_PX` (or replace the
mirroring with the real right edge) and every render picks it up
immediately.

## Photos

Supported using the transparent (RGBA) template exports in
`assets/templates/*.png`. Two fit modes:

- **Crop to fill** (default) - the photo is cropped to exactly fill the
  frame; `image_offset_x` / `image_offset_y` (or the Photo ⬅➡⬆⬇ buttons)
  pan which part of the photo stays in frame.
- **Keep full photo (blurred padding)** - the whole photo is shown
  uncropped, letterboxed with a blurred/darkened copy of itself instead of
  hard bars.

With no photo attached, the background is plain black and only the
template + title render.

Template working copies are downscaled to 2400px wide (from the ~11700px
originals) for speed/memory - same aspect ratio, so nothing else needed to
change. If you ever swap in new template exports, keep them RGBA with the
photo area transparent and the same aspect ratio, and everything else
keeps working as-is.

## Dynamic font sizing

`_fit_text()` in `cover_gen.py` searches font sizes from `MAX_FONT_FRAC`
(24% of the text box's height) down to `MIN_FONT_FRAC` (9.5%), and picks
the **largest** size whose wrapped title both fits the box height and
stays within `MAX_LINES` (4). In practice that means:

- Short titles ("Rilis Baru") land on 1 line and get the full, big
  `MAX_FONT_FRAC` size.
- Most real headlines (2-3 lines) *also* get the full size - they only
  shrink if they'd otherwise spill past 4 lines or past the box height.
- Only unusually long titles shrink further, and only as much as needed to
  fit 4 lines - not all the way down to a tiny floor.

If a title is so long it still can't fit in `MAX_LINES` even at
`MIN_FONT_FRAC`, the last visible line gets ellipsized as a last resort -
the title can never overflow the box. The manual A−/A+ buttons apply on
top of this as a multiplier (`font_scale`, 0.5x-1.5x) and are re-validated
against the box on every press.

Tuning knobs if it still needs adjusting: raise `MAX_FONT_FRAC` for even
bigger headlines, raise `MIN_FONT_FRAC` to stop it from ever going as small,
or lower `MAX_LINES` if 4 lines feels like too much text on an IG cover.
