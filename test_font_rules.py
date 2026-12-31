"""Small regression checks. Run with python -m unittest test_font_rules."""
import json
from pathlib import Path
import re
import tomllib
import unittest

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib.tables._g_l_y_f import Glyph
from cjk_layout import ink_contact, relieve_edges
from engineering import UNITS, section
from feature_defaults import native_options
from font_finish import add_ss14_feature, finish_tables
from punctuation import dash_context, fit_ink

ROOT = Path(__file__).resolve().parent


def polygon(points):
    pen = TTGlyphPen(None)
    pen.moveTo(points[0])
    for point in points[1:]:
        pen.lineTo(point)
    pen.closePath()
    glyph = pen.glyph()
    glyph.recalcBounds(None)
    return glyph


class FontRules(unittest.TestCase):
    def test_contact_requires_intersecting_ink(self):
        a = polygon([(-12,100),(610,100),(610,170),(-12,170)])
        b = polygon([(-12,220),(610,220),(610,260),(-12,260)])
        self.assertFalse(ink_contact(a,b,600))
        self.assertTrue(ink_contact(a,a,600))
        relieve_edges(a,600,left=False,right=True)
        self.assertLess(a.xMin, 0)
        self.assertLessEqual(a.xMax, 598)
        relieve_edges(a,600,left=True,right=False)
        self.assertFalse(ink_contact(a,a,600))

    def test_dash_roles_and_features(self):
        dash = polygon([(6,300),(594,300),(594,350),(6,350)])
        for width in (600,1200):
            parts,rules = dash_context("emdash.full",dash,width,"ignore")
            self.assertIn("feature cv98",rules)
            self.assertEqual([(g.xMin,g.xMax) for g in parts.values()],
                             [(6,width),(0,width),(0,594)])
        self.assertIn("feature rclt",dash_context("emdash.full",dash,600,"enable")[1])

    def test_normal_stroke(self):
        v = polygon([(100,0),(0,100),(10,110),(100,20),(190,110),(200,100)])
        self.assertAlmostEqual(section(v,"⌵"),20 / 2**.5)
        t = polygon([(0,0),(200,0),(200,20),(110,20),(110,200),(90,200),(90,20),(0,20)])
        self.assertAlmostEqual(section(t,"⏊"),20)
        origin = polygon([(20,0),(180,0),(180,20),(110,20),(110,160),(90,160),(90,20),(20,20)])
        self.assertAlmostEqual(section(origin,"⌱"),20)
        slope = polygon([(0,0),(200,0),(200,20),(20,20),(20,100),(0,100)])
        self.assertAlmostEqual(section(slope,"⌳"),20)
        taper = polygon([(0,0),(200,0),(200,20),(0,20),(0,60),(200,60),(200,80),(0,80),(0,120),(200,120),(200,140),(0,140)])
        self.assertAlmostEqual(section(taper,"⌲"),20)

    def test_fit_ink_centers_wide_circle_in_single_cell(self):
        wide = polygon([(120,100),(1080,100),(1080,900),(120,900)])
        ref = polygon([(30,100),(570,100),(570,900),(30,900)])
        fit_ink(wide, ref, 600, "center", 12)
        self.assertLessEqual(abs(wide.xMin - (600 - wide.xMax)), 2)
        self.assertGreaterEqual(wide.xMin, 12)
        self.assertLessEqual(wide.xMax, 588)

    def test_units_and_defaults(self):
        self.assertEqual(UNITS["㎫"],"MPa")
        self.assertEqual(UNITS["㎡"],"m²")
        config = tomllib.loads((ROOT/"regular.toml").read_text("utf8"))
        native,defaults = native_options(config)
        self.assertIn("cv01",defaults)
        self.assertEqual(native["feature_freeze"]["cv01"],"ignore")
        self.assertEqual(config["maple"]["feature_freeze"]["cv01"],"enable")
        self.assertEqual(native["feature_freeze"]["zero"],"ignore")

    def test_release_references(self):
        cfg = tomllib.loads((ROOT/"regular.toml").read_text("utf8"))
        version = cfg["release"]["version"]
        for file in ("README.md","构建与维护.md","发行说明.md","preview.html",".gitignore"):
            text = (ROOT/file).read_text("utf8")
            self.assertEqual(set(re.findall(r"dist/v(\d+\.\d{3})",text)),{version},file)
        preview = (ROOT/"preview.html").read_text("utf8")
        self.assertIn(cfg["release"]["credit"],preview)
        catalog = json.loads(re.search(r'<script id="opentype-data"[^>]*>(.*?)</script>',preview,re.S)[1])
        self.assertEqual(len({row[0] for row in catalog}),len(catalog))

    def test_ofl_and_ss14_gdef(self):
        ofl = (ROOT / "OFL.txt").read_text("utf8")
        self.assertNotIn("Cyano Hao", ofl)
        self.assertNotIn("Adobe", ofl)
        fb = FontBuilder(1000, isTTF=True)
        fb.setupGlyphOrder([".notdef", "A", "comb", "wide", "wide.narrow", "tg.ff"])
        fb.setupCharacterMap({ord("A"): "A", 0x0301: "comb", 0x232D: "wide"})
        empty = Glyph()
        fb.setupGlyf({n: empty for n in (".notdef", "A", "comb", "wide", "wide.narrow", "tg.ff")})
        fb.setupHorizontalMetrics({".notdef": (600, 0), "A": (600, 0), "comb": (0, 0),
                                   "wide": (1200, 0), "wide.narrow": (600, 0), "tg.ff": (600, 0)})
        fb.setupHorizontalHeader(ascent=800, descent=-200)
        fb.setupNameTable({"familyName": "Test", "styleName": "Regular"})
        fb.setupOS2()
        fb.setupPost()
        font = fb.font
        from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
        addOpenTypeFeaturesFromString(font, "feature calt { sub A by A; } calt;")
        add_ss14_feature(font, {"wide": "wide.narrow"})
        finish_tables(font, 1796864400, 66)
        tags = [r.FeatureTag for r in font["GSUB"].table.FeatureList.FeatureRecord]
        self.assertIn("ss14", tags)
        cdefs = font["GDEF"].table.GlyphClassDef.classDefs
        self.assertEqual(cdefs["wide.narrow"], 1)
        self.assertEqual(cdefs["comb"], 3)
        self.assertEqual(cdefs["tg.ff"], 2)

    def test_basic_ttcs_and_script_license(self):
        import sync_release

        cfg = tomllib.loads((ROOT / "regular.toml").read_text("utf8"))
        names = [p.name for p in sync_release.expected_ttcs(cfg)]
        self.assertEqual(
            names,
            ["TiangongMonoDW.ttc", "TiangongMono.ttc", "TiangongMonoDW-Basic.ttc", "TiangongMono-Basic.ttc"],
        )
        lic = ROOT / "SCRIPTS-LICENSE.txt"
        self.assertTrue(lic.is_file())
        self.assertIn("MIT License", lic.read_text("utf8"))

    def test_maple_v80_catalog_and_dummy_subst(self):
        from feature_defaults import DUMMY_SUBST

        self.assertIn(("uni2001", "space"), DUMMY_SUBST)
        preview = (ROOT / "preview.html").read_text("utf8")
        catalog = json.loads(re.search(r'<script id="opentype-data"[^>]*>(.*?)</script>', preview, re.S)[1])
        self.assertEqual(len(catalog), 69)
        self.assertIn("cv47", {row[0] for row in catalog})


if __name__ == "__main__":
    unittest.main()
