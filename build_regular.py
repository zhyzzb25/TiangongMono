"""Build Regular and Italic, or all five weights of the configured families."""

import argparse
import base64
from concurrent.futures import ProcessPoolExecutor
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from statistics import mean
import tarfile
import tempfile
import tomllib

import uharfbuzz as hb
from fontTools import subset
from fontTools.fontBuilder import FontBuilder
from fontTools.misc.roundTools import otRound
from fontTools.ttLib import TTFont
from font_finish import add_presentation_forms, add_ss14_feature, finish_tables
from cjk_layout import prepare_component
from engineering import create_symbols, space_math_dots, verify_engineering
from feature_defaults import apply_defaults, native_options
from fontTools.varLib.instancer import instantiateVariableFont
from measure_stems import measure_font
from stem_weights import WenKaiOutlines, choose_axes, stem


ROOT = Path(__file__).resolve().parent
MAPLE = ROOT / "upstream/maple"
WENKAI = ROOT / "upstream/wenkai"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def check_checkout(folder, expected):
    actual = subprocess.check_output(
        ["git", "-c", f"safe.directory={folder.as_posix()}", "-C", folder,
         "rev-parse", "HEAD"], text=True
    ).strip()
    check(actual == expected, f"Check out {expected} in {folder}")


def locked_file(folder, commit, filename):
    return subprocess.check_output(["git", "-c", f"safe.directory={folder.as_posix()}", "-C",
                                    folder, "show", f"{commit}:{filename}"])


def build_maple(config, commit, normal_preset, work_root):
    python = MAPLE / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    # beta.4 looks for config.json in its source tree. Export a private build
    # tree so that local settings never edit the upstream checkout.
    work_root.mkdir(parents=True,exist_ok=True)
    work = work_root.resolve() / ("build-maple-" + commit[:12])
    if not work.is_dir():
        with tempfile.TemporaryDirectory(dir=work.parent) as tmp:
            tree = Path(tmp) / "tree"
            tree.mkdir()
            with tempfile.TemporaryFile() as archive:
                subprocess.run(["git", "-c", f"safe.directory={MAPLE.as_posix()}",
                                "-C", MAPLE, "archive", "--format=tar", commit],
                               stdout=archive, check=True)
                archive.seek(0)
                with tarfile.open(fileobj=archive) as tar:
                    tar.extractall(tree, filter="data")
            tree.rename(work)
    defaults = json.loads(locked_file(MAPLE, commit, "config.json"))
    for key, value in config.items():
        check(key in defaults or key == "ligature", f"Unknown Maple option: {key}")
        if isinstance(value, dict):
            if key == "feature_freeze":
                check(value.keys() <= defaults[key].keys(), "Unknown feature tag")
            defaults[key].update(value)
        else:
            defaults[key] = value
    log_mod = work / "scripts/utils/logging.py"
    if log_mod.is_file():
        log_text = log_mod.read_text(encoding="utf-8")
        old_block = (
            '@cache\n'
            'def log_task(\n'
            '    task: TaskName, *, task_label: str | None = None\n'
            ') -> logging.LoggerAdapter[logging.Logger]:\n'
            '    """Bind a label without changing the active task until a record is emitted."""\n'
            '    return logging.LoggerAdapter(\n'
            '        logger, {"task": task_label or task.value}, merge_extra=True\n'
            '    )'
        )
        if old_block in log_text:
            new_block = (
                'class _CompatLoggerAdapter(logging.LoggerAdapter):\n'
                '    def process(self, msg, kwargs):\n'
                '        extra = kwargs.get("extra")\n'
                '        kwargs["extra"] = {**self.extra, **extra} if extra else dict(self.extra)\n'
                '        return msg, kwargs\n\n\n'
                '@cache\n'
                'def log_task(\n'
                '    task: TaskName, *, task_label: str | None = None\n'
                ') -> logging.LoggerAdapter[logging.Logger]:\n'
                '    """Bind a label without changing the active task until a record is emitted."""\n'
                '    return _CompatLoggerAdapter(logger, {"task": task_label or task.value})'
            )
            log_mod.write_text(log_text.replace(old_block, new_block, 1), encoding="utf-8")
    (work / "config.json").write_text(json.dumps(defaults, indent=2), encoding="utf-8")
    args = ["--format", "variable", "--least-styles", "--nf-mono", "--nf-variable"]
    if normal_preset:
        args.append("--normal")
    subprocess.run(
        [python, "build.py", *args],
        cwd=work, env={**os.environ, "PYTHONUTF8": "1", "MAPLE_NO_NATIVE": "1"}, check=True
    )
    resolved = json.loads((work / "fonts/build-config.json").read_text("utf-8"))
    check(resolved["width"] == config["width"] and resolved["nerd_font"]["mono"],
          "Unexpected Maple width or icon configuration")
    check(resolved["standard_zero"] == config["standard_zero"], "Unexpected zero semantics")
    if not normal_preset:
        check(resolved["feature_freeze"] == defaults["feature_freeze"], "Unexpected Maple feature configuration")
    stem = resolved["family_name"].replace(" ", "")
    var = work / "fonts/Variable-NFMono"
    return [var / f"{stem}-NFM{suffix}[wght].ttf" for suffix in ("", "-Italic")]


def variation_sequences(font):
    for table in font["cmap"].tables:
        if table.format == 14:
            for selector, entries in table.uvsDict.items():
                for cp, name in entries:
                    yield cp, selector, name


def rename_font(font, donor, profile, release, weight, weight_class, italic):
    names = font["name"]
    family, family_zh = profile["family"], profile["family_zh"]
    version = release["version"]
    style = ("Italic" if weight == "Regular" else weight + " Italic") if italic else weight
    ps_name = family.replace(" ", "") + "-" + style.replace(" ", "")
    linked_family = family if weight in ("Regular", "Bold") else f"{family} {weight}"
    linked_family = linked_family.replace(" Oblique Han", " Obl")
    check(len(linked_family.encode("utf-16-le")) <= 62, "GDI family name too long")
    linked_style = style if weight == "Bold" else ("Italic" if italic else "Regular")
    replacements = {
        0: "\n".join([names.getDebugName(0), donor["name"].getDebugName(0), release["copyright"]]),
        1: linked_family, 2: linked_style, 3: f"{ps_name};{version}",
        4: f"{family} {style}", 5: "Version " + version, 6: ps_name,
        8: release["publisher"], 9: release["designer"], 10: release["description_en"],
        11: release["website"], 12: release["website"], 16: family, 17: style,
        19: release["sample_en"],
    }
    for index, value in replacements.items():
        names.removeNames(nameID=index)
        names.setName(value, index, 3, 1, 0x409)
    localized = {1: family_zh + ("" if weight in ("Regular","Bold") else " " + weight), 2: linked_style,
                 4: f"{family_zh} {style}", 10: release["description_zh"],
                 16: family_zh, 17: style, 19: release["sample_zh"]}
    for index, value in localized.items():
        names.setName(value, index, 3, 1, 0x804)
    bold = weight == "Bold"
    font["OS/2"].usWeightClass = weight_class
    os2 = font["OS/2"]
    os2.achVendID = release["vendor_id"]
    os2.fsSelection = ((os2.fsSelection & ~0x61) | int(italic) | int(bold) << 5
                       | int(not italic and not bold) << 6)
    font["head"].macStyle = (font["head"].macStyle & ~3) | int(bold) | int(italic) << 1
    font["head"].fontRevision = float(version)
    return ps_name


def shape(font, text, features=None):
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(font, buf, features or {})
    return [(i.codepoint, p.x_advance, p.x_offset, p.y_offset)
            for i, p in zip(buf.glyph_infos, buf.glyph_positions)]


def verify(path, base_path, selected, cells, unit):
    base = hb.Font(hb.Face(base_path.read_bytes()))
    result = hb.Font(hb.Face(path.read_bytes()))
    for features in [None, {"zero": False}, {"zero": True}]:
        check(shape(result, "0", features) == shape(base, "0", features),
              f"Zero variant differs from the configured Maple base: {features}")
    with TTFont(path, checkChecksums=2) as font:
        font.ensureDecompiled()
        cmap = font.getBestCmap()
        for cp, advance in selected.items():
            check(font["hmtx"][cmap[cp]][0] == advance, f"Bad width at U+{cp:04X}")
        for cp in [*range(32, 127), 0xE0B0, 0xF013, 0xF17C]:
            check(font["hmtx"][cmap[cp]][0] == unit, f"Bad Maple cell at U+{cp:04X}")
    for sample in ["0OØ QJZzi1l @&%", "!= === => -> |> <|", "e\u0301", "\ue0b0\uf013\uf17c"]:
        for features in [None, {"calt": False}, {"zero": True, "cv03": True}]:
            check(shape(result, sample, features) == shape(base, sample, features),
                  f"Maple shaping changed for {sample!r}")
    for sample, count in [("A中B", 2 + cells), ("国鬱，。", 4*cells),
                          ("⌀60 H7/g6", 9), ("⌀", 1)]:
        shaped = shape(result, sample)
        check(all(gid for gid, *_ in shaped) and sum(v[1] for v in shaped) == count * unit,
              f"Bad shaped width or missing glyph for {sample!r}")


def verify_vertical(path, mapping, cells, unit, contextual_ellipsis):
    face = hb.Font(hb.Face(path.read_bytes()))
    with TTFont(path) as font:
        cmap = font.getBestCmap()
        for char in "中十，。、「」（）《》…—":
            name = cmap[ord(char)]
            buf = hb.Buffer()
            buf.add_str(char)
            buf.direction, buf.script, buf.language = "ttb", "Hani", "zh"
            hb.shape(face, buf)
            target = mapping.get(name, name)
            check(font.getGlyphName(buf.glyph_infos[0].codepoint) == target,
                  f"Vertical substitution failed: {char} in {path.name}")
            pos = buf.glyph_positions[0]
            check(pos.y_advance == -font["vmtx"][target][0] and pos.x_advance == 0,
                  f"Vertical advance failed: {char} in {path.name}")
            if char in "，。（）《》…—":
                check(name != target, f"Missing vertical alternate: {char}")
        if contextual_ellipsis:
            for count in (2,3,4,7):
                run = shape(face, "…" * count)
                check(len(run) == count and {g for g,*_ in run} == {font.getGlyphID("ellipsis.full")}
                      and all(a == cells*unit for _,a,*_ in run), "Contextual ellipsis")
        mark = hb.Buffer()
        mark.add_str("十\u302a")
        mark.direction, mark.script, mark.language = "ttb", "Hani", "zh"
        hb.shape(face, mark, {"vert": True})
        check(len(mark.glyph_positions) == 2 and mark.glyph_positions[-1].y_advance == 0
              and mark.glyph_positions[-1].x_offset != 0, "Vertical combining mark positioning")


def build_profile(base_path, maple_upright, donor, layer, component, profile, weight, weight_class,
                  italic, stage, work, config):
    additions, selected, donor_uvs, vertical, vert_map, feature, collision_stats = layer
    features = component.with_suffix(".fea")
    features.write_text(feature, encoding="utf-8")
    merged = stage / f"merged-{component.stem}-{italic}.ttf"
    python = MAPLE / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run([python, ROOT / "maple_static.py", base_path, component, features, merged,
                    json.dumps([italic, config["build"]["normal_preset"]])],
                   cwd=work, env={**os.environ, "PYTHONUTF8": "1", "MAPLE_NO_NATIVE": "1"}, check=True)
    with TTFont(merged, recalcTimestamp=False) as font:
        unit = font["hmtx"][font.getBestCmap()[48]][0]
        uvs = [item for item in variation_sequences(font) if item[0] not in additions]
        upm = font["head"].unitsPerEm
        axis = space_math_dots(font, unit)
        iso_dir = ROOT / config["iosevka"]["directory"]
        iso_path = iso_dir / f"Iosevka-{weight}.ttf"
        stem_index = config["stems"]["styles"].index(weight)
        with TTFont(iso_path) as iso:
            symbols, narrow_symbols, measurements = create_symbols(
                iso, iso_path, maple_upright, unit, profile["cells"], upm, axis,
                config["stems"]["han_single"][stem_index])
            iso_credit = iso["name"].getDebugName(0)
        cmap = font.getBestCmap() | additions
        for char, glyph in symbols.items():
            name = f"tg.engineering.u{ord(char):04X}"
            font["glyf"][name] = glyph
            font["hmtx"][name] = (unit if char == "⌀" else unit * profile["cells"]), glyph.xMin
            cmap[ord(char)] = name
        ss14_map = {}
        for char, glyph in narrow_symbols.items():
            wide_name = f"tg.engineering.u{ord(char):04X}"
            narrow_name = wide_name + ".narrow"
            font["glyf"][narrow_name] = glyph
            font["hmtx"][narrow_name] = unit, glyph.xMin
            vertical[narrow_name] = upm, round(0.88 * upm) - getattr(glyph, "yMax", 0)
            ss14_map[wide_name] = narrow_name
        if italic and config["maple"]["ligature"] and "f_f.liga" in font["glyf"] and 0xFB00 not in cmap:
            cmap[0xFB00] = "f_f.liga"
        fb = FontBuilder(font=font)
        fb.setupCharacterMap(cmap, uvs + donor_uvs or None)
        fallback_origin = round(0.88 * upm)
        glyf = font["glyf"]
        fb.setupVerticalMetrics({n: vertical[n] if n in vertical else (
            upm, fallback_origin - getattr(glyf[n], "yMax", 0)) for n in font.getGlyphOrder()})
        cell = unit * profile["cells"]
        fb.setupVerticalHeader(tableVersion=0x00011000, ascent=cell // 2,
                               descent=-(cell - cell // 2), lineGap=0,
                               caretSlopeRise=0, caretSlopeRun=1)
        font["post"].isFixedPitch = int(profile["cells"] == 1)
        font["OS/2"].recalcUnicodeRanges(font)
        font["OS/2"].recalcCodePageRanges(font)
        ps_name = rename_font(font, donor, profile, config["release"], weight, weight_class, italic)
        names = font["name"]
        names.setName("\n".join([names.getDebugName(0), iso_credit]), 0, 3, 1, 0x409)
        apply_defaults(font, config["selected"], italic, config["maple"]["ligature"])
        if ss14_map:
            add_ss14_feature(font, ss14_map)
        with TTFont(maple_upright) as upright:
            add_presentation_forms(font, upright, unit, config["stems"]["latin"][stem_index] * upm / 1000)
        finish_tables(font, config["epoch"], config["stems"]["latin"][stem_index]*upm/1000)
        path = stage / (ps_name + ".ttf")
        font.save(path)
    verify(path, base_path, selected, profile["cells"], unit)
    verify_vertical(path, vert_map, profile["cells"], unit, "lookup TGCenter" in feature)
    verify_engineering(path, unit, profile["cells"], measurements)
    print(f"{path.name}: {len(selected)} donor code points, shaping checks passed", flush=True)
    return path, measurements


def specimen_font(path, text):
    with TTFont(path) as font:
        options = subset.Options()
        options.layout_features = ["*"]
        font.flavor = "woff2"
        font.recalcTimestamp = False
        subsetter = subset.Subsetter(options)
        subsetter.populate(text=text)
        subsetter.subset(font)
        stream = io.BytesIO()
        font.save(stream)
    return base64.b64encode(stream.getvalue()).decode("ascii")


def ellipsis_specimen_data(fonts):
    result = {}
    for profile in ("2to1", "1to1"):
        if profile not in fonts:
            continue
        path = fonts[profile]
        hb_font = hb.Font(hb.Face(path.read_bytes()))
        states = {}
        with TTFont(path) as font:
            cell = font["hmtx"][font.getBestCmap()[48]][0]
            for calt, cv97 in ((1, 0), (0, 0), (1, 1), (0, 1)):
                samples = []
                for char, vertical in (("…", False), ("⋯", False), (".", False), ("…", True)):
                    for count in (1, 2):
                        buf = hb.Buffer()
                        buf.add_str(char * count * (3 if char == "." else 1))
                        buf.direction = "ttb" if vertical else "ltr"
                        buf.script, buf.language = "Hani", "zh"
                        hb.shape(hb_font, buf, {"calt": calt, "cv97": cv97})
                        names = [font.getGlyphName(g.codepoint) for g in buf.glyph_infos]
                        sources = set()
                        for name in names:
                            if name == "ellipsis.full" or name.startswith("tg.tricolon."):
                                sources.add("文楷 GB")
                            elif name in {"ellipsis", "ellipsismidhorizontal", "uni22EF", "period",
                                          "period_period_period.liga", "SPC"}:
                                sources.add("Maple")
                            else:
                                sources.add("来源待核对")
                        if vertical:
                            advance = -sum(p.y_advance for p in buf.glyph_positions)
                            size = f"纵向 {advance/font['head'].unitsPerEm:g} em"
                        else:
                            advance = sum(p.x_advance for p in buf.glyph_positions)
                            size = f"{advance/cell:g} 格"
                        samples.append(["、".join(sorted(sources)) + " · " + size, " + ".join(names)])
                states[f"{calt}{cv97}"] = samples
        result[profile] = states
    return result


def make_specimen(fonts, stage, version):
    template = (ROOT / "specimen-template.html").read_text("utf-8").replace("RELEASE_VERSION", version)
    page = template
    for key, path in fonts.items():
        page = page.replace("FONT_" + key, specimen_font(path, template))
    for key in {"2to1", "1to1"} - fonts.keys():
        page = re.sub(r'<section class="' + ("double" if key == "2to1" else "single")
                      + r'">.*?</section>', "", page, flags=re.S)
    page = re.sub(r'@font-face [^\n]+FONT_[^\n]+', "", page)
    page = page.replace("SAMPLE_FAMILY", "Single" if "1to1" in fonts else "Double")
    page = page.replace("ELLIPSIS_DATA", json.dumps(ellipsis_specimen_data(fonts), ensure_ascii=False))
    result = stage / "Regular-specimen.html"
    result.write_text(page, encoding="utf-8")
    return result


def static_maple(vf, axis, path, config, work):
    with TTFont(vf, recalcTimestamp=False) as font:
        instantiateVariableFont(font, {"wght": axis}, inplace=True, static=True)
        if "STAT" in font:
            del font["STAT"]
        font.save(path)
    if config.get("use_hinted", True):
        python = MAPLE / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        subprocess.run([python, "-c",
                        "import json,sys; from scripts.font_ops.hinting import autohint_static_fonts; "
                        "autohint_static_fonts(sys.argv[1], json.loads(sys.argv[2]))",
                        str(path), json.dumps(config.get("ttfautohint_param", {}))],
                       cwd=work, check=True)


def build_weight(vfs, axis, source, source_stem, row, config, rules, stage, include_italic):
    style, weight_class, latin, double, single = row
    bases = []
    for italic, vf in enumerate(vfs if include_italic else vfs[:1]):
        base = stage / f"base-{style}-{italic}.ttf"
        static_maple(vf, axis, base, config["maple"], vf.parents[2])
        bases.append(base)
    records = []
    work = vfs[0].parents[2]
    ref_path = work / "sources/cjk/variable-source/MapleMono-CJK-Base-VF.ttf"
    with TTFont(source) as donor, TTFont(ref_path) as template:
        for key in config["build"]["width_profiles"]:
            profile = config["profiles"][key]
            target = double if profile["cells"] == 2 else single
            layer = None
            for italic, base in enumerate(bases):
                slant = bool(italic and config["build"]["chinese_italic"] == "oblique")
                if layer is None or slant:
                    component = stage / f"component-{style}-{key}-{int(slant)}.ttf"
                    with TTFont(base) as probe:
                        angle = (config["build"].get("oblique_angle_single", 7.0)
                                 if profile["cells"] == 1 else -probe["post"].italicAngle) if slant else 0
                        outlines = WenKaiOutlines(source, donor, probe["head"].unitsPerEm,
                                                  double, target, source_stem)
                        layer = prepare_component(component, probe, donor, template,
                                                  outlines, rules, profile, angle,
                                                  config["maple"]["ligature"], config["dash_mode"])
                path, symbol_measurements = build_profile(base, bases[0], donor, layer, component, profile, style, weight_class,
                                     bool(italic), stage, work, config)
                result = measure_font(path)
                check(result["weight"] == weight_class, f"Weight metadata: {path.name}")
                units = result["upm"] / 1000
                check(abs(mean(result["H"]["vertical_stems"]) - latin * units) <= 0.51, f"H stem: {path.name}")
                check(abs(result["十"]["vertical_stems"][0] - otRound(target * units)) <= (1 if slant else 0.05),
                      f"Han stem: {path.name}")
                result.update(file=path.name, profile=key, style=style, italic=bool(italic),
                              maple_axis=axis, donor=source.name, donor_stem=source_stem,
                              engineering_strokes=symbol_measurements, han_contacts=layer[-1])
                records.append(result)
    return records


def weight_specimen(rows, stage, version):
    template = (ROOT / "weights-template.html").read_text("utf-8").replace("RELEASE_VERSION", version)
    css, lines = [], []
    for i, r in enumerate(rows):
        name = f"s{i}"
        data = specimen_font(stage / r["file"], json.loads(re.search(r"const text=(.*?);", template)[1]))
        css.append(f"@font-face{{font-family:{name};src:url(data:font/woff2;base64,{data})}}")
        ratio = r["profile"].replace("to", ":")
        lines.append(f'<tr><td>{r["weight"]} {r["style"]}</td><td>{ratio}</td>'
                     f'<td>{"斜体" if r["italic"] else "正体"}</td>'
                     f'<td style="font-family:{name}" class="sample"></td></tr>')
    path = stage / "Weight-specimen.html"
    path.write_text(template.replace("/* FONTS */", "\n".join(css))
                    .replace("<!-- ROWS -->", "\n".join(lines)), encoding="utf-8")
    return path


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--all-weights", action="store_true",
                      help="Build all five weights, full TTCs, and basic 4-style RIBBI TTCs")
    mode.add_argument("--basic-weights", action="store_true",
                      help="Build only Regular and Bold weights and basic 4-style RIBBI TTCs")
    cli.add_argument("--chinese-italic", choices=["upright", "oblique"],
                     help="Override the Chinese outlines used in italic faces")
    cli.add_argument("--maple-work-root", type=Path, default=ROOT / "upstream")
    cli.add_argument("--config", type=Path, default=ROOT / "regular.toml")
    cli.add_argument("--output-root", type=Path, default=ROOT / "dist")
    args = cli.parse_args()
    lock = tomllib.loads((ROOT / "sources.lock.toml").read_text("utf-8"))
    config = tomllib.loads(args.config.read_text("utf-8"))
    config["epoch"] = int(os.environ.get("SOURCE_DATE_EPOCH", config["release"]["timestamp"]))
    os.environ.update(SOURCE_DATE_EPOCH=str(config["epoch"]), PYTHONHASHSEED="0")
    config["iosevka"] = lock["iosevka"]
    iso_dir = ROOT / lock["iosevka"]["directory"]
    for name, digest in lock["iosevka"]["sha256"].items():
        check(hashlib.sha256((iso_dir / name).read_bytes()).hexdigest() == digest,
              f"Iosevka input checksum mismatch: {name}")
    if args.chinese_italic:
        config["build"]["chinese_italic"] = args.chinese_italic
    version = config["release"]["version"]
    check(re.fullmatch(r"[0-9]{1,4}\.[0-9]{3}", version), "Expected release version X.YYY")
    check(re.fullmatch(r"[ -~]{4}", config["release"]["vendor_id"]), "Expected four ASCII vendor characters")
    output_dir = args.output_root / ("v" + version)
    if config["build"]["chinese_italic"] == "oblique":
        output_dir = output_dir / "oblique"
        for profile in config["profiles"].values():
            profile["family"] += " Oblique Han"
            profile["family_zh"] += " 斜汉"
    profiles = config["build"]["width_profiles"]
    check(bool(profiles) and len(profiles) == len(set(profiles))
          and set(profiles) <= config["profiles"].keys(), "Invalid width_profiles")
    check(config["build"]["chinese_italic"] in ("upright", "oblique"), "Invalid chinese_italic")
    check_checkout(MAPLE, lock["maple"]["commit"])
    check_checkout(WENKAI, lock["wenkai_gb"]["commit"])
    donors = []
    for kind in ("light", "regular", "medium"):
        source = WENKAI / lock["wenkai_gb"][kind]
        check(hashlib.sha256(source.read_bytes()).hexdigest() == lock["wenkai_gb"][kind+"_sha256"],
              f"WenKai input checksum mismatch: {kind}")
        with TTFont(source) as font:
            donors.append((source, stem(font, "十")))
    native, config["selected"] = native_options(config)
    for name, expected in lock["nerd_fonts"]["sha256"].items():
        check(hashlib.sha256((ROOT/name).read_bytes()).hexdigest() == expected, f"NF notice mismatch: {name}")
    vfs = build_maple(native, lock["maple"]["commit"], config["build"]["normal_preset"], args.maple_work_root)
    resolved = json.loads((vfs[0].parents[1] / "build-config.json").read_text("utf-8"))
    config["resolved_freeze"] = resolved["feature_freeze"]
    config["dash_mode"] = resolved["feature_freeze"]["cv98"]
    # --normal can hard-freeze additional tags after Maple reads config.json.
    config["selected"] = [t for t in config["selected"] if resolved["feature_freeze"][t] == "ignore"]
    print("Building the selected WenKai GB profiles with Maple's static CJK merger.", flush=True)
    goals = config["stems"]
    weights = list(zip(*(goals[k] for k in ("styles", "classes", "latin", "han_double", "han_single")),
                       strict=True))
    if args.basic_weights:
        weights = [r for r in weights if r[0] in ("Regular", "Bold")]
    elif not args.all_weights:
        weights = [r for r in weights if r[0] == "Regular"]
    axes = choose_axes(vfs, [r[2] for r in weights])
    ranges = [tuple(int(x, 16) for x in r.split("-")) for r in config["wenkai"]["ranges"]]
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output_dir) as tmp:
        stage = Path(tmp)
        records = []
        with ProcessPoolExecutor(max_workers=min(3, len(weights))) as pool:
            jobs = []
            for row in weights:
                # In a tie choose the lighter original and add weight.
                source, native = min(donors, key=lambda d: (abs(d[1]-row[3]), d[1]))
                jobs.append(pool.submit(build_weight, vfs, axes[row[2]], source, native, row,
                                        config, ranges, stage, True))
            for job in jobs:
                records.extend(job.result())
        regular = {("italic_" if r["italic"] else "") + r["profile"]: stage / r["file"]
                   for r in records if r["style"] == "Regular"}
        outputs = [stage / r["file"] for r in records] + [make_specimen(regular, stage, version)]
        from feature_release import (write_audit, build_collections, verify_punctuation,
                                     verify_punctuation_shapes, verify_switches)
        double_paths = {(r["style"], r["italic"]): stage / r["file"] for r in records
                        if config["profiles"][r["profile"]]["cells"] == 2}
        for row in records:
            verify_switches(stage / row["file"], stage / f"base-{row['style']}-{int(row['italic'])}.ttf",
                            row["italic"], config)
            cells = config["profiles"][row["profile"]]["cells"]
            slanted = row["italic"] and config["build"]["chinese_italic"] == "oblique"
            verify_punctuation(stage / row["file"], cells, config["dash_mode"], slanted)
            reference = double_paths.get((row["style"], row["italic"]))
            if cells == 1 and reference and not slanted:
                verify_punctuation_shapes(stage / row["file"], reference)
        outputs.append(write_audit(stage, config))
        basic_rows = [r for r in records if r["style"] in ("Regular", "Bold")]
        if args.all_weights:
            outputs.append(weight_specimen(records, stage, version))
            outputs.extend(build_collections(stage, records))
        if len({r["style"] for r in basic_rows}) == 2 and all(
                {bool(r["italic"]) for r in basic_rows if r["style"] == s} == {False, True}
                for s in ("Regular", "Bold")):
            outputs.extend(build_collections(stage, basic_rows, suffix="-Basic"))
        reports = {"regular-measurements.json": [r for r in records if r["style"] == "Regular"]}
        if args.all_weights:
            reports["weight-measurements.json"] = records
        elif args.basic_weights:
            reports["basic-measurements.json"] = records
        for name, rows in reports.items():
            report = stage / name
            report.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            outputs.append(report)
        for folder,key,name in ((MAPLE,"maple","Maple-OFL.txt"),(WENKAI,"wenkai_gb","WenKaiGB-OFL.txt")):
            license_path = stage / name
            license_path.write_bytes(locked_file(folder,lock[key]["commit"],"OFL.txt"))
            outputs.append(license_path)
        for src,name in ((ROOT/"OFL.txt","Tiangong-OFL.txt"),(iso_dir/"OFL.txt","Iosevka-OFL.txt"),
                         (ROOT/"NerdFonts-LICENSE.txt","NerdFonts-LICENSE.txt"),
                         (ROOT/"NerdFonts-Audit.txt","NerdFonts-Audit.txt")):
            outputs.append(Path(shutil.copyfile(src,stage/name)))
        for path in outputs:
            path.replace(output_dir / path.name)


if __name__ == "__main__":
    main()
