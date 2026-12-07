"""Prepare a static WenKai component and its layout rules for Maple's CJK merger."""

from collections import defaultdict
from copy import copy
from math import radians, tan

from fontTools.fontBuilder import FontBuilder
from fontTools.misc.roundTools import otRound
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib.tables._g_l_y_f import Glyph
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
            store(name, glyph, width, origin * sy, advance * sy)
            if skew and (src in anchors or src in contact_signs) and (
                    glyph.xMin < margin or glyph.xMax > width - margin):
                fit_ink(glyph, glyph, width, "center", margin)
                metrics[name] = width, glyph.xMin
                vertical[name] = otRound(advance * sy), otRound(origin * sy) - glyph.yMax
        return name

    for cp, src in source.items():
        if any(lo <= cp <= hi for lo, hi in rules) or (cp == 0x2300 and cp not in western):
            width = (unit if cp == 0x2300 else full) if donor["hmtx"][src][0] else 0
            name = reference.get(cp)
            name = import_wenkai(src, width, name if name not in order else None)
            cmap[cp] = name
            donor_cps[cp] = width

    # The upstream CN feature source references named numerals, punctuation
    # alternates and kana ligatures from its small feature base.
    reverse = {name: cp for cp, name in reference.items()}
    original_full = template["hmtx"][reference[0x3000]][0]
    special = {western[cp] + ".full": cp for cp in (0x2018, 0x2019, 0x201c, 0x201d, 0x2014, 0x2026)}
    template_set = template.getGlyphSet()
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
        elif cp in source and cp not in western:
            import_wenkai(source[cp], width, name)
        else:
            recording = DecomposingRecordingPen(template_set)
            template_set[name].draw(recording)
            pen = TTGlyphPen(None)
            recording.replay(TransformPen(pen, (width/native_width, 0, 0,
                              upm/template["head"].unitsPerEm, 0, 0)))
            glyph = pen.glyph()
            glyph.recalcBounds(None)
            store(name, glyph, width, 0.88 * upm, upm)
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
    if profile["cells"] == 2 and dash_mode != "disable":
        dash = western[0x2014] + ".full"
        src = source[0x2014]
        base, _ = outlines.glyph(src, full, full, preserve)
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
                    f"feature calt {{ sub {ell}' lookup TGCenter {ell}' lookup TGCenter; }} calt;\n")
    uvs = []
    for table in donor["cmap"].tables:
        if table.format == 14:
            for selector, entries in table.uvsDict.items():
                for cp, name in entries:
                    if cp in donor_cps:
                        uvs.append((cp, selector, import_wenkai(name, donor_cps[cp]) if name else None))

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
    return cmap, donor_cps, uvs, vertical, vertical_map, feature
