"""Finalize static layout, presentation forms and reproducible font metadata."""

from copy import deepcopy
from ctypes import byref
import io
import unicodedata
import freetype as ft
from fontTools.fontBuilder import FontBuilder
from fontTools.misc.roundTools import otRound
from fontTools.otlLib.builder import buildLookup, buildSingleSubstSubtable
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import newTable
from fontTools.ttLib.tables import otTables as ot
from fontTools.ttLib.tables._g_l_y_f import Glyph, GlyphCoordinates
from fontTools.ttLib.tables.ttProgram import Program
from fontTools.ttLib.tables._n_a_m_e import NameRecordVisitor


def drawing(font, name, transforms):
    glyphs = font.getGlyphSet()
    recording = DecomposingRecordingPen(glyphs)
    glyphs[name].draw(recording)
    pen = TTGlyphPen(None)
    for transform in transforms:
        recording.replay(TransformPen(pen, transform))
    result = pen.glyph()
    result.recalcBounds(None)
    return result


def embolden_glyph(font, name, sx, sy, dx, dy):
    upm = font["head"].unitsPerEm
    fb = FontBuilder(upm, isTTF=True)
    fb.setupGlyphOrder([".notdef", "g"])
    fb.setupCharacterMap({})
    fb.setupGlyf({".notdef": Glyph(), "g": drawing(font, name, [(1, 0, 0, 1, 0, 0)])})
    fb.setupHorizontalMetrics({".notdef": (upm, 0), "g": (upm, 0)})
    fb.setupHorizontalHeader(ascent=font["hhea"].ascent, descent=font["hhea"].descent)
    fb.setupNameTable({"familyName": "TG", "styleName": "Regular"})
    fb.setupOS2()
    fb.setupPost()
    buf = io.BytesIO()
    fb.save(buf)
    buf.seek(0)
    face = ft.Face(buf)
    face.set_pixel_sizes(0, upm)
    face.load_glyph(1, ft.FT_LOAD_NO_HINTING | ft.FT_LOAD_NO_BITMAP)
    curve = face.glyph.outline
    native = byref(curve._FT_Outline)
    matrix = ft.FT_Matrix(otRound(sx * 65536), 0, 0, otRound(sy * 65536))
    ft.FT_Outline_Transform(native, byref(matrix))
    if dx or dy:
        if ft.FT_Outline_EmboldenXY(native, otRound(dx * 64), otRound(dy * 64)):
            raise ValueError(f"Cannot adjust presentation outline {name}")
    g = Glyph()
    g.numberOfContours = curve.n_contours
    g.coordinates = GlyphCoordinates([(otRound(x / 64 - dx / 2), otRound(y / 64 - dy / 2)) for x, y in curve.points])
    g.endPtsOfContours = curve.contours
    g.flags = bytearray(f & 1 for f in curve.tags)
    g.program = Program()
    g.program.fromBytecode([])
    g.recalcBounds(None)
    return g


def add_ss14_feature(font, mapping, label="SS14: Single-cell engineering symbols (DW)"):
    layout = font["GSUB"].table
    lookup_idx = len(layout.LookupList.Lookup)
    layout.LookupList.Lookup.append(buildLookup([buildSingleSubstSubtable(mapping)]))
    layout.LookupList.LookupCount = len(layout.LookupList.Lookup)
    name_id = max((n.nameID for n in font["name"].names if n.nameID >= 256), default=255) + 1
    font["name"].setName(label, name_id, 3, 1, 0x409)
    rec = ot.FeatureRecord()
    rec.FeatureTag = "ss14"
    rec.Feature = ot.Feature()
    rec.Feature.LookupListIndex = [lookup_idx]
    rec.Feature.LookupCount = 1
    rec.Feature.FeatureParams = ot.FeatureParamsStylisticSet()
    rec.Feature.FeatureParams.Version = 0
    rec.Feature.FeatureParams.UINameID = name_id
    features = layout.FeatureList.FeatureRecord
    insert_at = next((i for i, r in enumerate(features) if r.FeatureTag > "ss14"), len(features))
    features.insert(insert_at, rec)
    layout.FeatureList.FeatureCount = len(features)
    for srec in layout.ScriptList.ScriptRecord:
        for system in filter(None, [srec.Script.DefaultLangSys, *(r.LangSys for r in srec.Script.LangSysRecord)]):
            system.FeatureIndex = sorted(
                [i + 1 if i >= insert_at else i for i in system.FeatureIndex] + [insert_at]
            )
            system.FeatureCount = len(system.FeatureIndex)


def add_presentation_forms(font, upright, unit, latin_stem):
    cmap = font.getBestCmap()
    glyf = font["glyf"]
    def install(name, glyph, advance):
        glyf[name] = glyph
        font["hmtx"][name] = advance, getattr(glyph, "xMin", 0)
        font["vmtx"][name] = font["head"].unitsPerEm, round(.88*font["head"].unitsPerEm)-getattr(glyph,"yMax",0)
    def encode(cp,name):
        for sub in font["cmap"].tables:
            if sub.isUnicode() and sub.format != 14 and (cp <= 0xffff or sub.format == 12):
                sub.cmap[cp] = name
    for cp in (0x2800, 0x1F850, 0x1F852):
        if cp not in cmap:
            src = upright.getBestCmap()[cp]
            name = f"tg.maple.u{cp:X}"
            install(name, drawing(upright, src, [(1,0,0,1,0,0)]), upright["hmtx"][src][0])
            encode(cp,name)
    if 0xFB00 not in cmap:
        def build_upright_ff(src_name):
            sx, sy = 0.48, 0.94
            dx = otRound(0.24 * latin_stem)
            g = embolden_glyph(font, src_name, sx, sy, dx, 0)
            span = g.xMax - g.xMin
            avail = unit - 40
            if 2 * span + 24 > avail:
                sx *= (avail - 24) / (2 * span)
                g = embolden_glyph(font, src_name, sx, sy, dx, 0)
                span = g.xMax - g.xMin
            gap = max(24, otRound((avail - 2 * span) * 0.45))
            total = 2 * span + gap
            x0 = otRound((unit - total) / 2)
            left_x, right_x = x0 - g.xMin, x0 + span + gap - g.xMin
            combined = Glyph()
            combined.numberOfContours = 2 * g.numberOfContours
            combined.coordinates = GlyphCoordinates(
                [(x + left_x, y) for x, y in g.coordinates] + [(x + right_x, y) for x, y in g.coordinates]
            )
            n = len(g.coordinates)
            combined.endPtsOfContours = [*g.endPtsOfContours, *(e + n for e in g.endPtsOfContours)]
            combined.flags = bytearray(g.flags) * 2
            combined.program = Program()
            combined.program.fromBytecode([])
            combined.recalcBounds(None)
            return combined

        base = cmap[ord("f")]
        install("tg.ff", build_upright_ff(base), unit)
        encode(0xFB00, "tg.ff")
        cv11_target = None
        gsub = font["GSUB"].table
        for fr in gsub.FeatureList.FeatureRecord:
            if fr.FeatureTag == "cv11":
                for li in fr.Feature.LookupListIndex:
                    for sub in gsub.LookupList.Lookup[li].SubTable:
                        mapping = getattr(getattr(sub, "ExtSubTable", sub), "mapping", {})
                        if base in mapping:
                            cv11_target = mapping[base]
                            if "tg.ff.cv11" not in glyf:
                                install("tg.ff.cv11", build_upright_ff(cv11_target), unit)
                            mapping["tg.ff"] = "tg.ff.cv11"
        return
    base = cmap[0xFB00]
    variants = {n for n in font.getGlyphOrder() if n.startswith("f_f.liga")}
    if base not in variants:
        raise ValueError("Review updated Maple encoded ff")
    for n in sorted(variants):
        g0 = glyf[n]
        sx = 0.93 * unit / (g0.xMax - g0.xMin)
        g = embolden_glyph(font, n, sx, 0.96, otRound(0.22 * latin_stem), 0)
        span = g.xMax - g.xMin
        if span > unit - 36:
            s = (unit - 36) / span
            x0 = g.xMin
            g.coordinates = GlyphCoordinates([(otRound(18 + (x - x0) * s), y) for x, y in g.coordinates])
            g.recalcBounds(None)
        else:
            g.coordinates.translate((otRound((unit - g.xMin - g.xMax) / 2), 0))
            g.recalcBounds(None)
        install("tg." + n, g, unit)
    encode(0xFB00,"tg."+base)
    for lk in font["GSUB"].table.LookupList.Lookup:
        for sub in lk.SubTable:
            mapping = getattr(getattr(sub,"ExtSubTable",sub),"mapping",{})
            for a,b in list(mapping.items()):
                if a in variants and isinstance(b,str) and b in variants:
                    mapping["tg."+a] = "tg."+b


def fix_languages(font):
    layout = font["GSUB"].table
    scripts = layout.ScriptList
    by_tag = {r.ScriptTag:r.Script for r in scripts.ScriptRecord}
    cyrl = by_tag.get("cyrl")
    zh = [r for r in cyrl.LangSysRecord if r.LangSysTag in ("ZHH ", "ZHT ")] if cyrl else []
    if zh:
        cyrl.LangSysRecord = [r for r in cyrl.LangSysRecord if r not in zh]
        cyrl.LangSysCount = len(cyrl.LangSysRecord)
        record = ot.ScriptRecord()
        record.ScriptTag, record.Script = "hani", deepcopy(by_tag["DFLT"])
        record.Script.LangSysRecord = zh
        record.Script.LangSysCount = len(zh)
        if "hani" in by_tag:
            raise ValueError("Review upstream Han language systems")
        scripts.ScriptRecord.append(record)
        scripts.ScriptRecord.sort(key=lambda r:r.ScriptTag)
        scripts.ScriptCount = len(scripts.ScriptRecord)
    features = layout.FeatureList.FeatureRecord
    for record in scripts.ScriptRecord:
        script = record.Script
        for r in script.LangSysRecord:
            system = r.LangSys
            present = {features[i].FeatureTag for i in system.FeatureIndex}
            system.FeatureIndex = sorted(system.FeatureIndex + [i for i in script.DefaultLangSys.FeatureIndex
                                         if features[i].FeatureTag not in present])
            system.FeatureCount = len(system.FeatureIndex)


def finish_tables(font, epoch, stem):
    fix_languages(font)
    # Only the static feature menu records allocate custom names in these faces.
    visitor = NameRecordVisitor()
    visitor.visit(font)
    params = []
    for tag in ("GSUB","GPOS"):
        if tag not in font:
            continue
        for record in font[tag].table.FeatureList.FeatureRecord:
            p = record.Feature.FeatureParams
            if p:
                for field in ("FeatUILabelNameID", "UINameID", "FeatUITooltipTextNameID", "SampleTextNameID"):
                    if 256 <= getattr(p,field,0) < 65535:
                        params.append((record.FeatureTag,field,p))
    used = {getattr(p,field) for _,field,p in params}
    if used != {i for i in visitor.seen if 256 <= i < 65535}:
        raise ValueError("New name references require review before renumbering")
    remap = {}
    for tag,field,p in sorted(params, key=lambda row: row[:2]):
        original = getattr(p,field)
        remap.setdefault(original,256+len(remap))
    for _,field,p in params:
        setattr(p,field,remap[getattr(p,field)])
    names = font["name"]
    names.names = [n for n in names.names if n.nameID < 256 or n.nameID in used]
    for n in names.names:
        n.nameID = remap.get(n.nameID,n.nameID)
    if "GDEF" not in font:
        gdef = font["GDEF"] = newTable("GDEF")
        table = gdef.table = ot.GDEF()
        table.Version = 0x10000
        table.AttachList = table.LigCaretList = table.MarkAttachClassDef = None
        table.GlyphClassDef = ot.ClassDef()
        classes = {}
        for cp,name in font.getBestCmap().items():
            cat = unicodedata.category(chr(cp))
            if cat.startswith("M") and font["hmtx"][name][0] == 0:
                classes[name] = 3
            elif cat[0] in "LNPS":
                classes.setdefault(name,1)
        lookups = font["GSUB"].table.LookupList.Lookup
        changed = True
        while changed:
            changed = False
            for lk in lookups:
                for sub in lk.SubTable:
                    s = getattr(sub, "ExtSubTable", sub)
                    if lk.LookupType == 1 and hasattr(s, "mapping"):
                        for src, dst in s.mapping.items():
                            if src in classes and dst not in classes:
                                classes[dst] = classes[src]
                                changed = True
        for lk in lookups:
            for sub in lk.SubTable:
                s = getattr(sub, "ExtSubTable", sub)
                if lk.LookupType == 4 and hasattr(s, "ligatures"):
                    for ligs in s.ligatures.values():
                        for lig in ligs:
                            classes[lig.LigGlyph] = 3 if font["hmtx"][lig.LigGlyph][0] == 0 else 2
        for n in font.getGlyphOrder():
            if n.startswith(("tg.f_f.liga","f_f.liga","tg.ff")):
                classes[n] = 2
        table.GlyphClassDef.classDefs = classes
    os2 = font["OS/2"]
    os2.fsSelection |= 0x100
    os2.panose.bWeight = os2.usWeightClass//100+1
    font["post"].underlineThickness = os2.yStrikeoutSize = otRound(.78*stem)
    stamp = epoch + 2082844800
    font["head"].created = font["head"].modified = stamp
    font.recalcTimestamp = False
