"""Generate a colour palette sheet (PNG + PDF) of the CatchUp app colours, for the Canva slides.

Run from the project root:  .venv/bin/python presentation/color_palette.py
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT_DIR = Path(__file__).parent
FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")

# (section title, [(name, hex, usage)])
SECTIONS = [
    ("Main palette", [
        ("Powder pink", "#D5A18A", "Catch-up tasks, warnings"),
        ("Clay rose", "#AA5C56", "Primary: buttons, classes"),
        ("Golden sage", "#928238", "Planned tasks, success"),
        ("Oxblood", "#651F18", "Exams, errors, links"),
        ("Smoked moss", "#4F4824", "Sidebar, fixed commitments"),
    ]),
    ("Backgrounds and text", [
        ("Cream", "#FBF6F2", "Main background"),
        ("Light pink", "#F2E3DA", "Cards, inputs"),
        ("Border", "#E3CBBE", "Borders"),
        ("Main text", "#3B2420", "Text"),
        ("Grey text", "#7A6560", "Secondary text"),
    ]),
    ("Light variants", [
        ("Rose light", "#F3DCD7", "Error background"),
        ("Pink light", "#F6E6DD", "Warning background"),
        ("Sage light", "#ECE8D2", "Success background"),
        ("Sage pale", "#DCD6B4", "Study hours"),
        ("Moss light", "#EEEBE0", "Info background"),
    ]),
    ("Slide colour code", [
        ("LLM", "#AA5C56", "LLM steps"),
        ("Code", "#928238", "Deterministic code"),
        ("Student", "#4F4824", "Student actions"),
        ("Failures", "#651F18", "Failure cases"),
    ]),
]

BG = "#FBF6F2"
TEXT = "#3B2420"
GREY = "#7A6560"
BORDER = "#E3CBBE"

# Layout (pixels, A4 landscape at ~150 dpi)
WIDTH, HEIGHT = 1754, 1240
MARGIN = 80
SWATCH = 150
COL_W = (WIDTH - 2 * MARGIN) // 5
ROW_H = 255


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_DIR / name), size)


def main() -> None:
    title_font = font("DejaVuSerif-Bold.ttf", 46)
    section_font = font("DejaVuSerif-Bold.ttf", 26)
    name_font = font("DejaVuSans-Bold.ttf", 20)
    hex_font = font("DejaVuSansMono.ttf", 22)
    usage_font = font("DejaVuSans.ttf", 15)

    img = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(img)
    draw.text((MARGIN, 45), "CatchUp colour palette", font=title_font, fill=TEXT)

    y = 140
    for section, colors in SECTIONS:
        draw.text((MARGIN, y), section, font=section_font, fill=TEXT)
        top = y + 42
        for i, (name, hex_code, usage) in enumerate(colors):
            x = MARGIN + i * COL_W
            draw.rounded_rectangle((x, top, x + SWATCH, top + SWATCH * 0.55), radius=10,
                                   fill=hex_code, outline=BORDER, width=2)
            ty = top + SWATCH * 0.55 + 8
            draw.text((x, ty), name, font=name_font, fill=TEXT)
            draw.text((x, ty + 26), hex_code, font=hex_font, fill=TEXT)
            draw.text((x, ty + 54), usage, font=usage_font, fill=GREY)
        y += ROW_H

    img.save(OUT_DIR / "color_palette.png")
    img.save(OUT_DIR / "color_palette.pdf", resolution=150)
    write_html(OUT_DIR / "color_palette.html")
    print(f"Saved color_palette.png, .pdf and .html in {OUT_DIR}")


def write_html(path: Path) -> None:
    """Same sheet as HTML: the hex codes are real text (selectable), and a click copies them."""
    sections = []
    for section, colors in SECTIONS:
        cards = "".join(
            f'<div class="card"><div class="swatch" style="background:{hex_code}"></div>'
            f'<b>{name}</b><code title="Click to copy">{hex_code}</code><small>{usage}</small></div>'
            for name, hex_code, usage in colors
        )
        sections.append(f"<h2>{section}</h2><div class='row'>{cards}</div>")
    path.write_text(f"""<!doctype html>
<html><head><meta charset="utf-8"><title>CatchUp colour palette</title>
<style>
  body {{ background:{BG}; color:{TEXT}; font-family:sans-serif; margin:40px; }}
  h1, h2 {{ font-family:serif; }}
  .row {{ display:flex; gap:40px; flex-wrap:wrap; }}
  .card {{ display:flex; flex-direction:column; gap:4px; width:180px; }}
  .swatch {{ height:70px; border-radius:10px; border:2px solid {BORDER}; }}
  code {{ font-size:1.2em; cursor:pointer; user-select:all; }}
  small {{ color:{GREY}; }}
</style></head><body>
<h1>CatchUp colour palette</h1>
<p><small>Click a code to copy it.</small></p>
{''.join(sections)}
<script>
  document.querySelectorAll("code").forEach(c => c.onclick = () => {{
    navigator.clipboard.writeText(c.textContent);
    const old = c.textContent; c.textContent = "Copied!"; setTimeout(() => c.textContent = old, 800);
  }});
</script>
</body></html>
""", encoding="utf-8")


if __name__ == "__main__":
    main()
