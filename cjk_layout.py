"""Prepare a static WenKai component and its layout rules for Maple's CJK merger."""

from collections import defaultdict
from copy import copy
from re import fullmatch
import unicodedata
from math import ceil
from fontTools.pens.freetypePen import FreeTypePen
from math import radians, tan

from fontTools.fontBuilder import FontBuilder
from fontTools.misc.roundTools import otRound
from fontTools.ttLib.tables._g_l_y_f import Glyph, GlyphCoordinates
from fontTools.ttLib.tables.ttProgram import Program
from punctuation import CONTACT_SIGNS, dash_context, fit_ink, punctuation_anchors


def feature_subtables(font, tag, feature):
    table = font[tag].table
    indices = sorted({i for record in table.FeatureList.FeatureRecord
                      if record.FeatureTag == feature for i in record.Feature.LookupListIndex})
    for i in indices:
        lookup = table.LookupList.Lookup[i]
        if lookup.LookupType != 1 or lookup.LookupFlag:
            raise ValueError(f"Review updated WenKai {tag} {feature} lookup {i}")
        yield from lookup.SubTable


def ink_contact(left, right, step):
    """Compare filled outlines within their shared strip at four design units/pixel."""
    xmin, xmax = max(left.xMin, right.xMin+step), min(left.xMax, right.xMax+step)
    ymin, ymax = max(left.yMin, right.yMin), min(left.yMax, right.yMax)
    if xmin >= xmax or ymin >= ymax:
        return False
    masks = []
    for glyph, offset in ((left, 0), (right, step)):
        pen = FreeTypePen(None)
        glyph.draw(pen, None)
        pixels, _ = pen.buffer(ceil((xmax-xmin)/4), ceil((ymax-ymin)/4),
                               (.25, 0, 0, .25, (offset-xmin)/4, -ymin/4))
        masks.append(pixels)
    return any(a >= 96 and b >= 96 for a,b in zip(*masks))


def relieve_edges(glyph, width, left=True, right=True):
    # Only move points within the outer eighth of the cell.
    band = width / 8
    for i,(x,y) in enumerate(glyph.coordinates):
        if left and x < band and glyph.xMin < 2:
            x = 2 + (x-glyph.xMin)*(band-2)/(band-glyph.xMin)
        elif right and x > width-band and glyph.xMax > width-2:
            x = width-2 - (glyph.xMax-x)*(band-2)/(glyph.xMax-width+band)
        glyph.coordinates[i] = otRound(x), y
    glyph.recalcBounds(None)


def band_profile(glyph, y0=-200, y1=1000, nbands=24):
    """Measure horizontal ink bounds across vertical bands at 4 design units/pixel."""
    xmin, xmax = glyph.xMin, glyph.xMax
    ymin, ymax = max(y0, glyph.yMin), min(y1, glyph.yMax)
    lefts, rights = [None] * nbands, [None] * nbands
    if xmin >= xmax or ymin >= ymax:
        return lefts, rights
    step = 4
    w, h = ceil((xmax - xmin) / step), ceil((ymax - ymin) / step)
    pen = FreeTypePen(None)
    glyph.draw(pen, None)
    buf, _ = pen.buffer(w, h, (1 / step, 0, 0, 1 / step, -xmin / step, -ymin / step))
    band_h = (y1 - y0) / nbands
    for r in range(h):
        y = ymax - (r + 0.5) * step
        b = int((y - y0) // band_h)
        if not (0 <= b < nbands):
            continue
        row = buf[r * w:(r + 1) * w]
        first = last = None
        for c, val in enumerate(row):
            if val >= 96:
                if first is None:
                    first = c
                last = c
        if first is not None:
            lx, rx = xmin + first * step, xmin + (last + 1) * step
            if lefts[b] is None or lx < lefts[b]:
                lefts[b] = lx
            if rights[b] is None or rx > rights[b]:
                rights[b] = rx
    return lefts, rights


def compose_kana(base_glyph, mark_glyph, width, upm):
    """Combine a WenKai kana outline and voiced/semi-voiced mark inside the cell."""
    margin = otRound((0.02 if width <= 700 else 0.03) * upm)
    dx_mark = width - margin - mark_glyph.xMax
    mark_glyph.coordinates.translate((dx_mark, 0))
    mark_glyph.recalcBounds(None)
    top_x = max((x for x, y in base_glyph.coordinates if y >= 0.55 * upm), default=base_glyph.xMax)
    gap = mark_glyph.xMin - top_x
    min_gap = otRound((0.012 if width <= 700 else 0.02) * upm)
    if gap < min_gap and base_glyph.xMin > margin:
        shift = min(min_gap - gap, base_glyph.xMin - margin)
        base_glyph.coordinates.translate((-shift, 0))
        base_glyph.recalcBounds(None)
    combined = Glyph()
    combined.numberOfContours = base_glyph.numberOfContours + mark_glyph.numberOfContours
    combined.coordinates = GlyphCoordinates([*base_glyph.coordinates, *mark_glyph.coordinates])
    offset = len(base_glyph.coordinates)
    combined.endPtsOfContours = [*base_glyph.endPtsOfContours, *(e + offset for e in mark_glyph.endPtsOfContours)]
    combined.flags = bytearray([*base_glyph.flags, *mark_glyph.flags])
    combined.program = Program()
    combined.program.fromBytecode([])
    combined.recalcBounds(None)
    return combined


def prepare_component(path, core, donor, template, outlines, rules, profile, italic_angle,
                      contextual_ellipsis, dash_mode):
    western = core.getBestCmap()
    source = donor.getBestCmap()
    reference = template.getBestCmap()
    unit = core["hmtx"][western[48]][0]
    upm = core["head"].unitsPerEm
    full = unit * profile["cells"]
    preserve = profile["preserve_aspect"]
    outlines.calibrate(core, full, preserve)
    order = set(core.getGlyphOrder())
    glyphs, metrics, vertical, cmap, donor_cps = {}, {}, {}, {}, {}
    by_source = defaultdict(set)
    sy = upm / donor["head"].unitsPerEm
    skew = tan(radians(italic_angle))
    vert_subtables = list(feature_subtables(donor, "GSUB", "vert"))
    anchors, contact_signs = {}, set()
    if profile["cells"] == 1:
        anchors = punctuation_anchors(source, vert_subtables)
        contact_signs = {source[ord(c)] for c in CONTACT_SIGNS if ord(c) in source}
        natural = copy(outlines)
        natural.profile_stem = natural.source_stem * natural.y_scale + natural.weight_delta
        natural.calibrate(core, 2 * unit, True)

    def store(name, glyph, width, origin, height):
        if skew and glyph.numberOfContours:
            for i, (x, y) in enumerate(glyph.coordinates):
                glyph.coordinates[i] = otRound(x + skew * (y - 0.38 * upm)), y
            glyph.recalcBounds(None)
        glyphs[name] = glyph
        metrics[name] = width, getattr(glyph, "xMin", 0)
        vertical[name] = otRound(height), otRound(origin) - getattr(glyph, "yMax", 0)

    def import_wenkai(src, width, name=None, centered=False):
        name = name or f"tg.{src}.{width}"
        if name not in glyphs:
            glyph, _ = outlines.glyph(src, width, full, preserve)
            margin = 0
            if src in anchors and width == full:
                side, contact = anchors[src]
                margin = otRound(0.012 * upm) if contact else 0
                old = glyph
                glyph, _ = natural.glyph(src, 2 * unit, 2 * unit, True)
                fit_ink(glyph, old, width, side, margin)
            elif src in contact_signs and (glyph.xMin < 0 or glyph.xMax > width):
                fit_ink(glyph, glyph, width, "center", otRound(0.008 * upm))
            if centered and glyph.numberOfContours:
                glyph.coordinates.translate((otRound((width - glyph.xMin - glyph.xMax) / 2),
                                             otRound(0.38 * upm - (glyph.yMin + glyph.yMax) / 2)))
                glyph.recalcBounds(None)
            advance, tsb = donor["vmtx"][src]
            origin = getattr(donor["glyf"][src], "yMax", 0) + tsb
            if src in {source.get(cp) for cp in range(0x302A, 0x302E)} and glyph.numberOfContours:
                shift = min(0, core["hhea"].ascent-glyph.yMax) + max(0, core["hhea"].descent-glyph.yMin)
                glyph.coordinates.translate((0, shift))
                glyph.recalcBounds(None)
            store(name, glyph, width, origin * sy, advance * sy)
            if skew and (src in anchors or src in contact_signs) and (
                    glyph.xMin < margin or glyph.xMax > width - margin):
                fit_ink(glyph, glyph, width, "center", margin)
                metrics[name] = width, glyph.xMin
                vertical[name] = otRound(advance * sy), otRound(origin * sy) - glyph.yMax
        return name

    for cp, src in source.items():
        if any(lo <= cp <= hi for lo, hi in rules):
            width = full if donor["hmtx"][src][0] else 0
            name = reference.get(cp)
            name = import_wenkai(src, width, name if name not in order else None)
            cmap[cp] = name
            donor_cps[cp] = width

    # The upstream CN feature source references named numerals, punctuation
    # alternates and kana ligatures from its small feature base.
    reverse = {name: cp for cp, name in reference.items()}
    original_full = template["hmtx"][reference[0x3000]][0]
    special = {western[cp] + ".full": cp for cp in (0x2018, 0x2019, 0x201c, 0x201d, 0x2014, 0x2026)}
    for name in template.getGlyphOrder():
        if name in order or name in glyphs:
            continue
        cp = reverse.get(name)
        native_width = template["hmtx"][name][0]
        width = unit if 2 * native_width == original_full else full
        if name in special or name.endswith(".tw"):
            base_cp = special[name] if name in special else reverse[name[:-3]]
            import_wenkai(source[base_cp], full, name, centered=name.endswith(".tw"))
            by_source[source[base_cp]].add(name)
        elif (match := fullmatch(r"uni([0-9A-Fa-f]{4})\.full", name)):
            base_cp = int(match[1], 16)
            import_wenkai(source[base_cp], width, name)
            if profile["cells"] == 1 and (0x2460 <= base_cp <= 0x24FF or 0x2776 <= base_cp <= 0x2793):
                # Keep the circle and its contents in proportion, also in cv95.
                g, _ = natural.glyph(source[base_cp], 2*unit, 2*unit, True)
                fit_ink(g, glyphs[name], width, "center", otRound(.012*upm))
                advance, tsb = donor["vmtx"][source[base_cp]]
                store(name,g,width,(getattr(donor["glyf"][source[base_cp]],"yMax",0)+tsb)*sy,advance*sy)
        elif cp in source:
            import_wenkai(source[cp], width if donor["hmtx"][source[cp]][0] else 0, name)
        else:
            # Drop template-only glyphs not referenced by Maple FEA; compose
            # the 23 decomposed kana ligatures from WenKai outlines.
            if cp in (0x302F, 0x3031, 0x3032):
                continue
            kana = fullmatch(r"uni(30[0-9A-F]{2})(309[9A])", name)
            composed = unicodedata.normalize("NFC", "".join(chr(int(h,16)) for h in kana.groups())) if kana else ""
            if len(composed) == 1 and ord(composed) in source:
                import_wenkai(source[ord(composed)], width, name)
            elif kana:
                base_cp, mark_cp = int(kana[1], 16), int(kana[2], 16)
                base_g, _ = outlines.glyph(source[base_cp], width, full, preserve)
                mark_g, _ = outlines.glyph(source[mark_cp], width, full, preserve)
                combined = compose_kana(base_g, mark_g, width, upm)
                advance, tsb = donor["vmtx"][source[base_cp]]
                origin = getattr(donor["glyf"][source[base_cp]], "yMax", 0) + tsb
                store(name, combined, width, origin * sy, advance * sy)
            else:
                raise ValueError(f"Review unassigned CJK template glyph: {name}")
        if cp is not None and cp not in western:
            cmap.setdefault(cp, name)

    final_cmap = western | cmap
    for cp, src in source.items():
        if cp in final_cmap:
            by_source[src].add(final_cmap[cp])
    vertical_map = {}
    shared_punctuation = {source[cp] for cp in special.values()}
    for sub in vert_subtables:
        for src, target in sub.mapping.items():
            for name in by_source.get(src, ()):
                width = metrics[name][0] if name in metrics else core["hmtx"][name][0]
                if src in shared_punctuation:
                    width = full
                vertical_map[name] = import_wenkai(target, width)

    dash_rules = ""
    vertical_dash = import_wenkai(source[0xFE31], full)
    for name in (western[0x2014], western[0x2014]+".full"):
        vertical_map[name] = vertical_dash
    if dash_mode != "disable":
        dash = western[0x2014] + ".full"
        src = source[0x2014]
        base, _ = outlines.glyph(src, full, full, preserve)
        if profile["cells"] == 1 and (base.xMin < 3 or base.xMax > full - 3):
            for i, (x, y) in enumerate(base.coordinates):
                base.coordinates[i] = max(3, min(full - 3, x)), y
            base.recalcBounds(None)
            if dash in glyphs:
                for i, (x, y) in enumerate(glyphs[dash].coordinates):
                    glyphs[dash].coordinates[i] = max(3, min(full - 3, x)), y
                glyphs[dash].recalcBounds(None)
                metrics[dash] = full, glyphs[dash].xMin
        parts, dash_rules = dash_context(dash, base, full, dash_mode)
        height, tsb = donor["vmtx"][src]
        origin = donor["glyf"][src].yMax + tsb
        for name, glyph in parts.items():
            store(name, glyph, full, origin * sy, height * sy)
            vertical_map[name] = vertical_map.get(dash, dash)
    vert = [f"sub {name} by {target};" for name, target in sorted(vertical_map.items())]
    position = []
    for sub in feature_subtables(donor, "GPOS", "vert"):
        for i, src in enumerate(sub.Coverage.glyphs):
            value = sub.Value if sub.Format == 1 else sub.Value[i]
            v = [otRound(getattr(value, key, 0) * scale) for key, scale in
                 (("XPlacement", full/donor["head"].unitsPerEm), ("YPlacement", sy),
                  ("XAdvance", full/donor["head"].unitsPerEm), ("YAdvance", sy))]
            for name in sorted(by_source.get(src, ())):
                position.append(f"pos {name} <{' '.join(map(str, v))}>;")

    # A contextual lookup replaces each member of an adjacent ellipsis pair.
    ell = western[0x2026]
    feature = dash_rules + "feature vert {\n" + "\n".join(vert + position) + "\n} vert;\n"
    if contextual_ellipsis:
        feature += (f"lookup TGCenter {{ sub {ell} by {ell}.full; }} TGCenter;\n"
                    f"feature calt {{ sub {ell}' lookup TGCenter {ell}; "
                    f"sub [{ell} {ell}.full] {ell}' lookup TGCenter; }} calt;\n")
    uvs = []
    for table in donor["cmap"].tables:
        if table.format == 14:
            for selector, entries in table.uvsDict.items():
                for cp, name in entries:
                    if cp in donor_cps:
                        uvs.append((cp, selector, import_wenkai(name, donor_cps[cp]) if name else None))

    collision_stats = {"overhang": 0, "left_adjusted": 0, "right_adjusted": 0,
                       "adjusted_count": 0, "adjusted_sample": []}
    if profile["cells"] == 1:
        han = {n for cp,n in cmap.items() if unicodedata.name(chr(cp), "").startswith("CJK ")}
        han.update(n for cp,sel,n in uvs if n and cmap.get(cp) in han)
        overhanging = [n for n in sorted(han)
                       if glyphs[n].numberOfContours and (glyphs[n].xMin < 0 or glyphs[n].xMax > full)]
        collision_stats["overhang"] = len(overhanging)
        if not skew and overhanging:
            max_r_over = max((glyphs[n].xMax - full for n in overhanging if glyphs[n].xMax > full), default=0)
            max_l_over = max((-glyphs[n].xMin for n in overhanging if glyphs[n].xMin < 0), default=0)
            profiles_l, profiles_r = {}, {}
            min_L, max_R = [full] * 24, [0] * 24
            for n in sorted(han):
                g = glyphs[n]
                if not g.numberOfContours:
                    continue
                need_l = g.xMin < max_r_over + 2
                need_r = g.xMax > full - max_l_over - 2
                if not (need_l or need_r or g.xMin < 0 or g.xMax > full):
                    continue
                L, R = band_profile(g)
                if g.xMin < 0:
                    profiles_l[n] = L
                if g.xMax > full:
                    profiles_r[n] = R
                if need_l:
                    for b in range(24):
                        if L[b] is not None and L[b] < min_L[b]:
                            min_L[b] = L[b]
                if need_r:
                    for b in range(24):
                        if R[b] is not None and R[b] > max_R[b]:
                            max_R[b] = R[b]
            l_adj, r_adj = set(), set()
            for n in overhanging:
                g = glyphs[n]
                need_left = g.xMin < 0 and any(
                    profiles_l[n][b] is not None and profiles_l[n][b] < 0
                    and max_R[b] - profiles_l[n][b] > full for b in range(24))
                need_right = g.xMax > full and any(
                    profiles_r[n][b] is not None and profiles_r[n][b] > full
                    and profiles_r[n][b] - min_L[b] > full for b in range(24))
                if need_left or need_right:
                    relieve_edges(g, full, left=need_left, right=need_right)
                    metrics[n] = full, g.xMin
                    if need_left:
                        l_adj.add(n)
                    if need_right:
                        r_adj.add(n)
            for sample in ("承视天囊警鬱", "工程标注尺寸", "十田国", "轴承座剖视图", "鬱囊警", "承H承", "承，承"):
                for a,b in zip(sample, sample[1:]):
                    pair = [final_cmap[ord(c)] for c in (a,b)]
                    inks = [glyphs[n] if n in glyphs else core["glyf"][n] for n in pair]
                    if all(g.numberOfContours > 0 for g in inks) and ink_contact(*inks, full):
                        for n in han.intersection(pair):
                            if n not in l_adj | r_adj:
                                relieve_edges(glyphs[n], full)
                                metrics[n] = full, glyphs[n].xMin
                                r_adj.add(n)
            adjusted = l_adj | r_adj
            collision_stats.update(
                left_adjusted=len(l_adj), right_adjusted=len(r_adj),
                adjusted_count=len(adjusted), adjusted_sample=sorted(adjusted)[:40]
            )

    # Glyph names are the contract with upstream FEA and must survive this save.
    glyphs[".notdef"] = Glyph()
    metrics[".notdef"] = (unit, 0)
    fb = FontBuilder(upm, isTTF=True)
    fb.setupGlyphOrder([".notdef", *(n for n in glyphs if n != ".notdef")])
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=core["hhea"].ascent, descent=core["hhea"].descent)
    fb.setupNameTable({"familyName": "Tiangong Component", "styleName": "Regular"})
    fb.setupOS2()
    fb.setupPost()
    fb.save(path)
    return cmap, donor_cps, uvs, vertical, vertical_map, feature, collision_stats
