# 天工等宽 · Tiangong Mono

天工等宽是一款面向中西文工程制图与技术混排的开源等宽字体（当前版本 `1.006`）。设计参考 GB/T 14691-93《技术制图——字体》比例理念，整合 **Maple Mono**（西文与单格 Nerd Fonts 图标）、**霞鹜文楷等宽 GB**（中文、假名与标点）以及 **Iosevka**（工程几何符号），提供 **1:1** 与 **2:1** 两种字宽家族，每款家族均包含 Light、Regular、Medium、SemiBold、Bold 五档字重及配套西文斜体。

[下载正式版 (Releases)](https://github.com/zhyzzb25/TiangongMono/releases/latest) · [发行说明](发行说明.md) · [本地构建与维护](构建与维护.md) · [六页 A3 样张 PDF](dist/v1.006/Print-specimen.pdf) · [离线样张 HTML](dist/v1.006/Print-specimen.html) · [本地交互预览（需本地构建）](preview.html) · [字体许可](OFL.txt) · [脚本许可](SCRIPTS-LICENSE.txt)

---

## 字体家族与字宽

以下以 `1000` 设计单位为一 em；每个家族同时提供**完整版**（5 字重 × 正斜体共 10 款，约 `119–120 MiB`）与**基本版**（`Regular / Italic / Bold / BoldItalic` 四款 RIBBI，约 `47–48 MiB`）。

| 家族名称 | 中文名称 | 西文 / 汉字宽度 | 适用场景 | 完整版（10 款） | 基本版（4 款 RIBBI） |
|---|---|---:|---|---|---|
| `Tiangong Mono` | 天工等宽 | 600 / 600（1:1） | 图框尺寸标注、公差、零件明细栏及逐格对齐表栏 | `TiangongMono.ttc` | `TiangongMono-Basic.ttc` |
| `Tiangong Mono DW` | 天工等宽 DW | 600 / 1200（2:1） | 以汉字为主的技术正文、图纸附注、代码与注释混排 | `TiangongMonoDW.ttc` | `TiangongMonoDW-Basic.ttc` |

> **选包提示：** 同一家族的完整版与基本版共用相同字体族名，**请勿重复安装两个版本**；AutoCAD、Office 与轻量安装推荐 **基本版（`-Basic.ttc`）**，现代编辑器与多字重排版推荐 **完整版**。

默认版本采用**西文斜体 + 直立汉字**以保证工程标注对齐；本地构建时可通过 `--chinese-italic oblique` 生成中文随西文倾斜的 `Oblique Han` 变体（1:1 倾角 `7°`，2:1 沿用 `10°`）。

---

## 下载、安装与特性配置

1. **下载安装包：** 前往 [GitHub Releases](https://github.com/zhyzzb25/TiangongMono/releases/latest) 按需下载对应 `.ttc` 集合，并可用同页附带的 `SHA256SUMS.txt` 校验完整性。
2. **安装与升级：**
   - **Windows：** 右键 `.ttc` 选择「为所有用户安装」（或在「设置 → 个性化 → 字体」中拖入）。升级版本时建议先关闭占用字体的终端/编辑器，再卸载旧版后重新安装。
   - **macOS：** 双击 `.ttc` 通过「字体册」安装，或放入 `~/Library/Fonts/`。
   - **Linux：** 复制到 `~/.local/share/fonts/` 后执行 `fc-cache -fv`。
3. **常用 OpenType 开关示例：**

```jsonc
// VS Code settings.json（按需组合：dw 单格几何符号 ss14、斜杠零 zero、有间隙 @ cv69、连续破折号 cv98）
{
  "editor.fontFamily": "'Tiangong Mono DW', 'Tiangong Mono', monospace",
  "editor.fontLigatures": "'calt' 1, 'ss14' 1, 'zero' 1, 'cv69' 1, 'cv98' 1"
}
```

- **Windows Terminal（`settings.json` 对应 `defaults` 或 `profiles.list`）：** `"font": { "face": "Tiangong Mono DW", "features": { "ss14": 1, "zero": 1 } }`
- **CSS / 网页排版：** `font-family: "Tiangong Mono DW", monospace; font-feature-settings: "ss14" 1, "zero" 1, "cv98" 1;`

---

## 设计亮点与特性

- **五档等差字重校准：** 基于 `0.50 em`（`H`）与 `0.60 em`（「十」）截面逐档反求 Maple 轴值并补偿文楷轮廓，五档输出正斜体均匀递增（`H` 竖干 `58 → 90`、2:1「十」`60 → 92`、1:1「十」`45 → 69`）。
- **1:1 字面保留与跨字避让：** 1:1 标点沿用同字重文楷自然轮廓并在单格内按开闭/句读侧向定位；汉字通过 24 垂直分带左右外包络检测跨格碰笔风险，仅对确有接触的边缘外八分之一格做局部微收，在不牺牲汉字字面大小的前提下消除粘连。
- **工程符号与光学单位：** 内置取自 Iosevka 的 16 项几何与形位公差符号（`⏥ ⌭ ⌖ ⌓ ⌒ ⌯ ⌰ ⟂ ⌴ ⌵ ⌮ ⏢ ⏊ ⌱ ⌲ ⌳`）与单格正圆直径号 `⌀`，五档线宽逐一校准；DW 版默认占两格，开启 `ss14` 可一键切为单格（600）以兼容按单列算宽的终端。`㎜ ㎝ ㎞ ㎡ ㎥ ㎛ ㎚ ㎫ ㎪ ㎐` 由同档 Maple 正体字母及齐头上标按光学字距组合。
- **69 项 OpenType 特性与独立反选：** 保留点心零默认（开启 `zero` 变斜杠零），并将 `cv01`、`cv03`、`cv06`、`cv07`、`cv09`、`cv35`、`cv40`、`cv42`、`cv66`、`ss06` 与反向 `cv69` 设为默认外观同时保留应用内独立开关；支持 Maple v8.0 新增的 `cv47` 卷尾斜体 `f`；单字符 `ﬀ`（`U+FB00`）在正斜体均占一格且已补偿竖干（正体联动 `cv11`，斜体联动 `cv32`/`cv44`/`cv47`/`ss06`）；数学省略号 `⋯` 点心距固定为 `200` 单位；支持双家族 `cv98` 连续破折号无缝衔接与文楷竖排规则（`vert`）。
- **共享字库 TTC 与可复现构建：** 默认发行版 TTC 在同字重正斜体之间共享 `glyf`/`loca`（完整 10 款包约 `119–120 MiB`，基本 4 款 RIBBI 包约 `47–48 MiB`），全项目由 [sources.lock.toml](sources.lock.toml) 锁定上游版本与校验和，支持固定时间戳比特级复建及 GitHub Actions 自动化验证。

---

## 完整六页样张预览

在 GitHub 可直接浏览下方六页 PNG 或打开 [六页转曲 PDF](dist/v1.006/Print-specimen.pdf)；下载 [离线样张 HTML](dist/v1.006/Print-specimen.html) 可在浏览器中直接选择复制文字；本地全量构建后打开 [preview.html](preview.html) 可自定义文字、切换深/浅主题并试排全部 69 项开关。

### 1. 双家族与设计说明

![第 1 页：双家族与设计说明](dist/v1.006/Print-specimen-1.png)

### 2. 工程制图、混排与工程符号/单位

![第 2 页：工程制图与混排](dist/v1.006/Print-specimen-2.png)

### 3. 1:1 字格、五档字重与真实中文斜体

![第 3 页：字形、五档字重与真实中文斜体](dist/v1.006/Print-specimen-3.png)

### 4. 正体与斜体字母数字 OpenType 开关

![第 4 页：正体与斜体字形开关](dist/v1.006/Print-specimen-4.png)

### 5. 符号与编程连字 OpenType 开关

![第 5 页：符号与编程连字](dist/v1.006/Print-specimen-5.png)

### 6. 中文特性、DW `ss14` 与横竖排对照

![第 6 页：中文特性与横竖排对照](dist/v1.006/Print-specimen-6.png)

更多对照与数据：[Regular 横竖排与省略号对照](dist/v1.006/Regular-specimen.html) · [五档字重并排对照](dist/v1.006/Weight-specimen.html) · [逐款字干与符号测量](dist/v1.006/weight-measurements.json) · [OpenType 特性审计包](dist/v1.006/feature-audit.zip)

---

## 本地构建与检验

首次准备 Python 3.12 环境与上游仓库请按 [构建与维护](构建与维护.md) 操作。准备完成后，在项目根目录（Windows PowerShell）运行：

```powershell
# 全量构建两个家族的五档正体与斜体（同步输出完整版与基本版 TTC 至 dist/v1.006/）
.\.venv\Scripts\python.exe build_regular.py --all-weights

# 仅构建基本四款 RIBBI 字重（Regular / Italic / Bold / BoldItalic 与 -Basic.ttc）
.\.venv\Scripts\python.exe build_regular.py --basic-weights

# 校验上游版本锁、文档与校验和同步、轻量规则测试
.\.venv\Scripts\python.exe audit_upstream.py --check-lock
.\.venv\Scripts\python.exe sync_release.py --check
.\.venv\Scripts\python.exe -m unittest test_font_rules -v

# （可选）生成中文斜体试样并导出六页 A3 样张
.\.venv\Scripts\python.exe build_regular.py --chinese-italic oblique
.\.venv\Scripts\python.exe build_print_specimen.py --export --pdftoppm pdftoppm.exe
```

安装包字节数与 SHA-256 校验值见 [发行说明](发行说明.md)。

---

## 致谢与引用的开源项目

天工等宽的诞生离不开以下优秀的开源字体、图标集与排版工程工具：

### 字体与图标来源

| 项目 | 版本 | 作者 / 维护者 | 本项目采用部分 | 许可 |
|---|---|---|---|---|
| [Maple Mono](https://github.com/subframe7536/maple-font) | `v8.0` | [@subframe7536](https://github.com/subframe7536) 及贡献者 | 西文字符、编程连字、OpenType 特性体系与静态合并管道 | SIL OFL 1.1 |
| [霞鹜文楷等宽 GB](https://github.com/lxgw/LxgwWenkaiGB) | `v1.531-beta.1` | [@lxgw](https://github.com/lxgw)（基于 [Klee](https://github.com/fontworks-fonts/Klee)，Fontworks） | 汉字、假名、中文标点轮廓及竖排排版规则 | SIL OFL 1.1 |
| [Iosevka](https://github.com/be5invis/Iosevka) | `v34.9.1` | Renzhi Li（Belleve Invis）及贡献者 | 16 项工程几何与形位公差符号及直径符号 `⌀` | SIL OFL 1.1 |
| [Nerd Fonts](https://github.com/ryanoasis/nerd-fonts) | `v3.5.1` | Ryan L McIntyre 及各图标库作者 | 单格终端与开发图标集（随 Maple NF Mono 引入） | MIT / CC BY 4.0 / SIL OFL 1.1 等 |

### 构建与验证工具

- [fontTools](https://github.com/fonttools/fonttools)：字体表读写、轮廓变换、子集化（WOFF2）与 TTC 共享字库打包。
- [FreeType](https://freetype.org/) / [freetype-py](https://github.com/rougier/freetype-py)：定向轮廓偏移增减重、分带碰撞栅格扫描与工程符号校准。
- [HarfBuzz](https://github.com/harfbuzz/harfbuzz) / [uharfbuzz](https://github.com/harfbuzz/uharfbuzz)：跨脚本、横竖排及 OpenType 开关自动化塑形回归验证。
- [ttfautohint](https://freetype.org/ttfautohint/) & [Brotli](https://github.com/google/brotli) & [Poppler](https://poppler.freedesktop.org/)：西文屏幕提示、样张网页字体压缩与六页 A3 转曲 PDF/PNG 导出。

---

## 许可与署名

本项目整合与发布的字体成品遵循 **SIL Open Font License 1.1**（[OFL.txt](OFL.txt)），仓库内原创构建脚本（`*.py`）、模板与工作流遵循 **MIT License**（[SCRIPTS-LICENSE.txt](SCRIPTS-LICENSE.txt)）。制作与整合署名为 `zhyzzb25`（样张署名 `@ZHY`，厂商代码 `Z_HY`），并严格遵守各上游组件的版权声明与保留字体名称（RFN）条款：

- [天工等宽字体许可 (OFL.txt)](OFL.txt) · [构建脚本许可 (MIT)](SCRIPTS-LICENSE.txt)
- [Maple Mono 许可](dist/v1.006/Maple-OFL.txt) · [霞鹜文楷 GB 许可](dist/v1.006/WenKaiGB-OFL.txt) · [Iosevka 许可](dist/v1.006/Iosevka-OFL.txt)
- [Nerd Fonts 许可汇总](NerdFonts-LICENSE.txt) · [Nerd Fonts 来源审计](NerdFonts-Audit.txt) · [上游版本锁](sources.lock.toml)
