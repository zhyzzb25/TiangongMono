"""Rebase selected Maple variants on the compiled static GSUB and glyf tables."""

from collections import defaultdict
from fontTools.otlLib.builder import buildLookup, buildSingleSubstSubtable
from fontTools.ttLib.tables.otBase import BaseTable


SUPPORTED = ("cv01", "cv03", "cv06", "cv07", "cv09", "cv35", "cv40", "cv42", "cv66", "ss06")
DUMMY_SUBST = {("EMquad", "space"), ("uni2001", "space")}


def native_options(config):
    frozen = config["maple"]["feature_freeze"].copy()
    requested = config["build"]["reversible_defaults"]
    if set(requested) - set(SUPPORTED):
        raise ValueError("Unsupported reversible default")
    selected = [t for t in SUPPORTED if t in requested and frozen.get(t) == "enable"]
    frozen.update({t: "ignore" for t in selected})
    return dict(config["maple"], feature_freeze=frozen), selected


def walk(value):
    """Visit embedded OpenType records, including contextual lookup records."""
    if isinstance(value, (tuple, list)):
        for x in value:
            yield from walk(x)
    elif isinstance(value, BaseTable):
        yield value
        for x in vars(value).values():
            yield from walk(x)


def references(lookup):
    return {r.LookupListIndex for r in walk(lookup) if hasattr(r, "SequenceIndex")
            and hasattr(r, "LookupListIndex")}


def closure(roots, edges):
    found, todo = set(), list(roots)
    while todo:
        i = todo.pop()
        if i not in found:
            found.add(i)
            todo.extend(edges[i] - found)
    return found


def joined_variants(records, lookups, seeds):
    """Find native connected glyphs and all of their character variants."""
    edges = defaultdict(set)
    indices = {i for tag, features in records.items() if tag.startswith("cv")
               for f in features for i in f.LookupListIndex}
    for i in indices:
        for table in lookups[i].SubTable:
            sub = getattr(table, "ExtSubTable", table)
            for a, b in getattr(sub, "mapping", {}).items():
                if isinstance(b, str):
                    edges[a].add(b)
    return closure(seeds, edges)


def singles(records, lookups, tag):
    result = []
    for i in sorted({i for f in records[tag] for i in f.LookupListIndex}):
        for table in lookups[i].SubTable:
            sub = getattr(table, "ExtSubTable", table)
            if not hasattr(sub, "mapping"):
                raise ValueError(f"Review changed native substitution in {tag}, lookup {i}")
            result.append(sub.mapping)
    return result


def move_italic_joins(records, lookups, disabled):
    edges = [references(lk) for lk in lookups]
    moved = set()
    for feature in records["calt"]:
        for i in feature.LookupListIndex:
            outputs = {b for j in closure([i], edges) for s in lookups[j].SubTable
                       for b in getattr(getattr(s, "ExtSubTable", s), "mapping", {}).values()}
            if outputs & disabled:
                if outputs - disabled - {"SPC"}:
                    raise ValueError(f"Mixed italic and unrelated calt actions in lookup {i}")
                moved.add(i)
    for tag in ("ss06", "calt"):
        for f in records[tag]:
            f.LookupListIndex = (sorted(moved) if tag == "ss06" else
                                 [i for i in f.LookupListIndex if i not in moved])
            f.LookupCount = len(f.LookupListIndex)
    return moved


def encode_disconnected_joins(font, records, substitutions):
    # Presentation forms such as U+FB00 enter GSUB directly through cmap.
    # Give them the separated drawing at rest, then promote them early enough
    # for a simultaneously enabled cv32 or cv44 to see the joined shape.
    encoded = set(font.getBestCmap().values())
    direct = {a: b for a, b in substitutions.items() if a in encoded}
    if not direct:
        return
    for table in font["cmap"].tables:
        if table.isUnicode() and table.format != 14:
            table.cmap = {cp: direct.get(n, n) for cp, n in table.cmap.items()}
    layout = font["GSUB"].table
    if getattr(layout, "FeatureVariations", None):
        raise ValueError("Rebase presentation forms after static instancing")
    for r in layout.FeatureList.FeatureRecord:
        r.Feature.LookupListIndex = [1 + i for i in r.Feature.LookupListIndex]
    for lookup in layout.LookupList.Lookup:
        for r in walk(lookup):
            if hasattr(r, "SequenceIndex") and hasattr(r, "LookupListIndex"):
                r.LookupListIndex += 1
    first = buildLookup([buildSingleSubstSubtable({b: a for a, b in direct.items()})])
    layout.LookupList.Lookup.insert(0, first)
    layout.LookupList.LookupCount += 1
    for feature in records["ss06"]:
        feature.LookupListIndex.insert(0, 0)
        feature.LookupCount += 1


def extend_disconnected_variants(font, disconnected):
    # A presentation form can also receive cv32/cv44 while ss06 is off.
    layout = font["GSUB"].table
    indices = {i for r in layout.FeatureList.FeatureRecord if r.FeatureTag.startswith("cv")
               for i in r.Feature.LookupListIndex}
    changed = False
    for i in indices:
        for table in layout.LookupList.Lookup[i].SubTable:
            sub = getattr(table, "ExtSubTable", table)
            m = getattr(sub, "mapping", {})
            for a, b in list(m.items()):
                if a in disconnected and isinstance(b, str) and b in disconnected:
                    source, target = disconnected[a], disconnected[b]
                    if source not in m:
                        m[source] = target
                        changed = True
    return changed


def label_defaults(font, selected):
    """Describe the enabled state in OpenType feature menus."""
    labels = {
        "cv01": "Use original Maple symbols", "cv03": "Use i with a full bottom bar",
        "cv06": "Use i with a full bottom bar", "cv07": "Use J with a top bar",
        "cv09": "Use 7 without a middle bar", "cv35": "Use italic l with a center tail",
        "cv40": "Use italic J with a top bar", "cv42": "Use italic 7 without a middle bar",
        "cv66": "Use original Maple pipe arrows", "cv69": "Use open-gap @",
        "ss06": "Join italic letter combinations",
    }
    chosen = set(selected)
    if "cv01" in chosen:
        chosen.add("cv69")
    if {"cv03", "cv06"} <= chosen:
        labels["cv03"] = "Use i with a right bottom bar"
    for r in font["GSUB"].table.FeatureList.FeatureRecord:
        if r.FeatureTag not in chosen:
            continue
        params = r.Feature.FeatureParams
        name_id = getattr(params, "UINameID", getattr(params, "FeatUILabelNameID", None))
        if name_id is None:
            continue
        scope = ""
        if r.FeatureTag in {"cv03", "cv06", "cv07", "cv09"}:
            scope = "[Upright only] "
        elif r.FeatureTag in {"cv35", "cv40", "cv42", "ss06"}:
            scope = "[Italic only] "
        desc = r.FeatureTag.upper() + ": " + scope + labels[r.FeatureTag]
        font["name"].setName(desc, name_id, 3, 1, 0x409)


def register_switches(font):
    layout = font["GSUB"].table
    scripts = layout.ScriptList.ScriptRecord
    features = layout.FeatureList.FeatureRecord
    default = next(r.Script.DefaultLangSys for r in scripts if r.ScriptTag == "DFLT")
    optional = {features[i].FeatureTag: i for i in default.FeatureIndex
                if features[i].FeatureTag.startswith(("cv", "ss")) or features[i].FeatureTag == "zero"}
    changed = False
    for rec in scripts:
        systems = [rec.Script.DefaultLangSys] + [r.LangSys for r in rec.Script.LangSysRecord]
        for system in filter(None, systems):
            present = {features[i].FeatureTag for i in system.FeatureIndex}
            extra = [i for tag, i in optional.items() if tag not in present]
            if extra:
                system.FeatureIndex = sorted(system.FeatureIndex + extra)
                system.FeatureCount = len(system.FeatureIndex)
                changed = True
    return changed


def apply_defaults(font, selected, italic, ligatures=True):
    gsub = font["GSUB"].table
    lookups = gsub.LookupList.Lookup
    records = defaultdict(list)
    for r in gsub.FeatureList.FeatureRecord:
        records[r.FeatureTag].append(r.Feature)
    joins = set()
    joined = set()
    disconnected = {}
    if italic and "ss06" in selected:
        disconnected = {a: b for m in singles(records, lookups, "ss06")
                        for a, b in m.items() if (a, b) not in DUMMY_SUBST}
        joins = move_italic_joins(records, lookups, set(disconnected))
        joined = joined_variants(records, lookups, disconnected)
        if ligatures and not joins:
            raise ValueError("Missing native italic joins for reversible ss06")
    pairs = {}
    # When two variants converge (regular i), the last upstream lookup wins.
    # Intermediate variants remain addressable through their own feature.
    targets = set()
    all_maps = []
    for tag in selected:
        if tag == "ss06":
            continue
        for mapping in singles(records, lookups, tag):
            if tag == "cv35" and joins:
                for a in list(mapping):
                    if a in joined:
                        del mapping[a]  # A connected run keeps its native joined outline.
            clean = {a: b for a, b in mapping.items() if (a, b) not in DUMMY_SUBST}
            all_maps.append(clean)
            targets.update(clean.values())
    # cv06 also accepts the independently selectable cv03 intermediate.
    if "cv06" in selected:
        targets.update(b for m in singles(records, lookups, "cv03") for b in m.values())
    for mapping in all_maps:
        pairs.update((a, b) for a, b in mapping.items() if a not in targets)
    permutation = pairs | {b: a for a, b in pairs.items()}
    if len(permutation) != 2 * len(pairs):
        raise ValueError("Overlapping default outlines need a precedence rule")
    glyf = font["glyf"]
    aliases = {}
    for n in set(font.getBestCmap().values()) - permutation.keys():
        g = glyf[n]
        if g.isComposite() and len(g.components) == 1:
            base, transform = g.components[0].getComponentInfo()
            if base in pairs and transform == (1, 0, 0, 1, 0, 0) and font["hmtx"][n] == font["hmtx"][base]:
                aliases[n] = base
    for tag in selected:
        if tag != "ss06":
            for mapping in singles(records, lookups, tag):
                for alias, base in aliases.items():
                    if base in mapping:
                        mapping.setdefault(alias, mapping[base])
    for a, b in pairs.items():
        glyf[a], glyf[b] = glyf[b], glyf[a]
        for tag in ("hmtx", "vmtx"):
            if tag in font:
                met = font[tag].metrics
                met[a], met[b] = met[b], met[a]
    # Every composite must still point at the same physical component outline.
    for name in font.getGlyphOrder():
        glyph = glyf[name]
        if name in aliases:
            for tag in ("hmtx", "vmtx"):
                if tag in font:
                    font[tag].metrics[name] = font[tag].metrics[aliases[name]]
        elif glyph.isComposite():
            for comp in glyph.components:
                comp.glyphName = permutation.get(comp.glyphName, comp.glyphName)
    if joins:
        extend_disconnected_variants(font, disconnected)
        encode_disconnected_joins(font, records, disconnected)
    register_switches(font)
    label_defaults(font, selected)
    return pairs
