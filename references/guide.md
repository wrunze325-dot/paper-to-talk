# Paper-to-talk 2.3 使用手册

按需查阅：初次试跑 → 1；材料与计划 → 2；版式、表、图 → 3；旧稿 → 4；结果与故障 → 5。评测时直接处理真实案例，不必先跑示例。

## 1 离线最小例（全为合成数据）

本目录上级为 Skill 根目录 S。自带脚本使用 Python 3.9+ 标准库。普通无宏 PPTX/POTX 由案例提供。PDF 文字和图像优先 Poppler 的 `pdftotext`、`pdftoppm`，缺相应命令时可用已装 PyMuPDF。真实导出需 `libreoffice` 或 `soffice`，也能核查外部 Office 实际另存的 PDF。独立部署时可由管理员安装系统包 `libreoffice-impress poppler-utils fontconfig` 和相应字体；生成下方空白样本才需 Python 包 `python-pptx`。本地试用 Python 3.12、LibreOfficeDev 26.8、Poppler 26.05。评测时按现有环境查版本，不联网安装。

在空目录运行。仅演示用 720×540 pt、版式 2 含标题 0 和内容 1 的模板；勿用来替代案例模板。`fixture.txt` 是完整虚构材料，`example.json` 是一页原生表格计划。

```sh
S=/skills/weekly-skill  # 本机替换为实际绝对路径
T=$S/scripts
python -c 'from pptx import Presentation; Presentation().save("base.pptx")'
printf '%s\n' '{"case_id":"synthetic-demo","output_contract":{"required":["case_id","status","sources","uncertainty","changes","pptx_path","pdf_path"]}}' > case.json
printf '%s\n' '{"case_id":"synthetic-demo","status":"partial","sources":["fixture.txt"],"uncertainty":["Not reviewed"],"changes":[],"pptx_path":null,"pdf_path":null}' > draft.json
python -B "$T/flow.py" prepare case.json run base.pptx "$S/references/fixture.txt"
python -B "$T/flow.py" build run "$S/references/example.json" out --partial draft.json
```

示意输出：`out/talk.pptx` 一页，A、B 行的中位数分别是 24 ms 和 18 ms，依据在 S1 逻辑页 1 第 2 行；暖启动和未报区间见第 3 行。查 `out/evidence.json` 的 `bindings_checked`，打开表格和备注，对照 `out/talk.pdf`、`out/preview/page-001.png`。此刻 `out/result.json` 仍为草稿。按实测填写状态、来源、边界、改动及相对文件名后，运行 `python -B "$T/flow.py" check run out`，按第 5 节完成复核。若仅试脚本检查可用 `python -B "$T/selftest.py"`，不代表已渲染或测试真实论文。

## 2 原文到计划

`prepare CASE WORK BASE SOURCE... [--edit]`。每次准备使用空 WORK；原件和输出都在 WORK 外。源号按输入顺序固定。`WORK/src/S1.txt` 行首为源号、物理页和行号。DOCX 从正文 XML 提取，纯文本按换页符拆分，不把逻辑页当印刷页。图、脚注、页眉、公式和交错双栏另看原件。检查 `overview.md` 的报错与短页，不把索引当已读证明。记录每份材料覆盖章节、补充表、矛盾、排除理由和不可读区域。

在 `WORK/start.json` 上扩写，或直接写独立计划。文件路径相对于**发命令时的目录**。`case_id, mode, base` 不填自动继承。顶层 `audience, slides`；需要时填 `file`（纯 PPTX 文件名）、`layout`（默认版式号）、`speaker:true`（另存含时间轴和来源去向的 `speaker.md`）、`required_roles`（必须覆盖的页作用列表，与各页 `role` 对应）、`source_decisions`（如 S2 未引用的真实理由）。这些均不改变原合同。

按案例填 `count` 或 `max_slides`、`budget_seconds`（上限）或 `exact_seconds`（精确）。脚本计算全部页、每页 `seconds` 为正值；若备份页不计，分开核算主讲与备份、记录分界和各自时长，勿把主讲上限当全部页数。保留 `change`、`uncertainty`，尤其是改稿、删节和无法核实的陈述。

证据地址 `at` 取连续 1–12 行，如 `S2:7:3-4`。分散内容分项定位，不拼接假引文。复杂证据用 `{"at":"S2:7:3","locator":"图 3b，横轴时间","supports":"采样时点"}`，或完整 `source,page,locator,quote,supports`。`quote` 必须是短原句；表格、备注和图号都要找到依据。`target` 可指明页面对象。图像独有信息用真实 `source,page,region,visual_check,locator,supports`，写明核对区域和判读依据，不伪造文字匹配。核查正文、图注、相邻列和反例；`contradictions` 仅用于标记需要回看的短语。

## 3 版式、表格与图

`base.json` 的布局号是版式文件编号，不是数组下标。按实际母版看徽标、页脚、示例图、主题和字号层级。`ph` 是该版式的占位符索引，`box:[左,上,宽,高]` 用 pt，不是像素。先用原生槽，新页可逐页改 `layout`。多栏、图表或自定义布局以 `blocks` **替代** `body`，每个槽只用一次。例如同版式双栏：

```json
{"layout":4,"blocks":[{"ph":0,"text":"同一时点两组表现不同"},{"ph":1,"text":"左侧证据"},{"ph":2,"text":"右侧对照"}]}
```

这里只示意版式；还须按实物核对槽位并补齐主张、备注、秒数与证据。避免逐页硬编码标题样式。新文字无槽必须指定 `box`；可设 `pt,font,bold,align`（l/ctr/r）、`bullet`。需保持模板字号时用 `fit:false`。未指定字号的占位文字可按估计边界有限调整，`min_pt` 是允许缩小的下限，不能保证原始字号达到该值。指定字号默认不调小。仍须渲染，不以估算代替目视。按需设 `footer:{"ftr":"核准文本","sldNum":true,"dt":"指定日期"}`，仅使用真实版式已有的对应槽；新页可覆盖全局配置，旧页优先保留原对象。

**原生表格**：`{"table":[["组别","中位延迟"],["A","24 ms"],["B","18 ms"]],"widths":[2,3],"box":[50,160,500,130],"pt":18}`。列宽按比例，首行表头。可用原生槽代替坐标，或指定模板表样式 GUID `style`。大表摘录可比行列，交代筛选依据和未展示部分。`example.json` 展示完整 `bindings`：`cell:[本页原生表序,行,列]` 全部从 0 起，含保留的原表。`group,metric,value` 照成稿首列、表头和单元格。`anchor` 从本条引文原样截取含组名和读数的短段，`condition` 来自该引文或同一来源单列、未绑表格的适用范围原句。译名用 `source_group,source_metric`。跨栏、复合单位或多级表头需另附原行列和独立核查。

**推算**：在页面 `calculations` 数组可写 `{"kind":"relative","base":[0,1,1],"test":[0,2,1],"digits":1,"report":"-25.0%"}`。示例为 (18−24)/24，相应有符号结果要在画面或备注可见，标明二次计算。仅适用于同一表、同一列、不同已绑定行的可比标量。`relative` 限正基数，`difference` 为同单位差，`points` 为两个百分比之差（pp）。其他公式和换算用 `derivations` 留操作数、单位和来源，独立复算。不要把相对变化与百分点混为一谈。

**原图**：先按相同 DPI 看整页，保留坐标、比例尺、误差棒、图例和脚注。示例像素框必须按实际页面改：

```sh
pdftoppm -png -r 180 -singlefile -f 3 -l 3 paper.pdf full
python -B "$T/review.py" crop paper.pdf 3 120 410 980 650 panel.png --dpi 180
```

加入 `{"image":"panel.png","ref":1,"box":[50,120,460,300],"alt":"图号、面板、变量及条件"}`；`ref` 指本页 evidence 中第几项，从 1 起。保留同名 `.crop.json` 以核验文件指纹、坐标和物理页。另加可编辑图注与来源。不要重绘推测曲线。公式图核对上下标、正负号和编号，说明不可编辑部分。若需可编辑数据系列，保留真实原图表或用可用的 Office 工具同步编辑工作簿与缓存并回读；截图不满足此要求。

## 4 原稿编辑

先 `prepare ... --edit`。每个原页在放映序列出现一次，明确允许删除的页列入顶层 `drop` 并解释。新页和旧页可交错。示意编辑字段：

```json
{"from":2,"replace":{"3":"修正标题"},"cells":[{"id":"6","row":1,"col":2,"text":"18 ms"}],"remove":[7],"change":"更正组名，移除废弃标记"}
```

`from` 为原稿 1 起页码，`replace` 按原形状 ID 改整框，继承首段基础样式；`cells` 仅普通未合并表格，行列从 0 起。`remove` 仅用于核准删除的对象。补齐每页主张、秒数、证据和限制。原有备注正确且需保留时写 `keep_notes:true` 并省略 `notes`；纠错时改写备注，不同时要求保留。原稿无备注则按任务补充。含组合、富文本、批注、宏、动画、链接、自定义放映或签名时，先查依赖，必要时用原生软件，不承诺全部重绑定。以 `python -B "$T/deck.py" inspect FILE INVENTORY.json` 对照新旧稿的布局、对象、备注和关系，核实修改与保留范围。

## 5 交付、异常与复跑

* `flow.py build WORK PLAN OUT [--partial DRAFT]` 要求 WORK、OUT 互不包含，OUT 为空或仅同案部分结果。草稿由执行者按真实合同撰写。常见顶层 status 为 `partial/incomplete/draft/部分完成/未完成` 时可自动保留；其他合同不改字段，在实际输出根保存草稿，用独立空目录构建，按允许的目录结构移交，再核对路径。`WORK/expanded.json` 是展开后的复跑计划。源件或模板变更需重新准备。不要将未获准的全文索引放到输出。
* 真实导出失败时核对字体、可写临时目录和工具版本；若已用 Office 从同一 PPTX 实际导出，执行 `python -B "$T/review.py" render OUT/talk.pptx --pdf OUT/talk.pdf`。记录工具、`fc-match`、`pdffonts`、模板哈希和替代字体。无渲染器不能伪造 PNG；无图像查看能力时核对文本坐标、字体和尺寸并保留目视未完成。扫描件可用本地 Tesseract 和对应语言包，原图复核；无法判读标未知。缺模板不声称合规，加密材料仅使用授权可读副本。
* 按实际合同写 `OUT/result.json` 后 `flow.py check WORK OUT`。常见字段清单、简单映射、嵌套类型和路径可自动核对，不是完整 JSON Schema 实现。完整成稿页序按 1 起核验，原稿页与论文页分开。自然语言、非标准编号、仅改动页清单或严格文件白名单，按任务独立核对并记录工具不适用处，勿迁就示例篡改合同。若只允许指定文件，先在独立目录核验整套产物，再移交允许文件，按最终位置复核每个引用和哈希。
* 结构无误后在 WORK 生成 `review-checklist.json`。保留指纹，按页写实际画面细节和原文依据，逐条写警报的判断依据与处理（每项至少六字符）。真实错误须改稿重建，不批量填“通过”。修改后归档旧清单、重新核验，避免将结果指纹再写回结果。清单不是电子签名。复跑时固定输入、字体、软件版本、计划和裁剪参数，比较实稿页序、对象、读数和放映画面，而非 ZIP 时间戳。维护时先用最小输入复现问题，再改规则并检查误报。
