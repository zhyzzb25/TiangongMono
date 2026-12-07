"""Measure H and U+5341 on unhinted vector outlines in static TTFs or ZIPs."""

import argparse
import io
import json
from pathlib import Path
from zipfile import ZipFile

from fontTools.misc.bezierTools import segmentSegmentIntersections
from fontTools.pens.basePen import BasePen
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.pointInsidePen import PointInsidePen
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.ttLib import TTFont


class SlicePen(BasePen):
    def __init__(self, line):
        super().__init__(None)
        self.line = line
        self.horizontal = line[0][1] == line[1][1]
        self.crossings = set()

    def _moveTo(self, point):
        self.start = point

    def _segment(self, *points):
        segment = (self._getCurrentPoint(), *points)
        for hit in segmentSegmentIntersections(segment, self.line):
            if 0 <= hit.t1 <= 1 and 0 <= hit.t2 <= 1:
                self.crossings.add(round(hit.pt[0 if self.horizontal else 1], 7))

    _lineTo = _qCurveToOne = _curveToOne = _segment

    def _closePath(self):
        if self._getCurrentPoint() != self.start:
            self._segment(self.start)


def ink_spans(outline, line):
    pen = SlicePen(line)
    outline.replay(pen)
    cuts = sorted(pen.crossings)
    spans = []
    for left, right in zip(cuts, cuts[1:]):
        middle = (left + right) / 2
        point = (middle, line[0][1]) if pen.horizontal else (line[0][0], middle)
        inside = PointInsidePen(None, point)
        outline.replay(inside)
        if inside.getResult():
            if spans and spans[-1][1] == left:
                spans[-1][1] = right
            else:
                spans.append([left, right])
    return [b-a for a, b in spans]


def measure_glyph(glyphs, name, character, upm):
    glyph = glyphs[name]
    outline = DecomposingRecordingPen(glyphs)
    glyph.draw(outline)
    bounds = BoundsPen(None)
    outline.replay(bounds)
    x_min, y_min, x_max, y_max = bounds.bounds
    y = (0.50 if character == "H" else 0.60) * upm
    x = (0.50 if character == "H" else 0.30) * glyph.width
    stems = ink_spans(outline, [(x_min-1, y), (x_max+1, y)])
    bars = ink_spans(outline, [(x, y_min-1), (x, y_max+1)])
    if not stems or not bars:
        raise ValueError(f"Scan misses ink for {name} at y={y} or x={x}")
    return dict(advance=glyph.width, ink_width=round(x_max-x_min, 4),
                vertical_stems=[round(w, 4) for w in stems], crossbar=round(max(bars), 4))


def measure_font(path_or_file):
    with TTFont(path_or_file) as font:
        upm = font["head"].unitsPerEm
        row = dict(name=font["name"].getDebugName(6), weight=font["OS/2"].usWeightClass,
                   upm=upm)
        glyphs = font.getGlyphSet()
        cmap = font.getBestCmap()
        for char in ("H", "十"):
            row[char] = measure_glyph(glyphs, cmap[ord(char)], char, upm)
        return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fonts", type=Path, nargs="+", help="TTF, directory of TTFs, or release ZIP")
    parser.add_argument("--output", type=Path, help="Write the measurements as UTF-8 JSON")
    args = parser.parse_args()
    rows = []
    for path in args.fonts:
        if path.suffix.lower() == ".zip":
            with ZipFile(path) as archive:
                for entry in archive.namelist():
                    if entry.lower().endswith(".ttf"):
                        rows.append(measure_font(io.BytesIO(archive.read(entry))))
        elif path.is_dir():
            rows.extend(measure_font(p) for p in sorted(path.glob("*.ttf")))
        else:
            rows.append(measure_font(path))
    data = json.dumps(rows, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(data + "\n", encoding="utf-8")
    else:
        print(data)


if __name__ == "__main__":
    main()
