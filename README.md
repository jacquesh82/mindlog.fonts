# Mindlog

Mindlog is a sans-serif typeface in five weights — Light, Regular, Medium,
SemiBold and Bold — with rounded, beveled terminals, slanted punctuation, a
slashed zero, a seriffed `I` and a tailed `l`. It is the default typeface of
[hyprdesk](https://github.com/jacquesh82/hyprdesk), the on-demand desktop for
[Hyprland](https://hyprland.org).

![Mindlog specimen](specimen.png)

**Mindlog Terminal** is the fixed-width companion: nothing is redrawn — the
original outlines are re-fitted to a strict cell. Narrow glyphs are centered
intact; wider ones are squeezed and their vertical stems re-thickened, keeping
the weight. Kerning, ligatures and contexts that break the grid are removed;
box-drawing (U+2500–257F), block elements (U+2580–259F), braille patterns
(U+2800–28FF), sextants (U+1FB00–1FB3B) and Powerline separators
(U+E0B0–E0B7) are generated to the exact cell metrics, and the Nerd Font
ranges are left free for icon fallbacks. Each weight has an oblique italic
(10°, nothing redrawn); the generated semigraphics stay upright so they keep
joining across cells. It is the monospace face
hyprdesk themes into kitty, and the default face of HyprTerm.

![Mindlog Terminal specimen](terminal.png)

## Formats

| Family | Weights | Formats |
|---|---|---|
| Mindlog | Light, Regular, Medium, SemiBold, Bold | TTF · OTF · WOFF2 |
| Mindlog Terminal | Light, Regular, Medium, SemiBold, Bold, each with its Italic | TTF · WOFF2 |

## Install

```bash
mkdir -p ~/.local/share/fonts/mindlog
cp ttf/*.ttf terminal/ttf/*.ttf ~/.local/share/fonts/mindlog/
fc-cache -f
fc-list | grep -i mindlog
```

For the web, use the `woff2/` files.

## Building Mindlog Terminal

```bash
python3 -I scripts/build_terminal.py ttf/ terminal/ [--width 1229]
```

The rules of the re-fit (centering, squeezing, stem re-thickening, generated
frames, braille, sextants and separators, oblique italics) are documented in
the script header.

The terminal specimen above is drawn from the built fonts, one character per
cell, so frames, braille and sextants join as they do in a terminal:

```bash
python3 -I scripts/specimen_terminal.py . terminal.png
```

## Credits and license

Mindlog's feature set — stylistic sets ss01–ss08, character variants
cv01–cv14, case and fraction forms — carries over from
[Inter](https://github.com/rsms/inter), by Rasmus Andersson.

Both families ship under the [SIL Open Font License 1.1](OFL.txt).
