#!/usr/bin/env python3
"""Mindlog Terminal — déclinaison à chasse fixe de Mindlog, pour terminaux.

    python3 -I scripts/build_terminal.py ttf/ terminal/ [--width 1229]

Principe : on ne redessine rien, la signature de Mindlog (terminaisons
arrondies et biseautées, ponctuation inclinée, 0 barré, I à empattements,
l à queue…) est celle des contours d'origine, simplement recalés :

  * glyphes plus étroits que la cellule : centrés, intacts ;
  * glyphes plus larges : resserrés en x, puis fûts verticaux réépaissis en x
    (graisse conservée) ;
  * crénage, ligatures et contextes qui cassent la grille supprimés ;
    variantes (ss01…ss08, cv01…cv14, case, frac…) conservées ;
  * cadres U+2500–257F, blocs U+2580–259F, braille U+2800–28FF, sextants
    U+1FB00–1FB3B et séparateurs Powerline U+E0B0–E0B7 générés au
    millimètre de la cellule ;
  * italique : chaque graisse inclinée de 10° autour du milieu de la
    cellule (oblique, rien n'est redessiné), semi-graphiques laissés droits
    pour qu'ils se raccordent d'une cellule à l'autre ;
  * correspondances PUA héritées d'Inter retirées : elles occupaient les
    plages Nerd Font / Powerline et masquaient les icônes de secours.
"""
import argparse
import math
import os
import subprocess
import sys
import unicodedata

from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.subset import Options, Subsetter
from fontTools.ttLib import TTFont, newTable

WEIGHTS = ["Light", "Regular", "Medium", "SemiBold", "Bold"]
# Fonctions qui fusionnent ou déplacent des caractères : incompatibles avec la grille.
DROP_FEATURES = {"kern", "cpsp", "calt", "dlig", "liga", "clig", "ordn"}
COMPENSATION = 0.85   # part de la graisse perdue au resserrement qu'on restitue
MARGIN = 0.03         # approche minimale d'un glyphe resserré, en part de cellule
ITALIC_ANGLE = 10.0   # inclinaison de l'italique, en degrés


# --------------------------------------------------------------------------- outils


def stem_width(font):
    """Épaisseur de fût de la graisse : largeur d'encre du ı (U+0131)."""
    glyf = font["glyf"]
    g = glyf[font.getBestCmap()[0x131]]
    g.recalcBounds(glyf)
    return g.xMax - g.xMin


def embolden_x(glyph, amount):
    """Épaissit les contours en x seulement, de `amount` unités au total par fût.

    Décalage de chaque point selon la composante x de la normale extérieure
    (jointure en onglet bornée). Les contours TrueType tournent en sens horaire
    (encre à droite), la normale extérieure d'une arête (dx, dy) est (-dy, dx).
    """
    if amount <= 0 or glyph.numberOfContours <= 0:
        return
    r = amount / 2
    coords = glyph.coordinates
    start = 0
    for end in glyph.endPtsOfContours:
        pts = [coords[i] for i in range(start, end + 1)]
        n = len(pts)
        shifts = []
        for i in range(n):
            x, y = pts[i]
            j = (i - 1) % n
            while pts[j] == pts[i] and j != i:
                j = (j - 1) % n
            k = (i + 1) % n
            while pts[k] == pts[i] and k != i:
                k = (k + 1) % n
            ax, ay = x - pts[j][0], y - pts[j][1]
            bx, by = pts[k][0] - x, pts[k][1] - y
            la, lb = math.hypot(ax, ay), math.hypot(bx, by)
            if not la or not lb:
                shifts.append(0.0)
                continue
            n1 = (-ay / la, ax / la)
            n2 = (-by / lb, bx / lb)
            d = 1 + n1[0] * n2[0] + n1[1] * n2[1]
            mx = (n1[0] + n2[0]) / max(d, 0.5)   # onglet borné à x2
            shifts.append(mx * r)
        for i in range(n):
            x, y = coords[start + i]
            coords[start + i] = (x + shifts[i], y)
        start = end + 1
    coords.toInt()


def hole(poly):
    """Polygone retourné (anti-horaire) : un trou, pour les trames ░▒▓."""
    return ("hole", poly)


def rect(x0, y0, x1, y1):
    return [(x0, y0), (x0, y1), (x1, y1), (x1, y0)]


def stroke(path, w):
    """Contour d'une polyligne d'épaisseur w (jointures en onglet)."""
    h = w / 2
    left, right = [], []
    n = len(path)
    for i, (x, y) in enumerate(path):
        dirs = []
        if i > 0:
            dirs.append((x - path[i - 1][0], y - path[i - 1][1]))
        if i < n - 1:
            dirs.append((path[i + 1][0] - x, path[i + 1][1] - y))
        norms = []
        for dx, dy in dirs:
            l = math.hypot(dx, dy)
            norms.append((-dy / l, dx / l))
        nx = sum(v[0] for v in norms) / len(norms)
        ny = sum(v[1] for v in norms) / len(norms)
        ln = math.hypot(nx, ny) or 1
        nx, ny = nx / ln, ny / ln
        if len(norms) == 2:                # longueur d'onglet
            cos = norms[0][0] * nx + norms[0][1] * ny
            k = h / max(cos, 0.3)
        else:
            k = h
        left.append((x + nx * k, y + ny * k))
        right.append((x - nx * k, y - ny * k))
    return left + right[::-1]


# ------------------------------------------------------------- semi-graphiques


class Cell:
    def __init__(self, width, ybot, ytop, stem):
        self.W, self.yb, self.yt = width, ybot, ytop
        self.cx, self.cy = width / 2, (ybot + ytop) / 2
        self.light = max(90, round(stem * 0.7))
        self.heavy = min(round(self.light * 2), round(width * 0.3))
        self.dbl = round(self.light * 0.85)        # trait d'une ligne double
        self.gap = round(self.light * 1.25)        # demi-écart entre ses deux traits

    def thick(self, w):
        return {1: self.light, 2: self.heavy, 3: self.dbl}[w]

    def edge(self, d):
        return {"U": self.yt, "D": self.yb, "R": self.W, "L": 0}[d]


OPP = {"U": "D", "D": "U", "L": "R", "R": "L"}
PERP = {"U": ("L", "R"), "D": ("L", "R"), "L": ("D", "U"), "R": ("D", "U")}
WORDS = {"UP": "U", "DOWN": "D", "LEFT": "L", "RIGHT": "R",
         "VERTICAL": "UD", "HORIZONTAL": "LR"}
WEIGHT = {"LIGHT": 1, "SINGLE": 1, "HEAVY": 2, "DOUBLE": 3}


def parse_box_name(cp):
    """Bras {direction: 1 léger | 2 gras | 3 double} d'après le nom Unicode."""
    name = unicodedata.name(chr(cp)).removeprefix("BOX DRAWINGS ")
    groups = [g.split() for g in name.split(" AND ")]
    default = next((WEIGHT[t] for t in groups[0] if t in WEIGHT), 1)
    arms = {}
    for g in groups:
        w = next((WEIGHT[t] for t in g if t in WEIGHT), default)
        for t in g:
            for d in WORDS.get(t, ""):
                arms[d] = w
    return arms


def arm_shapes(cell, arms):
    """Rectangles des bras, raccords compris (léger, gras et double mêlés)."""
    c = cell
    polys = []

    def span(d, near, offset, w):
        """Trait le long de l'axe d, de la distance `near` du centre jusqu'au bord,
        décalé perpendiculairement de `offset`, d'épaisseur w."""
        h = w / 2
        if d in "LR":
            sgn = 1 if d == "R" else -1
            a, b = c.cx + sgn * near, c.edge(d)
            y = c.cy + offset
            return rect(min(a, b), y - h, max(a, b), y + h)
        sgn = 1 if d == "U" else -1
        a, b = c.cy + sgn * near, c.edge(d)
        x = c.cx + offset
        return rect(x - h, min(a, b), x + h, max(a, b))

    def half_span(w):
        return c.gap + c.dbl / 2 if w == 3 else c.thick(w) / 2

    for d, w in arms.items():
        p1, p2 = PERP[d]
        perps = {p: arms[p] for p in (p1, p2) if p in arms}
        if w != 3:
            if not perps:
                near = -c.thick(w) / 2 if OPP[d] in arms else 0
            elif any(v == 3 for v in perps.values()):
                both = len(perps) == 2
                if both and OPP[d] not in arms:          # té : s'arrête au trait proche
                    near = c.gap - c.dbl / 2
                else:                                    # angle ou croix : va au trait lointain
                    near = -max(half_span(v) for v in perps.values())
            else:
                near = -max(half_span(v) for v in perps.values())
            polys.append(span(d, near, 0, c.thick(w)))
            continue
        # ligne double : deux traits, chacun s'arrête selon le bras perpendiculaire de son côté
        for side, sgn in ((p2, 1), (p1, -1)):
            mine, other = arms.get(side), arms.get(OPP[side])
            if mine == 3:
                near = c.gap - c.dbl / 2
            elif mine:
                near = 0
            elif other == 3:
                near = -(c.gap + c.dbl / 2)
            elif other:
                near = -c.thick(other) / 2
            else:
                near = 0
            # côté « positif » : vers U pour un bras horizontal, vers R pour un bras vertical
            polys.append(span(d, near, sgn * c.gap, c.dbl))
    return polys


def dashed(cell, cp):
    name = unicodedata.name(chr(cp))
    n = {"DOUBLE": 2, "TRIPLE": 3, "QUADRUPLE": 4}[name.split()[3]]
    w = cell.heavy if "HEAVY" in name else cell.light
    polys = []
    if "HORIZONTAL" in name:
        step = cell.W / n
        for i in range(n):
            a = i * step + step * 0.18
            polys.append(rect(a, cell.cy - w / 2, a + step * 0.64, cell.cy + w / 2))
    else:
        H = cell.yt - cell.yb
        step = H / n
        for i in range(n):
            a = cell.yb + i * step + step * 0.18
            polys.append(rect(cell.cx - w / 2, a, cell.cx + w / 2, a + step * 0.64))
    return polys


def arc(cell, cp):
    """╭ ╮ ╯ ╰ : quart de cercle de rayon une demi-cellule, puis droite jusqu'au bord."""
    c, r = cell, cell.W / 2
    # ╭ (256D) : de (W, cy) vers le bas ; les autres par symétrie
    path = [(c.cx + r - r * math.sin(t), c.cy - r + r * math.cos(t))
            for t in [i * math.pi / 2 / 16 for i in range(17)]]
    path = [(c.W, c.cy)] + path[1:] + [(c.cx, c.yb)]
    fx = cp in (0x256E, 0x256F)          # vers la gauche
    fy = cp in (0x256F, 0x2570)          # vers le haut
    path = [((c.W - x) if fx else x, (c.yt + c.yb - y) if fy else y) for x, y in path]
    return [stroke(path, c.light)]


def diagonal(cell, cp):
    c = cell
    out = []
    if cp in (0x2571, 0x2573):
        out.append(stroke([(0, c.yb), (c.W, c.yt)], c.light))
    if cp in (0x2572, 0x2573):
        out.append(stroke([(0, c.yt), (c.W, c.yb)], c.light))
    return out


def block(cell, cp):
    c = cell
    W, yb, yt = c.W, c.yb, c.yt
    H = yt - yb
    if cp == 0x2580:
        return [rect(0, c.cy, W, yt)]
    if 0x2581 <= cp <= 0x2588:
        return [rect(0, yb, W, yb + H * (cp - 0x2580) / 8)]
    if 0x2589 <= cp <= 0x258F:
        return [rect(0, yb, W * (0x2590 - cp) / 8, yt)]
    if cp == 0x2590:
        return [rect(c.cx, yb, W, yt)]
    if cp == 0x2594:
        return [rect(0, yt - H / 8, W, yt)]
    if cp == 0x2595:
        return [rect(W * 7 / 8, yb, W, yt)]
    if 0x2591 <= cp <= 0x2593:                   # trames ░ ▒ ▓
        cols, rows = 4, 8
        sw, sh = W / cols, H / rows
        cells = [(i, j) for i in range(cols) for j in range(rows)]
        if cp == 0x2591:
            on = [(i, j) for i, j in cells if i % 2 == 0 and j % 2 == 0]
            return [rect(i * sw, yb + j * sh, (i + 1) * sw, yb + (j + 1) * sh) for i, j in on]
        if cp == 0x2592:
            on = [(i, j) for i, j in cells if (i + j) % 2 == 0]
            return [rect(i * sw, yb + j * sh, (i + 1) * sw, yb + (j + 1) * sh) for i, j in on]
        off = [(i, j) for i, j in cells if i % 2 == 1 and j % 2 == 1]
        return [rect(0, yb, W, yt)] + [hole(rect(i * sw, yb + j * sh, (i + 1) * sw, yb + (j + 1) * sh)) for i, j in off]
    quad = {0x2596: "LL", 0x2597: "LR", 0x2598: "UL", 0x2599: "UL LL LR", 0x259A: "UL LR",
            0x259B: "UL UR LL", 0x259C: "UL UR LR", 0x259D: "UR", 0x259E: "UR LL",
            0x259F: "UR LL LR"}[cp]
    q = {"UL": rect(0, c.cy, c.cx, yt), "UR": rect(c.cx, c.cy, W, yt),
         "LL": rect(0, yb, c.cx, c.cy), "LR": rect(c.cx, yb, W, c.cy)}
    return [q[k] for k in quad.split()]


def powerline(cell, cp):
    c = cell
    right = cp in (0xE0B0, 0xE0B1, 0xE0B4, 0xE0B5)
    if cp in (0xE0B0, 0xE0B1, 0xE0B2, 0xE0B3):
        path = [(0, c.yb), (c.W, c.cy), (0, c.yt)]
    else:                                         # demi-cercles (demi-ellipses en cellule haute)
        ry = (c.yt - c.yb) / 2
        path = [(c.W * math.cos(t), c.cy + ry * math.sin(t))
                for t in [-math.pi / 2 + i * math.pi / 32 for i in range(33)]]
    if not right:
        path = [(c.W - x, y) for x, y in path]
    if cp in (0xE0B0, 0xE0B2, 0xE0B4, 0xE0B6):   # plein
        return [path]
    return [stroke(path, c.light)]


def disc(x, y, r, n=16):
    """Polygone d'un disque (assez de côtés pour paraître rond en cellule)."""
    return [(x + r * math.cos(2 * math.pi * i / n), y + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def braille(cell, cp):
    """Points du braille à 8 points : 2 colonnes, 4 rangées.

    Bits 0–2 : points 1–3 (colonne gauche, du haut) ; bits 3–5 : points 4–6
    (colonne droite) ; bit 6 : point 7 (gauche, en bas) ; bit 7 : point 8.
    """
    c = cell
    bits = cp - 0x2800
    pos = [(0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2), (0, 3), (1, 3)]
    W, H = c.W, c.yt - c.yb
    r = min(W / 2, H / 4) * 0.30
    return [disc((col + 0.5) * W / 2, c.yt - (row + 0.5) * H / 4, r)
            for k, (col, row) in enumerate(pos) if bits >> k & 1]


def sextant_bits(cp):
    """Cellules allumées d'un sextant (bit k : cellule k + 1 ; 1 et 2 en haut).

    U+1FB00–1FB3B énumèrent les combinaisons de 1 à 62, sauf celles déjà
    codées ailleurs : moitié gauche (21, ▌) et moitié droite (42, ▐).
    """
    values = [v for v in range(1, 63) if v not in (21, 42)]
    return values[cp - 0x1FB00]


def sextant(cell, cp):
    c = cell
    W, H = c.W, c.yt - c.yb
    bits = sextant_bits(cp)
    return [rect(col * W / 2, c.yt - (row + 1) * H / 3, (col + 1) * W / 2, c.yt - row * H / 3)
            for k in range(6) if bits >> k & 1
            for col, row in [(k % 2, k // 2)]]


def semigraphic(cell, cp):
    if 0x2800 <= cp <= 0x28FF:
        return braille(cell, cp)
    if 0x1FB00 <= cp <= 0x1FB3B:
        return sextant(cell, cp)
    if 0x2504 <= cp <= 0x250B or 0x254C <= cp <= 0x254F:
        return dashed(cell, cp)
    if 0x256D <= cp <= 0x2570:
        return arc(cell, cp)
    if 0x2571 <= cp <= 0x2573:
        return diagonal(cell, cp)
    if 0x2580 <= cp <= 0x259F:
        return block(cell, cp)
    if 0xE0B0 <= cp <= 0xE0B7:
        return powerline(cell, cp)
    return arm_shapes(cell, parse_box_name(cp))


SEMIGRAPHICS = (list(range(0x2500, 0x25A0)) + list(range(0x2800, 0x2900))
                + list(range(0x1FB00, 0x1FB3C)) + list(range(0xE0B0, 0xE0B8)))


def build_semigraphic_glyph(cell, cp):
    shapes = semigraphic(cell, cp)
    pen = TTGlyphPen(None)
    for s in shapes:
        is_hole = isinstance(s, tuple) and s[0] == "hole"
        poly = s[1] if is_hole else s
        area = sum(poly[i][0] * poly[(i + 1) % len(poly)][1]
                   - poly[(i + 1) % len(poly)][0] * poly[i][1] for i in range(len(poly)))
        if (area > 0) != is_hole:                 # horaire pour l'encre, anti-horaire pour un trou
            poly = poly[::-1]
        pen.moveTo(tuple(map(round, poly[0])))
        for p in poly[1:]:
            pen.lineTo(tuple(map(round, p)))
        pen.closePath()
    g = pen.glyph()
    if shapes:
        g.flags[0] |= 0x40
    return g


# ------------------------------------------------------------------ construction


def strip_features_and_hinting(font):
    gsub_tags = {fr.FeatureTag for fr in font["GSUB"].table.FeatureList.FeatureRecord}
    gpos_tags = {fr.FeatureTag for fr in font["GPOS"].table.FeatureList.FeatureRecord}
    opts = Options()
    opts.layout_features = sorted((gsub_tags | gpos_tags) - DROP_FEATURES)
    opts.hinting = False
    opts.glyph_names = True
    opts.legacy_cmap = True
    opts.symbol_cmap = True
    opts.name_IDs = ["*"]
    opts.name_languages = ["*"]
    opts.name_legacy = True
    opts.notdef_glyph = True
    opts.notdef_outline = True
    opts.retain_gids = True
    opts.layout_scripts = ["*"]
    sub = Subsetter(opts)
    sub.populate(glyphs=font.getGlyphOrder(), unicodes=list(font.getBestCmap()))
    sub.subset(font)


def monospace(font, width, stem):
    glyf, hmtx = font["glyf"], font["hmtx"]
    gs = font.getGlyphSet()
    transforms = {}
    new = {}
    for name in font.getGlyphOrder():
        adv, _ = hmtx[name]
        if adv == 0:                     # marques combinantes : chasse nulle, inchangées
            transforms[name] = (1.0, 0.0)
            continue
        rec = DecomposingRecordingPen(gs)
        gs[name].draw(rec)
        pen = TTGlyphPen(None)
        rec.replay(pen)
        g = pen.glyph()
        g.recalcBounds(None)
        ink = (g.xMax - g.xMin) if g.numberOfContours else 0
        if adv <= width:
            s, delta = 1.0, 0.0
        else:
            s = width / adv
            for _ in range(4):           # resserre jusqu'à ce que l'encre réépaissie tienne
                delta = min(stem * (1 - s) * COMPENSATION, stem * 0.5)
                limit = width * (1 - 2 * MARGIN)
                if ink * s + delta <= limit or not ink:
                    break
                s = (limit - delta) / ink
        if s != 1.0 and g.numberOfContours:
            g.coordinates.scale((s, 1.0))
            g.coordinates.toInt()
            embolden_x(g, delta)
        g.recalcBounds(None)
        if s == 1.0:
            dx = (width - adv) / 2       # étroit : on centre la chasse, l'approche d'origine est gardée
        elif g.numberOfContours:
            dx = (width - (g.xMax - g.xMin)) / 2 - g.xMin   # resserré : on centre l'encre
        else:
            dx = 0
        if g.numberOfContours:
            g.coordinates.translate((round(dx), 0))
            g.recalcBounds(None)
        transforms[name] = (s, round(dx))
        new[name] = g
    for name, g in new.items():
        glyf[name] = g
        hmtx[name] = (width, g.xMin if g.numberOfContours else 0)
    return transforms


def fix_anchors(font, transforms):
    """Recale les ancres d'accents (GPOS mark/mkmk) comme leurs glyphes."""
    def move(anchor, glyph):
        if anchor is None:
            return
        s, dx = transforms.get(glyph, (1.0, 0))
        anchor.XCoordinate = round(anchor.XCoordinate * s + dx)

    walk_anchors(font, move)


def add_semigraphics(font, width, stem):
    hhea = font["hhea"]
    cell = Cell(width, hhea.descent, hhea.ascent, stem)
    order = list(font.getGlyphOrder())
    glyf, hmtx = font["glyf"], font["hmtx"]
    mapping = {}
    for cp in SEMIGRAPHICS:
        name = f"uni{cp:04X}.term"
        g = build_semigraphic_glyph(cell, cp)
        g.recalcBounds(None)
        order.append(name)
        glyf.glyphs[name] = g
        glyf.glyphOrder = order
        hmtx[name] = (width, g.xMin)
        mapping[cp] = name
    font.setGlyphOrder(order)
    for table in font["cmap"].tables:
        if not table.isUnicode():
            continue
        # PUA héritée d'Inter : retirée (plages Nerd Font / Powerline)
        for cp in [c for c in table.cmap if 0xE000 <= c <= 0xF8FF]:
            del table.cmap[cp]
        for cp, name in mapping.items():
            if table.format == 4 and cp > 0xFFFF:
                continue
            table.cmap[cp] = name
    return len(mapping)


def rename(font, width, version_tag):
    for rec in font["name"].names:
        s = rec.toUnicode()
        if rec.nameID in (1, 4, 16, 18, 21) and "Mindlog Terminal" not in s:
            s = s.replace("Mindlog", "Mindlog Terminal", 1)
        elif rec.nameID in (3, 6):
            s = s.replace("Mindlog-", "MindlogTerminal-")
        elif rec.nameID == 5:
            s = f"{s} ; {version_tag}"
        rec.string = s


def set_mono_flags(font, width):
    font["post"].isFixedPitch = 1
    os2 = font["OS/2"]
    os2.xAvgCharWidth = width
    os2.panose.bProportion = 9           # monospaced
    os2.recalcUnicodeRanges(font)
    font["hhea"].advanceWidthMax = width
    gasp = newTable("gasp")
    gasp.version = 1
    gasp.gaspRange = {0xFFFF: 0x000A}    # sans hinting : lissage partout
    font["gasp"] = gasp


def walk_anchors(font, fn):
    """Applique `fn(anchor, glyph)` à toutes les ancres d'accents (GPOS)."""
    for lookup in font["GPOS"].table.LookupList.Lookup:
        for st in lookup.SubTable:
            st = getattr(st, "ExtSubTable", st)
            t = type(st).__name__
            if t == "MarkBasePos":
                for g, rec in zip(st.MarkCoverage.glyphs, st.MarkArray.MarkRecord):
                    fn(rec.MarkAnchor, g)
                for g, rec in zip(st.BaseCoverage.glyphs, st.BaseArray.BaseRecord):
                    for a in rec.BaseAnchor:
                        fn(a, g)
            elif t == "MarkLigPos":
                for g, rec in zip(st.MarkCoverage.glyphs, st.MarkArray.MarkRecord):
                    fn(rec.MarkAnchor, g)
                for g, lig in zip(st.LigatureCoverage.glyphs, st.LigatureArray.LigatureAttach):
                    for comp in lig.ComponentRecord:
                        for a in comp.LigatureAnchor:
                            fn(a, g)
            elif t == "MarkMarkPos":
                for g, rec in zip(st.Mark1Coverage.glyphs, st.Mark1Array.MarkRecord):
                    fn(rec.MarkAnchor, g)
                for g, rec in zip(st.Mark2Coverage.glyphs, st.Mark2Array.Mark2Record):
                    for a in rec.Mark2Anchor:
                        fn(a, g)


def italicize(font, weight):
    """Oblique de la graisse : contours et ancres inclinés autour du milieu
    de la cellule, semi-graphiques (`*.term`) laissés droits, noms et
    drapeaux d'italique."""
    t = math.tan(math.radians(ITALIC_ANGLE))
    hhea = font["hhea"]
    cy = (hhea.ascent + hhea.descent) / 2
    gs = font.getGlyphSet()
    glyf, hmtx = font["glyf"], font["hmtx"]
    new = {}
    for name in font.getGlyphOrder():
        if name.endswith(".term"):
            continue
        rec = DecomposingRecordingPen(gs)
        gs[name].draw(rec)
        pen = TTGlyphPen(None)
        rec.replay(TransformPen(pen, (1, 0, t, 1, -t * cy, 0)))
        g = pen.glyph()
        g.recalcBounds(None)
        new[name] = g
    for name, g in new.items():
        glyf[name] = g
        adv, _ = hmtx[name]
        hmtx[name] = (adv, g.xMin if g.numberOfContours else 0)

    def skew(anchor, _glyph):
        if anchor is not None:
            anchor.XCoordinate = round(anchor.XCoordinate + (anchor.YCoordinate - cy) * t)

    walk_anchors(font, skew)
    font["post"].italicAngle = -ITALIC_ANGLE
    hhea.caretSlopeRise = 1000
    hhea.caretSlopeRun = round(1000 * t)
    os2 = font["OS/2"]
    os2.fsSelection = (os2.fsSelection & ~0x40) | 0x01
    font["head"].macStyle |= 0x02
    ribbi = weight in ("Regular", "Bold")
    style = "Italic" if weight == "Regular" else f"{weight} Italic"
    ps = "Italic" if weight == "Regular" else f"{weight}Italic"
    for rec in font["name"].names:
        s = rec.toUnicode()
        if rec.nameID == 2:
            s = "Bold Italic" if weight == "Bold" else "Italic"
        elif rec.nameID == 4:
            s = f"Mindlog Terminal {style}"
        elif rec.nameID in (3, 6):
            s = s.replace(f"MindlogTerminal-{weight}", f"MindlogTerminal-{ps}")
        elif rec.nameID == 17:
            s = style
        rec.string = s
    if not ribbi and not font["name"].getName(17, 3, 1, 0x409):
        font["name"].setName(style, 17, 3, 1, 0x409)


def save(font, out_dir, base):
    ttf = os.path.join(out_dir, "ttf", base)
    font.save(ttf)
    woff2_dir = os.path.join(out_dir, "woff2")
    subprocess.run(["woff2_compress", ttf], check=True, capture_output=True)
    os.replace(ttf[:-4] + ".woff2", os.path.join(woff2_dir, base[:-4] + ".woff2"))


def build(src, out_dir, width):
    font = TTFont(src)
    stem = stem_width(font)
    strip_features_and_hinting(font)
    transforms = monospace(font, width, stem)
    fix_anchors(font, transforms)
    n_semi = add_semigraphics(font, width, stem)
    rename(font, width, f"terminal mono {width}/{font['head'].unitsPerEm}")
    set_mono_flags(font, width)
    base = os.path.basename(src).replace("Mindlog-", "MindlogTerminal-")
    save(font, out_dir, base)
    squeezed = sum(1 for s, _ in transforms.values() if s < 1)
    print(f"{base}: fût {stem}, {squeezed} glyphes resserrés, {n_semi} semi-graphiques")
    weight = base[len("MindlogTerminal-"):-4]
    italic = TTFont(os.path.join(out_dir, "ttf", base))
    italicize(italic, weight)
    ibase = "MindlogTerminal-Italic.ttf" if weight == "Regular" else f"MindlogTerminal-{weight}Italic.ttf"
    save(italic, out_dir, ibase)
    print(f"{ibase}: oblique {ITALIC_ANGLE:g}°")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("src_dir", help="dossier des TTF Mindlog")
    ap.add_argument("out_dir", help="dossier de sortie (ttf/ et woff2/ y sont créés)")
    ap.add_argument("--width", type=int, default=1229, help="chasse de cellule (UPM 2048, défaut 0,6 em)")
    a = ap.parse_args()
    for sub in ("ttf", "woff2"):
        os.makedirs(os.path.join(a.out_dir, sub), exist_ok=True)
    for w in WEIGHTS:
        build(os.path.join(a.src_dir, f"Mindlog-{w}.ttf"), a.out_dir, a.width)


if __name__ == "__main__":
    sys.exit(main())
