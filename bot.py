from __future__ import annotations

import asyncio

from cover_gen import (
    CATEGORIES,
    RenderOptions,
    UnknownCategoryError,
    canvas_size,
    preload_templates,
    render_cover_bytes,
)
import discord
from discord import app_commands
from discord.ext import commands
import io
import logging
import os

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("covergen")

FONT_SCALE_STEP = 0.1
TEXT_OFFSET_STEP_FRAC = 0.01  # of canvas height, per button press
IMAGE_OFFSET_STEP = 0.15  # of the -1..1 pan range, per button press

intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)


def _category_choices() -> list[app_commands.Choice[str]]:
  return [
      app_commands.Choice(name=meta["label"], value=key)
      for key, meta in CATEGORIES.items()
  ]


async def _make_file(opts: RenderOptions) -> discord.File:
  data = await asyncio.to_thread(render_cover_bytes, opts)
  return discord.File(io.BytesIO(data), filename="cover.png")


class CoverControls(discord.ui.View):

  def __init__(self, opts: RenderOptions, author_id: int):
    super().__init__(timeout=600)
    self.opts = opts
    self.author_id = author_id
    self._sync_image_buttons()

  async def interaction_check(self, interaction: discord.Interaction) -> bool:
    if interaction.user.id != self.author_id:
      await interaction.response.send_message(
          "Only the person who ran /cover can adjust it.", ephemeral=True
      )
      return False
    return True

  async def _refresh(self, interaction: discord.Interaction):
    log.info(
        "button pressed: font_scale=%s text_offset=(%s,%s)"
        " image_offset=(%s,%s) preserve_aspect=%s",
        self.opts.font_scale,
        self.opts.text_offset_x,
        self.opts.text_offset_y,
        self.opts.image_offset_x,
        self.opts.image_offset_y,
        self.opts.preserve_aspect,
    )

    try:
      await interaction.response.defer()
    except discord.NotFound:
      return

    file = None
    try:
      file = await _make_file(self.opts)
      await interaction.edit_original_response(attachments=[file], view=self)
    except Exception:
      log.exception("button refresh failed")
      try:
        await interaction.followup.send(
            "That button press failed - check the bot's console for details.",
            ephemeral=True,
        )
      except Exception:
        pass
    finally:
      if file is not None:
        file.close()

  def _sync_image_buttons(self):
    has_photo = self.opts.photo_bytes is not None
    for item in (
        self.pan_left,
        self.pan_up,
        self.pan_down,
        self.pan_right,
        self.toggle_fit,
    ):
      item.disabled = not has_photo
    self.toggle_fit.label = (
        "Fit: Blur padding" if self.opts.preserve_aspect else "Fit: Crop to fill"
    )

  # -- font scale ---------------------------------------------------------
  @discord.ui.button(label="A−", style=discord.ButtonStyle.secondary, row=0)
  async def font_smaller(
      self, interaction: discord.Interaction, _: discord.ui.Button
  ):
    self.opts.font_scale = round(
        max(0.5, self.opts.font_scale - FONT_SCALE_STEP), 2
    )
    await self._refresh(interaction)

  @discord.ui.button(label="A+", style=discord.ButtonStyle.secondary, row=0)
  async def font_bigger(
      self, interaction: discord.Interaction, _: discord.ui.Button
  ):
    self.opts.font_scale = round(
        min(1.5, self.opts.font_scale + FONT_SCALE_STEP), 2
    )
    await self._refresh(interaction)

  @discord.ui.button(label="Text ⬅", style=discord.ButtonStyle.secondary, row=0)
  async def text_left(
      self, interaction: discord.Interaction, _: discord.ui.Button
  ):
    self.opts.text_offset_x -= self._text_step_px()
    await self._refresh(interaction)

  @discord.ui.button(label="Text ➡", style=discord.ButtonStyle.secondary, row=0)
  async def text_right(
      self, interaction: discord.Interaction, _: discord.ui.Button
  ):
    self.opts.text_offset_x += self._text_step_px()
    await self._refresh(interaction)

  @discord.ui.button(label="Text ⬆", style=discord.ButtonStyle.secondary, row=1)
  async def text_up(
      self, interaction: discord.Interaction, _: discord.ui.Button
  ):
    self.opts.text_offset_y -= self._text_step_px()
    await self._refresh(interaction)

  @discord.ui.button(label="Text ⬇", style=discord.ButtonStyle.secondary, row=1)
  async def text_down(
      self, interaction: discord.Interaction, _: discord.ui.Button
  ):
    self.opts.text_offset_y += self._text_step_px()
    await self._refresh(interaction)

  # -- photo pan (cover/crop mode only) -----------------------------------
  @discord.ui.button(label="Photo ⬅", style=discord.ButtonStyle.primary, row=2)
  async def pan_left(
      self, interaction: discord.Interaction, _: discord.ui.Button
  ):
    self.opts.image_offset_x = round(
        max(-1.0, self.opts.image_offset_x - IMAGE_OFFSET_STEP), 2
    )
    await self._refresh(interaction)

  @discord.ui.button(label="Photo ⬆", style=discord.ButtonStyle.primary, row=2)
  async def pan_up(
      self, interaction: discord.Interaction, _: discord.ui.Button
  ):
    self.opts.image_offset_y = round(
        max(-1.0, self.opts.image_offset_y - IMAGE_OFFSET_STEP), 2
    )
    await self._refresh(interaction)

  @discord.ui.button(label="Photo ⬇", style=discord.ButtonStyle.primary, row=2)
  async def pan_down(
      self, interaction: discord.Interaction, _: discord.ui.Button
  ):
    self.opts.image_offset_y = round(
        min(1.0, self.opts.image_offset_y + IMAGE_OFFSET_STEP), 2
    )
    await self._refresh(interaction)

  @discord.ui.button(label="Photo ➡", style=discord.ButtonStyle.primary, row=2)
  async def pan_right(
      self, interaction: discord.Interaction, _: discord.ui.Button
  ):
    self.opts.image_offset_x = round(
        min(1.0, self.opts.image_offset_x + IMAGE_OFFSET_STEP), 2
    )
    await self._refresh(interaction)

  @discord.ui.button(
      label="Fit: Crop to fill", style=discord.ButtonStyle.primary, row=3
  )
  async def toggle_fit(
      self, interaction: discord.Interaction, _: discord.ui.Button
  ):
    self.opts.preserve_aspect = not self.opts.preserve_aspect
    self._sync_image_buttons()
    await self._refresh(interaction)

  @discord.ui.button(label="Reset", style=discord.ButtonStyle.danger, row=4)
  async def reset(
      self, interaction: discord.Interaction, _: discord.ui.Button
  ):
    self.opts.font_scale = 1.0
    self.opts.text_offset_x = 0
    self.opts.text_offset_y = 0
    self.opts.image_offset_x = 0.0
    self.opts.image_offset_y = 0.0
    self._sync_image_buttons()
    await self._refresh(interaction)

  @discord.ui.button(label="Done", style=discord.ButtonStyle.success, row=4)
  async def done(
      self, interaction: discord.Interaction, _: discord.ui.Button
  ):
    for child in self.children:
      child.disabled = True
    await interaction.response.edit_message(view=self)
    self.stop()

  def _text_step_px(self) -> int:
    _, h = canvas_size(self.opts.category)
    return round(TEXT_OFFSET_STEP_FRAC * h)


@bot.event
async def on_ready():
  await bot.tree.sync()
  log.info("Logged in as %s", bot.user)


@bot.tree.command(
    name="cover", description="Generate a Media Formasi article cover"
)
@app_commands.describe(
    title="The article's headline",
    category="Article category",
    photo="Optional photo to use as the background",
    fit="How to fit the photo (only matters if you attach one)",
)
@app_commands.choices(
    category=_category_choices(),
    fit=[
        app_commands.Choice(name="Crop to fill frame", value="cover"),
        app_commands.Choice(
            name="Keep full photo (blurred padding)", value="contain"
        ),
    ],
)
async def cover(
    interaction: discord.Interaction,
    title: str,
    category: app_commands.Choice[str],
    photo: discord.Attachment | None = None,
    fit: app_commands.Choice[str] | None = None,
):
  await interaction.response.defer(thinking=True)

  photo_bytes: bytes | None = None
  if photo is not None:
    if not (photo.content_type or "").startswith("image/"):
      await interaction.followup.send(
          "That attachment doesn't look like an image.", ephemeral=True
      )
      return
    photo_bytes = await photo.read()

  file = None
  try:
    opts = RenderOptions(
        category=category.value,
        title=title,
        photo_bytes=photo_bytes,
        preserve_aspect=(fit is not None and fit.value == "contain"),
    )
    file = await _make_file(opts)
  except UnknownCategoryError as e:
    await interaction.followup.send(str(e), ephemeral=True)
    return
  except Exception:
    log.exception("cover generation failed")
    await interaction.followup.send(
        "Something went wrong generating that cover - try again in a bit.",
        ephemeral=True,
    )
    return

  try:
    view = CoverControls(opts, author_id=interaction.user.id)
    await interaction.followup.send(file=file, view=view)
  finally:
    if file is not None:
      file.close()


def main():
  token = os.environ.get("DISCORD_BOT_TOKEN")
  if not token:
    raise SystemExit(
        "Set the DISCORD_BOT_TOKEN environment variable before running the bot."
    )
  log.info("Preloading templates + font...")
  preload_templates()
  log.info("Preload done, starting bot.")
  bot.run(token)


if __name__ == "__main__":
  main()