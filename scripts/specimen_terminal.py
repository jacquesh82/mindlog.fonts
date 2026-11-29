"""Spécimen de Mindlog Terminal (terminal.png du README).

    python3 -I scripts/specimen_terminal.py . terminal.png

Rendu caractère par caractère sur la grille de la cellule (0,6 em × hhea),
en 4x puis réduit en 2x : cadres, braille et sextants s'y raccordent comme
dans un terminal.
"""
import math, sys
from PIL import Image, ImageDraw, ImageFont
root, out = sys.argv[1], sys.argv[2]
S = 4                      # rendu 4x, réduit en 2x (HiDPI, sans joints)
SIZE = 26 * S
BG, FG, DIM, ACC = (22,22,30), (248,248,242), (139,139,167), (149,128,255)
F = {w: ImageFont.truetype(f"{root}/terminal/ttf/MindlogTerminal-{w}.ttf", SIZE)
     for w in ("Regular","Bold","Italic","BoldItalic","SemiBold")}
CELL = SIZE * 1229 / 2048
ASC = SIZE * 1984 / 2048
LH = SIZE * 2478 / 2048    # hauteur de cellule exacte (hhea) : cadres, braille, sextants se raccordent

def braille(h):            # graphe plein, 2 rangées de cellules = 8 points de haut
    rows = []
    for r in range(2):
        line = ""
        for c in range(len(h)//2):
            b = 0
            for dx, bits in ((0,(0x01,0x02,0x04,0x40)), (1,(0x08,0x10,0x20,0x80))):
                v = h[2*c+dx]
                for dy in range(4):
                    if 8 - (r*4 + dy) <= v: b |= bits[dy]
            line += chr(0x2800 + b)
        rows.append(line)
    return rows

def sextants(w, h, inside):
    rows = []
    for r in range(h):
        line = ""
        for c in range(w):
            v = 0
            for i, (dx, dy) in enumerate(((0,0),(1,0),(0,1),(1,1),(0,2),(1,2))):
                if inside(2*c+dx+.5, 3*r+dy+.5): v |= 1 << i
            line += (" " if v == 0 else "█" if v == 63 else "▌" if v == 21 else "▐" if v == 42
                     else chr(0x1FB00 + v - 1 - (v > 21) - (v > 42)))
        rows.append(line)
    return rows

N = 40
graph = braille([round(4 + 3.4*math.sin(i/4.2) + 1.6*math.sin(i/1.7+1)) for i in range(N)])
W, H = 14, 4
K = 1.345   # sous-pixel de sextant : 0,30 em de large, 0,40 em de haut
moon = sextants(W, H, lambda x, y: (x-14)**2 + ((y-6)*K)**2 < 7.6**2 and (x-17.2)**2 + ((y-4.9)*K)**2 > 6.4**2)

R, B, I, BI, SB = F["Regular"], F["Bold"], F["Italic"], F["BoldItalic"], F["SemiBold"]
gw = N // 2
lines = [
  [("MINDLOG TERMINAL", B, ACC)],
  [],
  [("jacques@mindlog ~ $ hyprdesk status", R, FG)],
  [("desktop: shown · bar: on · workspaces: 4 · theme: Ardoise", R, DIM)],
  [("# italic, ", I, DIM), ("bold italic", BI, FG), (" — oblique 10°, every weight", I, DIM)],
  [],
  [("┌─ ", R, DIM), ("cpu", SB, ACC), (" " + "─"*(gw-6) + "┐ ┌─ ", R, DIM), ("img", SB, ACC), (" " + "─"*(W-6) + "┐", R, DIM)],
  *[[("│", R, DIM), (" "*gw if r < 2 else graph[r-2], R, ACC), ("│ │", R, DIM), (moon[r], R, FG), ("│", R, DIM)]
    for r in range(H)],   # graphe en bas du cadre cpu
  [("└" + "─"*gw + "┘ └" + "─"*W + "┘", R, DIM)],
  [],
  [("0O Il 1l |  [] {} () <>  ~ * ^  ▁▂▃▄▅▆▇█  ░▒▓", R, FG)],
]
cols = max(sum(len(t) for t, _, _ in l) for l in lines)
PADX, PADY = 48*S, 40*S
img = Image.new("RGB", (round(PADX*2 + cols*CELL), round(PADY*2 + len(lines)*LH)), BG)
d = ImageDraw.Draw(img)
for n, line in enumerate(lines):
    x = 0
    for text, font, col in line:
        for ch in text:      # une cellule par caractère : grille stricte
            d.text((PADX + x*CELL, PADY + n*LH + ASC), ch, font=font, fill=col, anchor="ls")
            x += 1
img = img.resize((img.width // 2, img.height // 2), Image.LANCZOS)
img.save(out, optimize=True)
print(img.size, CELL, LH)
