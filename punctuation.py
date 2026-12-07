"""Fit WenKai punctuation in one cell and connect adjacent DW em dashes."""

from copy import deepcopy

from fontTools.misc.roundTools import otRound


OPENING = "（［｛｟〈《「『【〔〖〘〚〝‘“"
CLOSING = "）］｝｠〉》」』】〕〗〙〛〞〟’”"
POINTS = "，。、．：；！？"
CONTACT_BRACKETS = "【】〖〗"
CONTACT_SIGNS = "〄〠"


def punctuation_anchors(source, vertical_subtables):
    # Key by donor glyph, so encoded presentation forms and vert substitutions
    # receive the same geometry even when they have different output names.
    anchors = {source[ord(c)]: ("right" if c in OPENING else "left", c in CONTACT_BRACKETS)
               for c in OPENING + CLOSING + POINTS if ord(c) in source}
    for sub in vertical_subtables:
        for c in OPENING + CLOSING + POINTS:
            target = sub.mapping.get(source.get(ord(c)))
            if target:
                anchors[target] = ("right" if c in POINTS else "center", False)
    return anchors


def fit_ink(glyph, old, width, side, margin=0):
    """Keep the natural contour at 1:1 scale whenever its ink fits the cell."""
    span = glyph.xMax - glyph.xMin
    room = width - 2 * margin
    # A rotated bracket can be almost one em wide. Fit it proportionally and
    # keep the existing column bearings and the vertical center of its form.
    if side == "center" and span > room:
        previous_span = min(old.xMax, width) - max(old.xMin, 0)
        room = min(room, max(1, previous_span))
    scale = min(1, room / span) if span else 1
    new_span = otRound(span * scale)
    if side == "right":
        left = old.xMax - new_span
    elif side == "left":
        left = old.xMin
    else:
        left = otRound((old.xMin + old.xMax - new_span) / 2)
    left = max(margin, min(left, width - margin - new_span))
    x0 = glyph.xMin
    cy = (glyph.yMin + glyph.yMax) / 2
    for i, (x, y) in enumerate(glyph.coordinates):
        glyph.coordinates[i] = left + otRound((x - x0) * scale), otRound(cy + (y - cy) * scale)
    glyph.recalcBounds(None)


def dash_context(name, base, width, mode):
    """Keep the outer caps and extend only the ends inside a horizontal run."""
    if base.numberOfContours != 1:
        raise ValueError("Review the updated WenKai em dash contour")
    parts = {}
    mid = (base.xMin + base.xMax) / 2
    # The join is square and has the full thickness of the horizontal bar.
    for suffix in ("first", "middle", "last"):
        glyph = deepcopy(base)
        for i, (x, y) in enumerate(glyph.coordinates):
            if x < mid and suffix != "first":
                glyph.coordinates[i] = 0, y
            elif x > mid and suffix != "last":
                glyph.coordinates[i] = width, y
        glyph.recalcBounds(None)
        parts[name + "." + suffix] = glyph
    first, middle, last = parts
    # With a frozen upstream cv98, Maple bakes the wide glyph into emdash.
    tag = "rclt" if mode == "enable" else "cv98"
    single = name.removesuffix(".full") if mode == "enable" else name
    rules = (f"@TGDashes = [{single} {first} {middle} {last}];\n"
             f"feature {tag} {{\n"
             f"  sub @TGDashes {single}' @TGDashes by {middle};\n"
             f"  sub {single}' @TGDashes by {first};\n"
             f"  sub @TGDashes {single}' by {last};\n"
             f"}} {tag};\n")
    return parts, rules
