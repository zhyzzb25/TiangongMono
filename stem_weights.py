"""Calibrate static Maple instances and adjust WenKai outlines in font units."""

from ctypes import byref
from io import BytesIO
from statistics import mean

import freetype as ft
from fontTools import subset
from fontTools.misc.roundTools import otRound
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._g_l_y_f import Glyph, GlyphCoordinates
from fontTools.ttLib.tables.ttProgram import Program
from fontTools.varLib.instancer import instantiateVariableFont

from measure_stems import measure_glyph


def stem(font, char, location=None):
    gs = font.getGlyphSet(location=location)
    upm = font["head"].unitsPerEm
    measured = measure_glyph(gs, font.getBestCmap()[ord(char)], char, upm)
    return mean(measured["vertical_stems"]) * 1000 / upm


def choose_axes(vf_paths, targets):
    probes = []
    for path in vf_paths:
        font = TTFont(path)
        sub = subset.Subsetter()
        sub.populate(text="H")
        sub.subset(font)
        probes.append(font)
    upright = probes[0]
    axis = next(a for a in upright["fvar"].axes if a.axisTag == "wght")
    limits = int(axis.minValue), int(axis.maxValue)
    result = {}
    for target in targets:
        low, high = limits
        while high - low > 1:
            mid = (low + high) // 2
            if stem(upright, "H", {"wght": mid}) < target:
                low = mid
            else:
                high = mid
        scores = []
        for w in range(max(limits[0], low-10), min(limits[1], high+10)+1):
            errors = []
            for probe in probes:
                data = BytesIO()
                instantiateVariableFont(probe, {"wght": w}).save(data)
                data.seek(0)
                with TTFont(data) as static:
                    errors.append(abs(stem(static, "H") - target))
            scores.append((errors[0], errors[1], abs(stem(upright, "H", {"wght": w})-target), w))
        *_, weight = min(scores)
        result[target] = weight
    for font in probes:
        font.close()
    return result


class WenKaiOutlines:
    """Apply spacing and directional weight corrections to unhinted curves."""

    def __init__(self, path, font, output_upm, double_stem, profile_stem, source_stem):
        self.face = ft.Face(str(path))
        self.face.set_pixel_sizes(0, font["head"].unitsPerEm)
        self.font = font
        self.y_scale = output_upm / font["head"].unitsPerEm
        # Targets and reference measurements are expressed in thousandths of an em.
        self.source_stem = source_stem * font["head"].unitsPerEm / 1000
        self.weight_delta = (double_stem - source_stem) * output_upm / 1000
        self.profile_stem = profile_stem * output_upm / 1000
        self.full_stem_adjustment = 0.0
        self.rounding_phase = 0.0

    def glyph(self, name, width, full, preserve_aspect):
        advance = self.font["hmtx"][name][0]
        upm = self.font["head"].unitsPerEm
        sx = width / advance if advance else full / upm
        if preserve_aspect:
            sx = min(sx, self.y_scale)
        inset = (width - advance*sx) / 2
        if advance == 0 and preserve_aspect:
            inset -= (full - upm*sx) / 2
        # Half-width symbols keep their natural stem before applying the weight.
        full_glyph = advance == 0 or (advance >= 0.9*upm and width == full)
        if full_glyph:
            inset += self.rounding_phase
        desired = (self.profile_stem + self.full_stem_adjustment if full_glyph
                   else self.source_stem*self.y_scale + self.weight_delta)
        dx = desired - self.source_stem*sx
        dy = self.weight_delta

        self.face.load_glyph(self.font.getGlyphID(name), ft.FT_LOAD_NO_HINTING | ft.FT_LOAD_NO_BITMAP)
        outline = self.face.glyph.outline
        glyph = Glyph()
        glyph.numberOfContours = outline.n_contours
        if not outline.n_points:
            return glyph, (width, 0)
        native = byref(outline._FT_Outline)
        matrix = ft.FT_Matrix(otRound(sx*65536), 0, 0, otRound(self.y_scale*65536))
        ft.FT_Outline_Transform(native, byref(matrix))
        if dx or dy:
            err = ft.FT_Outline_EmboldenXY(native, otRound(dx*64), otRound(dy*64))
            if err:
                raise ValueError(f"FreeType outline error {err} for {name}")
        # FreeType expands to the right and upwards. Recenter the expansion.
        glyph.coordinates = GlyphCoordinates([
            (otRound(x/64 + inset - dx/2), otRound(y/64 - dy/2)) for x, y in outline.points
        ])
        glyph.endPtsOfContours = outline.contours
        glyph.flags = bytearray(tag & 1 for tag in outline.tags)
        # Two identical on-curve points delimit a zero-length straight edge.
        # Preserve off-curve controls and contour start/end conventions.
        keep, ends, start = [], [], 0
        for end in glyph.endPtsOfContours:
            for i in range(start, end+1):
                if (start < i < end and glyph.flags[i-1] and glyph.flags[i]
                        and glyph.coordinates[i] == glyph.coordinates[i-1]):
                    continue
                keep.append(i)
            ends.append(len(keep)-1)
            start = end+1
        if len(keep) != len(glyph.coordinates):
            glyph.coordinates = GlyphCoordinates([glyph.coordinates[i] for i in keep])
            glyph.flags = bytearray(glyph.flags[i] for i in keep)
            glyph.endPtsOfContours = ends
        glyph.program = Program()
        glyph.program.fromBytecode([])
        glyph.recalcBounds(None)
        return glyph, (width, glyph.xMin)

    def calibrate(self, probe_font, full, preserve_aspect):
        cp = ord("十")
        name = self.font.getBestCmap()[cp]
        # Correct for integer rounding on the actual reference outline. Apply
        # the same correction to the entire full-width class.
        ticks = [0, *[s*n for n in range(1, 17) for s in (1, -1)]]
        # A stem centered on an integer can jump two units when both edges
        # round outwards. A quarter-unit phase also permits the odd widths.
        for phase in (0.0, 0.25):
            self.rounding_phase = phase
            for tick in ticks:
                self.full_stem_adjustment = tick/8
                glyph, metrics = self.glyph(name, full, full, preserve_aspect)
                probe_font["glyf"]["tg.probe"] = glyph
                probe_font["hmtx"]["tg.probe"] = metrics
                measured = measure_glyph(probe_font.getGlyphSet(), "tg.probe", "十",
                                         probe_font["head"].unitsPerEm)
                if abs(measured["vertical_stems"][0] - otRound(self.profile_stem)) <= 0.05:
                    return
        raise ValueError(f"Cannot calibrate 十 to {self.profile_stem}")
