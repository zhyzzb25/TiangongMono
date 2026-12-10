"""Create the self-contained A3 HTML specimen and printable pages from release TTFs."""

from html import escape, unescape
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import tomllib
import xml.etree.ElementTree as ET
from uuid import uuid4

from build_regular import ROOT, specimen_font
from engineering import SIGNS


SHORT_SAMPLES = {
    "cv01":"@ $ &", "ss06":"all ff ﬀ", "cv66":"|> <||", "calt":"!= =>",
    "cv98":"甲——乙", "cv99":"，。；", "cpct":"，。、", "ss01":"== !==",
    "ss03":"[iNfO]", "ss07":"T<U<V>>", "ss08":">>= -<<", "ss11":"|= &=", "ss14":"⏥⌭⌖⌱⌲⌳",
}


def feature_table(entries):
    rows = []
    for tag, scope, sample, description in entries:
        description = description.replace("DW", "2:1 等宽")
        sample = SHORT_SAMPLES.get(tag, sample).replace("\n"," ")
        klass = {"中文":"double", "斜体":"italic"}.get(scope, "single")
        language = "zh" if scope == "中文" else "ru" if tag in ("ss12","ss13") else "en"
        cells = "".join(f"""<td class="{klass} {color}" lang="{language}"
            style="font-feature-settings:'{tag}' {state}">{escape(sample)}</td>"""
                        for state,color in ((0,"off"),(1,"on")))
        rows.append(f'<tr><td class="tag">{tag}</td><td class="scope">{scope}</td>'
                    f'{cells}<td class="effect">{escape(description)}</td></tr>')
    return ('<table><thead><tr><th>标签</th><th>适用</th><th>关闭 · 0</th><th>开启 · 1</th><th>字形变化</th></tr></thead>'
            '<tbody>'+''.join(rows)+'</tbody></table>')


def export_pages(html, browser, rasterizer, page_count):
    with tempfile.TemporaryDirectory(dir=html.parent) as tmp:
        stage = Path(tmp)
        def print_pdf(source, output):
            subprocess.run([browser, "--headless=new", "--disable-gpu", "--disable-extensions",
                        "--disable-background-networking", "--no-first-run", "--no-default-browser-check",
                        "--user-data-dir="+str(stage/"browser"), "--no-pdf-header-footer",
                        "--run-all-compositor-stages-before-draw", "--virtual-time-budget=5000",
                        "--print-to-pdf="+str(output), source.as_uri()], check=True, timeout=120)
        source_pdf = stage/"typeset.pdf"
        print_pdf(html, source_pdf)
        def poppler(command):
            binary = Path(rasterizer)
            return str(binary.with_name(command + binary.suffix))
        extracted = subprocess.check_output([poppler("pdftotext"), "-layout", "-enc", "UTF-8", source_pdf, "-"])
        sheets = extracted.decode("utf8").rstrip("\f").split("\f")
        if len(sheets) != page_count:
            raise ValueError(f"Expected {page_count} A3 pages, got {len(sheets)}")
        pictures = []
        for i, content in enumerate(sheets, 1):
            footers = re.findall(rf"(\d+)\s*/\s*{page_count}\s*$", content, re.M)
            if footers != [str(i)]:
                raise ValueError(f"Review the footer and overflow on page {i}: {footers}")
            svg = stage/f"sheet-{i}.svg"
            subprocess.run([poppler("pdftocairo"), "-svg", "-f", str(i), "-l", str(i),
                            source_pdf, svg], check=True)
            tree = ET.parse(svg)
            if tree.find(".//{*}text") is not None or tree.find(".//{*}path") is None:
                raise ValueError(f"Expected outlined artwork on page {i}")
            pictures.append(f'<img src="{svg.name}">')
        artwork = stage/"outlined.html"
        artwork.write_text('<!doctype html><meta charset="utf-8"><style>'
                           '@page{size:A3 portrait;margin:0;background:#1e1e2e}*{margin:0}'
                           'html,body{background:#1e1e2e;print-color-adjust:exact}'
                           'body::before{content:"";position:fixed;inset:-3mm;background:#1e1e2e}'
                           'img{position:relative;display:block;width:297mm;height:420mm;break-after:page}'
                           'img:last-child{break-after:auto}</style>'+''.join(pictures), "utf8")
        pdf = stage/"Print-specimen.pdf"
        print_pdf(artwork, pdf)
        inventory = subprocess.check_output([poppler("pdffonts"), pdf]).splitlines()
        if len(inventory) != 2:
            raise ValueError("The outlined PDF still uses fonts")
        subprocess.run([rasterizer, "-r","180","-png",pdf,stage/"Print-specimen"], check=True)
        pages = sorted(stage.glob("Print-specimen-*.png"))
        if len(pages) != page_count:
            raise ValueError("Page count changed during outlining")
        for path in [pdf,*pages]:
            # A Chromium profile needs a private temp directory. Publish a
            # fresh copy with the release directory's inherited permissions.
            pending = html.parent / (".print-" + uuid4().hex)
            try:
                shutil.copyfile(path,pending)
                pending.replace(html.parent/path.name)
            finally:
                pending.unlink(missing_ok=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--export",action="store_true",help="Print the HTML to PDF and render each page to PNG")
    candidates = [Path(root)/app for root in filter(None, (os.getenv("ProgramFiles(x86)"),
                  os.getenv("ProgramFiles"),os.getenv("LOCALAPPDATA"))) for app in
                  ("Microsoft/Edge/Application/msedge.exe","Google/Chrome/Application/chrome.exe")]
    cli.add_argument("--browser",default=shutil.which("chromium") or shutil.which("google-chrome") or
                     next((str(p) for p in candidates if p.is_file()),None))
    cli.add_argument("--pdftoppm", default=shutil.which("pdftoppm") or "pdftoppm")
    args=cli.parse_args()
    config = tomllib.loads((ROOT/"regular.toml").read_text("utf8"))
    version = config["release"]["version"]
    credit = escape(config["release"]["credit"])
    folder = ROOT / "dist" / ("v"+version)
    page = (ROOT/"print-template.html").read_text("utf8").replace("RELEASE",version).replace("CREDIT",credit)
    interactive = (ROOT/"preview.html").read_text("utf8")
    catalog = json.loads(re.search(r'<script id="opentype-data"[^>]*>(.*?)</script>',
                                   interactive,re.S).group(1))
    tags = [e[0] for e in catalog]
    assert len(tags)==len(set(tags))
    order = ["calt","zero",*sorted(t for t in tags if t.startswith("cv")),
             *sorted(t for t in tags if t.startswith("ss"))]
    catalog.sort(key=lambda e: order.index(e[0]) if e[0] in order else len(order))
    groups = {"LETTER_TABLE": [], "SYMBOL_TABLE": [], "LAYOUT_TABLE": []}
    for entry in catalog:
        tag, scope = entry[:2]
        if scope in ("中文", "排版") or tag in ("ss12", "ss13"):
            group = "LAYOUT_TABLE"
        elif scope in ("正体", "斜体") and tag.startswith("cv"):
            group = "LETTER_TABLE"
        else:
            group = "SYMBOL_TABLE"
        groups[group].append(entry)
    for placeholder, entries in groups.items():
        page = page.replace(placeholder, feature_table(entries))
    titles = iter(re.findall(r"<h[12]>([^<>]+)</h[12]>", page))
    page_count = page.count('<section class="sheet')
    number = 0
    def footer(match):
        nonlocal number
        number += 1
        title = next(titles)
        return (f'<footer class="foot"><span>Tiangong Mono / DW · {version} · {credit}</span>'
                f'<span>{title}　{number} / {page_count}</span></footer>')
    page = re.sub('<footer class="foot"></footer>', footer, page)
    if number != page_count or next(titles, None) is not None:
        raise ValueError("Each specimen page needs a title and footer")
    weights = list(zip(config["stems"]["styles"],config["stems"]["classes"],strict=True))
    labels = {"Light":("（细体）","（细斜体）"), "Regular":("【常规】","【斜体】"),
              "Medium":("（中等）","（中斜体）"), "SemiBold":("（半粗体）","（半粗斜体）"),
              "Bold":("【粗体】","【粗斜体】")}
    rows = [f'<tr style="font-weight:{w}"><td>直</td><td>{labels[s][0]}</td><td>{s}</td>'
            f'<td>{"Italic" if s=="Regular" else s+" Italic"}</td><td>{labels[s][1]}</td>'
            '<td><i>斜</i></td></tr>' for s,w in weights]
    page = page.replace("WEIGHT_ROWS","".join(rows))
    demo = "轴承座 A7"
    signs, slants = [], []
    for ratio, kind in (("1:1","single"), ("2:1","double")):
        cells = "".join(f'<td class="{kind}">{c}</td>' for c in [*SIGNS,"10㎜","10mm"])
        signs.append(f'<tr><th>{ratio} 等宽</th>{cells}</tr>')
        slants.append(f'<tr><th>{ratio} 等宽</th><td class="{kind} italic">{demo}</td>'
                      f'<td class="oblique-{kind} italic">{demo}</td></tr>')
    page = page.replace("SIGN_ROWS","".join(signs)).replace("SLANT_ROWS","".join(slants))
    def grid(cells):
        return '<span aria-hidden="true" class="gridlines">'+'<span></span>'*cells+'</span>'
    page = page.replace('class="gridline">','class="gridline">'+grid(29))
    for family, cells in (("single",9), ("double",11)):
        label = f'class="{family} ruler">'
        page = page.replace(label, label+grid(cells))
    faces = []
    records = json.loads((folder/"weight-measurements.json").read_text("utf8"))
    for row in records:
        double = row["profile"]=="2to1"
        name = "TGDouble" if double else "TGSingle"
        if row["style"] == "Regular":
            # Decode the entities in the examples so that <, > and & survive subsetting.
            text = unescape(re.sub(r"<[^>]+>", "", page.split("<body>",1)[1])) + "0123456789. "
        else:
            style = row["style"]
            text = "直斜" if double else "".join(labels[style])+style+" Italic"
        data = specimen_font(folder/row["file"],text)
        faces.append(f"@font-face{{font-family:{name};font-weight:{row['weight']};"
                     f"font-style:{'italic' if row['italic'] else 'normal'};"
                     f"src:url(data:font/woff2;base64,{data}) format('woff2')}}")
    oblique = folder/"oblique"
    for row in json.loads((oblique/"regular-measurements.json").read_text("utf8")):
        if row["italic"]:
            kind = "Double" if row["profile"]=="2to1" else "Single"
            data = specimen_font(oblique/row["file"], demo)
            faces.append(f"@font-face{{font-family:TGTest{kind};font-weight:400;font-style:italic;"
                         f"src:url(data:font/woff2;base64,{data}) format('woff2')}}")
    licenses = "\n".join(p.read_text("utf8") for p in sorted(folder.glob("*.txt")))
    page = page.replace("/* FONTS */","\n".join(faces)).replace("</html>",
                        '<template id="licenses"><pre>'+escape(licenses)+'</pre></template></html>')
    out = folder/"Print-specimen.html"
    out.write_text(page,encoding="utf8")
    print(out)
    if args.export:
        if not args.browser:
            raise ValueError("Supply --browser with a Chromium executable")
        export_pages(out,args.browser,args.pdftoppm,page_count)


if __name__ == "__main__":
    main()
