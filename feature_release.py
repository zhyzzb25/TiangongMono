"""Inspect compiled layout, verify visible switches, and package all static faces."""

import hashlib
import io
import json
from collections import defaultdict
from contextlib import ExitStack
from zipfile import ZipFile, ZIP_DEFLATED

import uharfbuzz as hb
from fontTools.ttLib import TTCollection, TTFont
from fontTools.ttLib.tables.otBase import BaseTable

from feature_defaults import closure, references


def glyph_refs(obj, names):
    if isinstance(obj, str):
        if obj in names:
            yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from glyph_refs(k, names)
            yield from glyph_refs(v, names)
    elif isinstance(obj, (tuple, list)):
        for v in obj:
            yield from glyph_refs(v, names)
    elif isinstance(obj, BaseTable):
        for v in vars(obj).values():
            yield from glyph_refs(v, names)


def feature_index(font, table):
    layout = font[table].table
    glyphs = set(font.getGlyphOrder())
    lookups = layout.LookupList.Lookup
    edges = [references(lk) for lk in lookups]
    names = [set(glyph_refs(lk, glyphs)) for lk in lookups]
    tags = defaultdict(set)
    for r in layout.FeatureList.FeatureRecord:
        tags[r.FeatureTag].update(r.Feature.LookupListIndex)
    index = {}
    for tag, direct in sorted(tags.items()):
        ids = closure(direct, edges)
        index[tag] = {"direct": sorted(direct), "reachable": sorted(ids),
                      "glyphs": sorted(set().union(*(names[i] for i in ids)))}
    return index


def glyph_features(index):
    by_glyph = defaultdict(list)
    for table, tags in index.items():
        for tag, info in tags.items():
            for glyph in info["glyphs"]:
                by_glyph[glyph].append(f"{table}.{tag}")
    return dict(sorted(by_glyph.items()))


def write_audit(stage, config):
    path = stage / "feature-audit.zip"
    catalog, unique = {}, {}
    # Include all built weights and their actual neutral Maple inputs. Store
    # identical layouts once even when several weights or widths share them.
    inputs = sorted(stage.glob("base-*.ttf"))
    inputs.extend(sorted(p for p in stage.glob("*.ttf")
                         if not p.name.startswith(("base-", "component-", "merged-"))))
    with ZipFile(path, "w", ZIP_DEFLATED, compresslevel=5) as archive:
        for p in inputs:
            with TTFont(p) as font:
                digest = hashlib.sha256()
                digest.update("\0".join(font.getGlyphOrder()).encode())
                tables = [t for t in ("GSUB", "GPOS") if t in font]
                for t in tables:
                    digest.update(hashlib.sha256(font.reader[t]).digest())
                key = digest.hexdigest()
                if key not in unique:
                    folder = p.stem
                    unique[key] = folder
                    index = {t: feature_index(font, t) for t in tables}
                    archive.writestr(folder + "/features.json",
                                     json.dumps(index, indent=1, ensure_ascii=False))
                    archive.writestr(folder + "/glyph-features.json",
                                     json.dumps(glyph_features(index), ensure_ascii=False, indent=1))
                    xml = io.BytesIO()
                    font.saveXML(xml, tables=tables)
                    archive.writestr(folder + "/layout.ttx", xml.getvalue())
                catalog[p.name] = unique[key]
        archive.writestr("index.json", json.dumps(
            {"reversible_defaults": config["selected"], "layouts_by_face": catalog},
            indent=2, ensure_ascii=False))
    return path


def build_collections(stage, rows, output_dir=None):
    families = defaultdict(list)
    for row in rows:
        with TTFont(stage / row["file"], lazy=True) as font:
            family = font["name"].getName(16, 3, 1, 0x409).toUnicode()
        families[family].append(row)
    target = stage if output_dir is None else output_dir
    outputs = []
    for family, members in families.items():
        filename = family.replace(" ", "") + ".ttc"
        path = target / filename
        if path.parent != target or path in outputs:
            raise ValueError(f"Ambiguous collection name: {family}")
        build_collection(stage, members, path)
        outputs.append(path)
    return outputs


def build_collection(stage, rows, path):
    with ExitStack() as files:
        collection = TTCollection()
        collection.fonts = [files.enter_context(TTFont(stage / r["file"], lazy=True,
                                                       recalcTimestamp=False)) for r in rows]
        collection.save(path, shareTables=True)
    # Reopen the delivered container by index. The standalone checksum
    # adjustment in head is the only field a TTC writer may change here.
    with TTCollection(path, lazy=True) as packed:
        if len(packed) != len(rows):
            raise ValueError("Incomplete collection")
        seen = set()
        for face, row in zip(packed.fonts, rows, strict=True):
            with TTFont(stage / row["file"], lazy=True) as source:
                ps = face["name"].getDebugName(6)
                if ps in seen or ps + ".ttf" != row["file"] or set(face.keys()) != set(source.keys()):
                    raise ValueError(f"Unexpected member: {ps}")
                seen.add(ps)
                for t in source.reader.keys():
                    a, b = source.reader[t], face.reader[t]
                    if t == "head":
                        a, b = a[:8] + a[12:], b[:8] + b[12:]
                    if a != b:
                        raise ValueError(f"TTC changed {ps} {t}")


def glyph_run(face, font, text, features):
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(face, buf, features)
    return [(font.getGlyphName(g.codepoint), p.x_advance, p.x_offset, p.y_offset)
            for g, p in zip(buf.glyph_infos, buf.glyph_positions)]


def verify_punctuation(path, cells, dash_mode, slanted):
    from punctuation import CONTACT_BRACKETS, CONTACT_SIGNS, POINTS

    face = hb.Font(hb.Face(path.read_bytes()))
    with TTFont(path) as font:
        cmap, glyf = font.getBestCmap(), font["glyf"]
        unit = font["hmtx"][cmap[48]][0]
        if cells == 1:
            for char in POINTS + CONTACT_BRACKETS + CONTACT_SIGNS:
                for opts in ({}, {"cv99": True}, {"cpct": True}):
                    [(name, advance, offset, _)] = glyph_run(face, font, char, opts)
                    ink = glyf[name]
                    if (advance != unit or ink.xMin + offset < 0 or
                            ink.xMax + offset > unit):
                        raise ValueError(f"{path.name}: single-cell punctuation {char} {opts}")
            return
        if dash_mode == "disable":
            return
        opts = {"cv98": True, "calt": False}
        for count in (2, 3, 4):
            run = glyph_run(face, font, "甲" + "—" * count + "乙", opts)[1:-1]
            expected = ["first", *(["middle"] * (count - 2)), "last"]
            if len(run) != count:
                raise ValueError(f"{path.name}: DW dash count {count}")
            for (name, advance, x, y), role in zip(run, expected, strict=True):
                if (not name.endswith("." + role) or advance != 2 * unit or x or y):
                    raise ValueError(f"{path.name}: DW dash {role}")
                ink = glyf[name]
                if not slanted and ((role != "first" and ink.xMin != 0)
                                    or (role != "last" and ink.xMax != advance)):
                    raise ValueError(f"{path.name}: open DW dash seam")
        single = glyph_run(face, font, "—", opts)[0]
        separate = glyph_run(face, font, "—甲—", opts)
        if separate[::2] != [single, single] or single[1] != 2 * unit:
            raise ValueError(f"{path.name}: isolated DW dash")
        if dash_mode == "ignore" and any(row[1] != unit for row in glyph_run(face, font, "——", {})):
            raise ValueError(f"{path.name}: default Maple dash")
        buf = hb.Buffer()
        buf.add_str("——")
        buf.direction, buf.script, buf.language = "ttb", "Hani", "zh"
        hb.shape(face, buf, opts)
        if any(font.getGlyphName(g.codepoint).endswith((".first", ".middle", ".last"))
               for g in buf.glyph_infos):
            raise ValueError(f"{path.name}: horizontal dash join in vertical text")


def outline(font, name):
    glyf = font["glyf"]
    coords, ends, flags = glyf[name].getCoordinates(glyf)
    return (tuple(coords), tuple(ends), tuple(v & 1 for v in flags))


def verify_punctuation_shapes(single_path, double_path):
    """Single-cell marks that fit must be translations of the calibrated DW ink."""
    from punctuation import POINTS

    with TTFont(single_path) as single, TTFont(double_path) as double:
        faces = [hb.Font(hb.Face(p.read_bytes())) for p in (single_path, double_path)]
        for char in POINTS + "（）【】〖〗《》「」":
            for opts in ({}, {"cv99": True}):
                runs = [glyph_run(face, font, char, opts)[0] for face, font
                        in zip(faces, (single, double), strict=True)]
                original = double["glyf"][runs[1][0]]
                if original.xMax - original.xMin > runs[0][1]:
                    continue
                contours = []
                for font, (name, *_) in zip((single, double), runs, strict=True):
                    coords, ends, flags = outline(font, name)
                    x0, y0 = coords[0]
                    contours.append(([(x-x0, y-y0) for x, y in coords], ends, flags))
                if contours[0] != contours[1]:
                    raise ValueError(f"{single_path.name}: altered punctuation shape {char} {opts}")


def verify_switches(path, base_path, italic, config):
    chosen = set(config["selected"])
    rf, nf = (hb.Font(hb.Face(p.read_bytes())) for p in (path, base_path))
    with TTFont(path, lazy=True) as result, TTFont(base_path, lazy=True) as native:
        def signature(face, font, text, opts):
            return [(outline(font, name), *pos) for name, *pos in glyph_run(face, font, text, opts)]

        def compare(text, result_opts, native_opts):
            if signature(rf, result, text, result_opts) != signature(nf, native, text, native_opts):
                raise ValueError(f"{path.name} {text!r}: {result_opts} differs from native {native_opts}")

        def demonstrate(text, opts):
            if signature(rf, result, text, {}) == signature(rf, result, text, opts):
                raise ValueError(f"No visible change in {path.name}: {text!r} {opts}")

        def active(tag):
            return config["maple"]["feature_freeze"].get(tag, "ignore") == "ignore"

        with_liga = config["maple"]["ligature"]
        # Verify every single-substitution pair, including unencoded symbols,
        # decorated letters and contextual intermediates, against native ink.
        gsub = native["GSUB"].table
        variants = defaultdict(dict)
        for record in gsub.FeatureList.FeatureRecord:
            if record.FeatureTag in chosen:
                for i in record.Feature.LookupListIndex:
                    for sub in gsub.LookupList.Lookup[i].SubTable:
                        variants[record.FeatureTag].update(getattr(sub, "mapping", {}))
        for tag in chosen - {"ss06"}:
            for a, b in variants[tag].items():
                if (a, b) == ("EMquad", "space"):
                    continue
                if tag == "cv35" and "ss06" in chosen and with_liga and ".liga" in a:
                    continue
                if tag == "cv06" and a in variants["cv03"].values():
                    continue
                if tag == "cv06" and a.endswith(".cv03"):
                    continue
                if tag == "cv03" and a in variants["cv06"] and "cv06" in chosen:
                    if outline(result, b) != outline(native, b):
                        raise ValueError(f"{path.name}: changed intermediate {b}")
                    continue
                if outline(result, a) != outline(native, b) or outline(result, b) != outline(native, a):
                    raise ValueError(f"{path.name}: incorrect {tag} outlines {a}, {b}")
        if "cv01" in chosen:
            for text in (["@", "~@"] if with_liga else ["@"]):
                compare(text, {}, {"cv01": 1})
                compare(text, {"cv01": 1}, {})
                if active("cv69"):
                    compare(text, {"cv69": 1}, {})
                    compare(text, {"cv01": 1, "cv69": 1}, {})
                    demonstrate(text, {"cv69": 1})
            if active("cv65"):
                for text in ("&", "&&", "&&&"):
                    compare(text, {"cv65": 1}, {"cv65": 1})
                    compare(text, {"cv65": 1, "cv01": 1}, {"cv65": 1})
        samples = {"cv40": "J", "cv42": "7", "cv35": "l"} if italic else {
            "cv07": "J", "cv09": "7"}
        for tag, text in samples.items():
            if tag in chosen:
                compare(text, {}, {tag: 1})
                compare(text, {tag: 1}, {})
                demonstrate(text, {tag: 1})
        for alias, base, tag in ([("Ϳ", "J", "cv40")] if italic else
                                 [("Ϳ", "J", "cv07"), ("ӏ", "ı", "cv06")]):
            if tag in chosen:
                for state in (0, 1):
                    if signature(rf, result, alias, {tag: state}) != signature(rf, result, base, {tag: state}):
                        raise ValueError(f"{path.name}: component alias {alias!r} differs from {base!r}")
        if not italic and {"cv03", "cv06"} <= chosen:
            for text in ("i", "í", "ï"):
                compare(text, {}, {"cv06": 1})
                compare(text, {"cv03": 1}, {"cv03": 1})
                compare(text, {"cv06": 1}, {})
                compare(text, {"cv03": 1, "cv06": 1}, {})
        if with_liga and "cv66" in chosen:
            for text in ("|>", "<|", "||>", "<||", "<|>", "|||>", "<|||"):
                compare(text, {}, {"cv66": 1})
                compare(text, {"cv66": 1}, {})
        if italic and with_liga and "ss06" in chosen:
            compare("ﬀ", {}, {"ss06": 1})
            compare("ﬀ", {"ss06": 1}, {})
            for tag in ("cv32", "cv44"):
                if active(tag):
                    compare("ﬀ", {tag: 1}, {"ss06": 1, tag: 1})
                    compare("ﬀ", {"ss06": 1, tag: 1}, {tag: 1})
            for text in ("Cl", "al", "cl", "el", "il", "ll", "tl", "ul", "xl",
                         "all", "ell", "ill", "ull", "ff", "tt"):
                compare(text, {}, {"calt": 0, "cv35": int("cv35" in chosen)})
                for calt in (0, 1):
                    compare(text, {"ss06": 1, "calt": calt}, {})
                demonstrate(text, {"ss06": 1})
            for text, tag in (("all", "cv31"), ("ff", "cv32"), ("ill", "cv33"),
                              ("ill", "cv39"), ("ff", "cv44"), ("al", "cv46")):
                if active(tag):
                    compare(text, {"ss06": 1, tag: 1}, {tag: 1})
            if active("cv33") and active("cv39"):
                compare("ill", {"ss06": 1, "cv33": 1, "cv39": 1}, {"cv33": 1, "cv39": 1})
            for text in ("fff", "ttt", "alll", "ttll"):
                # The guards belong to the transferred context, too. Compare
                # the actual lookup results independently of the default l ink.
                actual = glyph_run(rf, result, text, {"ss06": 1})
                expected = glyph_run(nf, native, text, {})
                if actual != expected:
                    raise ValueError(f"{path.name}: changed ss06 context guard for {text!r}")
        if active("zero"):
            compare("0", {}, {})
            compare("0", {"zero": 1}, {"zero": 1})
            demonstrate("0", {"zero": 1})
