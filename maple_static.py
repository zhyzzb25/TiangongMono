"""Run inside the pinned Maple build environment, from its exported project."""

import json
from pathlib import Path
import sys

from fontTools.feaLib.builder import addOpenTypeFeaturesFromString


def main():
    sys.path.insert(0, str(Path.cwd()))
    from scripts.config.resolver import BuildConfigResolver
    from scripts.feature.apply.fonts import apply_ttfont_substitutions
    from scripts.feature.apply.source import prepare_feature_source
    from scripts.feature.catalog import CJK_FEATURES
    from scripts.font_ops.merge import merge_ttfonts
    from scripts.pipeline.paths import read_glyph_aliases

    core, component, features, output, options = sys.argv[1:]
    italic, normal = json.loads(options)
    resolved = json.loads(Path("fonts/build-config.json").read_text("utf-8"))
    config = BuildConfigResolver(version_tag=resolved["version"]).resolve_project_config()
    config.feature.normal = normal
    config.feature_freeze.update(resolved["feature_freeze"])
    with merge_ttfonts(core, component) as font:
        prepared = prepare_feature_source(
            config, glyph_names=tuple(font.getGlyphOrder()), issue_fea_dir=Path(output).parent,
            is_italic=italic, is_cn=True, fea_path="", glyph_aliases=read_glyph_aliases(italic),
        )
        extra = Path(features).read_text("utf-8")
        addOpenTypeFeaturesFromString(font, prepared.source + "\n" + extra)
        apply_ttfont_substitutions(font, prepared.substitutions,
                                   frozenset(f.tag for f in CJK_FEATURES))
        font.save(output)


if __name__ == "__main__":
    main()
