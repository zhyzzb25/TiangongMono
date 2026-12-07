"""Build static engineering symbols from Iosevka and space Maple's math dots."""

from ctypes import byref
from statistics import median

import freetype as ft
import uharfbuzz as hb
from fontTools.misc.roundTools import otRound
from fontTools.pens.recordingPen import RecordingPen
from fontTools.ttLib.tables._g_l_y_f import Glyph, GlyphCoordinates
from fontTools.ttLib.tables.ttProgram import Program
from fontTools.ttLib import TTFont

from measure_stems import SlicePen


SIGNS = "⏥⌭⌖⌓⌒⌯⌰⟂⌴⌵"


def space_math_dots(font, unit):
    name = font.getBestCmap()[0x22EF]
    old = font["glyf"][name]
    coords, ends, flags = old.getCoordinates(font["glyf"])
    if len(ends) != 3:
        raise ValueError("Review the updated Maple U+22EF contours")
    contours = []
    start = 0
    for end in ends:
        points = coords[start:end+1]
        contours.append((min(x for x, y in points), points, flags[start:end+1]))
        start = end+1
    _, points, tags = sorted(contours)[1]
    g = Glyph()
    g.numberOfContours = 3
    step = otRound(unit / 3)
    g.coordinates = GlyphCoordinates([(x+dx, y) for dx in (-step, 0, step) for x, y in points])
    g.endPtsOfContours = [len(points)*i-1 for i in (1, 2, 3)]
    g.flags = tags*3
    g.removeHinting()
    g.recalcBounds(None)
    font["glyf"][name] = g
    font["hmtx"][name] = unit, g.xMin
    return (g.yMin + g.yMax) / 2


def section(glyph, char):
    pen = RecordingPen()
    glyph.draw(pen, None)
    x, y, X, Y = glyph.xMin, glyph.yMin, glyph.xMax, glyph.yMax
    if char in "⌴⟂m":
        level = y + (Y-y) * (0.25 if char == "m" else 0.60)
        line = [(x-2, level), (X+2, level)]
    else:
        fraction = 0.06 if char == "⌖" else 0.50
        level = x + (X-x)*fraction
        line = [(level, y-2), (level, Y+2)]
    # The probes cross disjoint strokes. Pair boundary intersections directly;
    # a winding test at a symmetric counter's midpoint can hit a curve vertex.
    slicer = SlicePen(line)
    pen.replay(slicer)
    cuts = sorted(slicer.crossings)
    if not cuts or len(cuts) % 2:
        raise ValueError(f"No stroke at the reference section of {char}")
    spans = [b-a for a,b in zip(cuts[::2],cuts[1::2])]
    return median(spans) if char == "m" else min(spans)


def outline(face, gid, sx, sy, dx=0, dy=0):
    face.load_glyph(gid, ft.FT_LOAD_NO_HINTING | ft.FT_LOAD_NO_BITMAP)
    curve = face.glyph.outline
    native = byref(curve._FT_Outline)
    matrix = ft.FT_Matrix(otRound(sx*65536), 0, 0, otRound(sy*65536))
    ft.FT_Outline_Transform(native, byref(matrix))
    if ft.FT_Outline_EmboldenXY(native, otRound(dx*64), otRound(dy*64)):
        raise ValueError("Cannot adjust source outline")
    g = Glyph()
    g.numberOfContours = curve.n_contours
    g.coordinates = GlyphCoordinates([(otRound(x/64), otRound(y/64)) for x, y in curve.points])
    g.endPtsOfContours = curve.contours
    g.flags = bytearray(f & 1 for f in curve.tags)
    g.program = Program()
    g.program.fromBytecode([])
    g.recalcBounds(None)
    return g


def calibrate(face, gid, sx, sy, char, target):
    correction = 0
    candidates = []
    for _ in range(10):
        g = outline(face, gid, sx, sy, correction, 0 if char == "m" else correction)
        error = target - section(g, char)
        candidates.append((abs(error), g))
        if abs(error) <= 0.75:
            break
        correction += error * (0.70 if char == "⌵" else 1)
    error, best = min(candidates, key=lambda pair: pair[0])
    if error > 2:
        raise ValueError(f"Review {char} stroke: target {target:.1f}, error {error:.1f}")
    return best


def move(g, dx, dy):
    g.coordinates.translate((otRound(dx), otRound(dy)))
    g.recalcBounds(None)


def create_symbols(iso, path, maple_upright, cell, cells, upm, axis, unit_stem):
    face = ft.Face(str(path))
    source_upm = iso["head"].unitsPerEm
    face.set_pixel_sizes(0, source_upm)
    em = upm / 1000
    width = cell*cells
    glyphs, measurements = {}, {}
    for char in SIGNS:
        wide = iso.getBestCmap()[ord(char)]
        def geometry(name, box, scale):
            g = iso["glyf"][name]
            factor = min(scale, (box-72*em)/(g.xMax-g.xMin), 690*em/(g.yMax-g.yMin))
            return iso.getGlyphID(name), factor
        gid, factor = geometry(wide, 2*cell, upm/source_upm)
        g = outline(face, gid, factor, factor)
        target = section(g, char)
        before = target
        if cells == 1:
            narrow = wide.replace(".WWID", ".NWID")
            ratio = cell/iso["hmtx"][narrow][0] if narrow != wide else upm/source_upm
            gid, factor = geometry(narrow, width, ratio)
            before = section(outline(face, gid, factor, factor), char)
            g = calibrate(face, gid, factor, factor, char, target)
        move(g, (width-g.xMin-g.xMax)/2, axis-(g.yMin+g.yMax)/2)
        glyphs[char] = g
        measurements[char] = {"before":round(before,2), "reference":round(target,2),
                              "finished":round(section(g,char),2)}

    # U+339C is a single encoded glyph. Match the stems of its two m's in both
    # families and leave enough room for all six stems in the single-cell cut.
    pitch = cell * (0.5 if cells == 1 else 0.80)
    with TTFont(maple_upright, lazy=True) as maple:
        name = maple.getBestCmap()[ord("m")]
        source_upm = maple["head"].unitsPerEm
        face = ft.Face(str(maple_upright))
        face.set_pixel_sizes(0, source_upm)
        sy = .85 * upm/source_upm
        sx = min(sy, pitch/maple["hmtx"][name][0])
        m = calibrate(face, maple.getGlyphID(name), sx, sy, "m", unit_stem*em)
    gap = otRound(pitch) - (m.xMax - m.xMin)
    if gap <= 0:
        raise ValueError("The two Maple m outlines touch in U+339C")
    measurements["㎜"] = {"source": "Maple Mono upright m", "reference": unit_stem*em,
                         "finished": round(section(m, "m"), 2), "gap": gap}
    move(m, (width-pitch-m.xMin-m.xMax)/2, 0)
    n = len(m.coordinates)
    m.coordinates.extend([(x+otRound(pitch),y) for x,y in list(m.coordinates)])
    m.endPtsOfContours += [i+n for i in m.endPtsOfContours]
    m.flags *= 2
    m.numberOfContours *= 2
    m.recalcBounds(None)
    glyphs["㎜"] = m
    for char,g in glyphs.items():
        if not (0 <= g.xMin < g.xMax <= width):
            raise ValueError(f"{char} exceeds its {width}-unit cell")
    return glyphs, measurements


def verify_engineering(path, cell, cells, measurements):
    face = hb.Font(hb.Face(path.read_bytes()))
    with TTFont(path) as font:
        cmap = font.getBestCmap()
        marks = SIGNS + "㎜"
        buf = hb.Buffer()
        buf.add_str(marks)
        buf.guess_segment_properties()
        hb.shape(face, buf)
        if [g.codepoint for g in buf.glyph_infos] != [font.getGlyphID(cmap[ord(c)]) for c in marks]:
            raise ValueError(f"Lost an engineering character in {path.name}")
        for char, pos in zip(marks, buf.glyph_positions, strict=True):
            g = font["glyf"][cmap[ord(char)]]
            if pos.x_advance != cell*cells or not 0 <= g.xMin < g.xMax <= pos.x_advance:
                raise ValueError(f"{path.name}: cell or bearings of {char}")
            if abs(section(g, char if char != "㎜" else "m")-measurements[char]["reference"]) > 2:
                raise ValueError(f"{path.name}: stroke of {char}")
        name = cmap[0x22ef]
        glyph = font["glyf"][name]
        groups = []
        start = 0
        for end in glyph.endPtsOfContours:
            groups.append(list(glyph.coordinates[start:end+1]))
            start = end+1
        if len(groups)!=3 or any([(x+otRound(cell/3),y) for x,y in a]!=b
                                 for a,b in zip(groups,groups[1:])):
            raise ValueError(f"{path.name}: math dot spacing")
        for state in (0, 1):
            buf = hb.Buffer()
            buf.add_str("⋯⋯⋯")
            buf.guess_segment_properties()
            hb.shape(face,buf,{"calt":state})
            if [(g.codepoint,p.x_advance,p.x_offset) for g,p in zip(buf.glyph_infos,buf.glyph_positions)] != [
                    (font.getGlyphID(name),cell,0)]*3:
                raise ValueError(f"{path.name}: contextual math ellipsis")
