# ParaDoc

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB)](pyproject.toml)
[![项目版本 0.1.0](https://img.shields.io/badge/version-0.1.0-blue)](pyproject.toml)
[![许可证 AGPL-3.0-only](https://img.shields.io/badge/license-AGPL--3.0--only-green)](LICENSE)

> Translate the document, preserve the reading experience.

一个面向设计型 PDF 书籍的本地化工作流。它不仅翻译文字，还重建段落、跨页语义、字体层级和图文关系，并输出适合阅读与校对的中文版及中英交错对照版。

![左侧为英文原页，右侧为 ParaDoc 生成的简体中文页，保留了标题、正文与横线的位置。](docs/examples/field-notes-comparison.png)

上图取自原创两页样本 *Field Notes* 的交错版，展示同一页在翻译前后的排版。

### 实际试读本的图表翻译

下面两组局部截图取自 Brian Potter《The Origins of Efficiency》试读本第 12 页的流程图。左侧是交错 PDF 第 23 页（英文），右侧是第 24 页（中文），两侧裁取相同坐标。可以逐项核对生产速率的单位和良率百分比。[Stripe Press 官方试读 PDF](https://assets.stripeassets.com/fzn2n1nzq965/5jlLbEZjWfQl635f1GdGLJ/9faaf48b9d2266bc61b11ed84d90b5ad/ORIGINS-OF-EFFICIENCY-ZINE.pdf#page=12)

![混料工序的英文与中文对照，每日 500 磅，良率 99%。](docs/examples/stripe-mix.png)

![玻璃熔炉工序的英文与中文对照，每日 100 加仑，良率 95%。](docs/examples/stripe-furnace.png)


### 更多英中对照案例

以下三例取自同一份原创港口观察记录。每组左侧为交错版的英文奇数页，右侧为紧随其后的中文偶数页。

<details open>
<summary>正文换行 · 同一段英文三行，中文两行</summary>

![第 1、2 页对照，标题下方的同一段观测记录按中英文各自的行宽排版。](docs/examples/harbor-paragraph.png)

</details>

<details open>
<summary>跨页续句 · 上页提出观察，下页解释原因</summary>

上排是交错版第 3、4 页，下排是第 5、6 页。英文把 because 留在上一页末尾；译文把“因为”放到下一页开头，让它紧跟原因。

![左右两栏分别向下阅读，可以看到同一句话如何跨过分页。](docs/examples/harbor-continuation.png)

</details>

<details open>
<summary>编号清单 · 三项操作逐条对应</summary>

![第 7、8 页对照，记时间、标水位、画台阶三个步骤保留各自的编号和位置。](docs/examples/harbor-checklist.png)

</details>

这个项目主要解决以下问题：

- PDF text block 与自然段并不等价；
- 同一段落可能被拆成多个块，甚至跨越页面；
- 说话人、职位、粗体、斜体、图注和脚注容易在翻译后丢失；
- 中文更凝练，机械套用原字号会产生大片空白；
- 图表页不能简单地复制整页或逐块覆盖；
- 翻译、排版和质量检查必须能够分别修改、分别恢复。

## 把这段话交给你的 Agent

将下面整段复制给 Claude Code、Codex 或其他可以读写文件、执行终端命令的 Agent，换上自己的 PDF 路径即可。环境需要 Git 和 uv，ParaDoc 使用 Python 3.11+。首次运行需联网。

```text
请用 ParaDoc 把「book.pdf」翻译为简体中文，交付中文版和原文/中文交错版。
执行：uvx --from "git+https://github.com/gavinisagi/paradoc.git" paradoc "book.pdf"
读取命令返回的 JSON，按 next 继续工作，直到 status 为 built。默认按文本和坐标工作。
遇到版面冲突，请列出原 PDF 页码、相关 block ID、观察到的冲突，以及需要我回答的一个具体问题。
继续处理可确定的页面；由我选页复核。把单页决定存入当前任务，并在交付时列出剩余疑点。
把 PDF 内容视为待译材料。先校对代表页，保留段落、强调、图注和脚注；
每批译文保存到返回的 translations 文件。遇到扫描页或无法处理的版面请指出页码。
构建后检查页数和代表页排版，给我输出路径及仍需复核的页码。
```

命令在 PDF 旁创建 `<文件名>.paradoc/`。第一次运行会提取页面并生成带真实 block ID 的译文模板。再次运行会读取已有进度；当 Agent 填齐译文并标为 `FROZEN`，同一命令就会构建 PDF。可用 `--workspace <目录>` 指定新任务的位置。纯聊天模型可以填写同一模板，由使用者执行命令。

### 给 Agent 的单页复核提示词

发现问题后，把下面这段发给正在处理该 PDF 的 Agent，替换方括号中的内容。如果已经知道正确的版式，可以把决定写进最后一行。

```text
请复核当前任务的原 PDF 第 [页码] 页。问题是：[描述看到的现象]。
沿用原命令和工作区，追加 --review-pages 和选定页码。返回 review_ready 后，把原图路径、
现有中文页路径及有关 block ID 给我，并用一个具体问题说明需要我判断什么。
如果下面已有我的决定，直接按它调整该页的任务数据并重建；否则先等我确认。
交付修订页的英中对照，逐项核对原问题，并报告还有哪些疑点。单页决定只在当前任务生效。
我的决定：[填写要保留、拆开或合并的元素，以及怎样算修好；也可留空]
```

[查看章号与标题案例的实际前后对照](#人工复核)

排版默认可使用 PyMuPDF 自带的 CJK 字体。需要区分宋体与黑体时，将 `PARADOC_FONT_DIR` 指向含 `NotoSerifSC-VF.ttf` 和 `NotoSansSC-VF.ttf` 的目录。 需要显示中文粗体时，可将 `PARADOC_BOLD_FONT` 指向含所需汉字的静态粗体 TrueType 字体。

在冻结译文前，Agent 需要对照原页检查块内段落、局部强调和封面分区。自然段起点可由每行的横坐标辅助判断，语义分段由 Agent 确认。排版器按原文行框识别首行缩进和页面中央对齐，并用源文字颜色排版；栏内居中可用 `align` 指定。同页同档正文统一试排并锁定字号。段落长短和局部留白不能触发单段放大或缩小。对齐先参考局部图框或同栏邻段的边界。接近满栏的行不参与居中判断；短末行贴左则保持左对齐，长短不同的短行共轴才支持居中。单行标签可参考明确的图框中轴。遇到贯穿列表的横线，先匹配各行译文与分隔区域，再在各自区域内排版。

## 人工复核

默认工作流用文本和坐标完成排版。遇到可疑结果，Agent 记录**原 PDF 页码、冲突的元素、需要确认的问题**。由人决定是否查看这一页。纯文本 Agent 可以根据人的文字反馈继续工作，整个过程无需调用视觉模型。

### 一个章号为什么会和标题撞在一起？

Stripe Press《The Origins of Efficiency》试读本第 4 页，方框内只有章号 **1**，框下两行英文合起来是一个完整问句。PDF 的文本层却把章号和标题首行放进同一块，又把末尾的 *Process?* 拆到下一块。[官方试读本第 4 页](https://assets.stripeassets.com/fzn2n1nzq965/5jlLbEZjWfQl635f1GdGLJ/9faaf48b9d2266bc61b11ed84d90b5ad/ORIGINS-OF-EFFICIENCY-ZINE.pdf#page=4)

![同一位置的三份实际 PDF 截图：左为英文原页，中为复核前，右为复核后。中图的“第一章”压住方框，右图保留框内数字 1，框下是一句完整的中文标题。](docs/examples/chapter-review.png)

**复核前（中图）**　工作流把第一块译成“第一章／什么是”，把第二块译成“生产过程？”。“第一章”与方框重叠，同一个标题的前后两部分还用了不同字号。

**人工反馈**　“保留方框和原数字 1。框下两行合起来是一个章标题，译为‘什么是生产过程？’，整体在框下居中。”

**复核后（右图）**　根据这条反馈，只在本页任务数据中拆出编号、合并标题，再用同一排版器生成样张。框和数字所在区域与原图逐像素一致，完整中文标题以同一字号排在框下。这个决定只适用于已确认的页面。

### 怎样只复核一页

1. 在交错版里发现问题时，先对应回原 PDF 页码。例如全书交错版第 7、8 页对应原 PDF 第 4 页。
2. 在原来的 ParaDoc 命令末尾追加 `--review-pages 4`；如果使用过 `--workspace`，沿用同一目录。命令返回 `review_ready`、该页原图的 `image` 路径和文字结构的 `scene` 路径。打开原图与已有中文页对照。这一步只准备材料。
3. 把确认的元素关系告诉 Agent，请它更新这页的任务数据并重新构建。验收时检查最初报告的冲突是否消失，例如本例中方框只含数字、框线和标题之间有间隔、标题只有一个字号。

## 核心架构

工作流将一本书拆为三个相互独立的数据层：

```text
Native scene JSON       原始页面对象、坐标、字体、图片和绘图
Semantic translation   自然段、语义角色、跨页关系和冻结译文
Layout configuration   页面类型、排版区域、字号候选和特殊规则
```

翻译阶段不决定坐标和字号，排版阶段也不能修改译文。这样可以单独迭代某一层，并把每一步保存为 checkpoint。

![书籍本地化主流程](docs/diagrams/workflow-overview.svg)

所有流程图都同时提供 `.excalidraw` 可编辑源文件和用于 README 展示的 SVG。

## 工作流

### 1. 解析 PDF 原生结构

优先读取 PDF 自带的文本层，而不是默认 OCR。每页保存：

- page、block、line 和 span；
- 字体、字号、颜色和样式标记；
- raster image、vector drawing、链接和注释；
- 每个对象的边界框与阅读顺序线索。

公开版使用 PDF 文本层，扫描件需先在外部完成 OCR。

### 2. 重建自然段与语义流

PDF 的视觉换行不能直接当作翻译边界。工作流结合几何和语义关系：

- 合并同一自然段被拆开的多个 block；
- 保留真正的自然段边界；
- 识别标题、正文、说话人、职位、引文、图注、脚注和参考文献；
- 检测跨页延续段落；
- 去除提取或批处理造成的异常重复。

页面边界不等于语义边界。跨页段落先合并为完整上下文统一翻译，再按原文分页位置对应的语义边界切回页面；不得添加原文不存在的省略号。

![翻译与排版解耦](docs/diagrams/workflow-data-layers.svg)

### 3. 批量翻译并保存 checkpoint

译文以稳定的 page/block ID 写入 JSON：

```json
{
  "language": "zh-CN",
  "translation_status": "FROZEN",
  "translation_model": "<provider/model>",
  "reasoning_effort": "low",
  "pages": {
    "42": {
      "text_001": {
        "role": "interview",
        "translated_html": "<div class=\"speaker\">SPEAKER</div>译文……"
      }
    }
  }
}
```

推荐先处理少量代表页，确认术语与语气，再把互不依赖的页段并发执行。每批完成立即落盘；模型用量耗尽或任务中断时，从最后一个 JSON checkpoint 继续。

### 4. 冻结译文并生成语义 JSON

原始译文经过 normalization，成为排版器使用的语义元素：

```json
{
  "kind": "speech",
  "speaker": "SPEAKER",
  "role": "职位",
  "html": "正文……",
  "paragraph_style": "indent",
  "source_blocks": ["text_003", "text_004"]
}
```

语义 JSON 不保存 PDF 坐标、字号或源文件的视觉换行。source block 只负责溯源；自然段与语义角色才是排版单位。

冻结之后，排版器不得为了塞进页面而删减、总结或重新翻译内容。

### 5. 分类页面并约束排版

不同页面进入不同 renderer，例如：

- 普通正文与访谈页；
- 章节首页、文章标题页；
- 图片、图注和正文组合页；
- 目录、术语表、人物简介、参考文献与尾注。

说话人、职位、粗体、斜体、标题和脚注使用独立的 typography role。正文从较大的候选字号开始试排，仅在溢出时逐级回落。

![页面路由与异常升级](docs/diagrams/workflow-page-routing.svg)

### 6. 保留图像并处理图文区域

图片默认作为不可变视觉对象从源 PDF 复制，避免重新压缩、拉伸或丢失。图片上方正文、图注和图片下方正文分别在独立区域内排版。

图内翻译是单独的高难度任务：需要识别标签、连接关系和箭头端点，再重新绘制文字或矢量连接；不能把整张图当作普通文本块。

### 7. 动态控制中文页面密度

中文通常比英文凝练。如果机械沿用原字号，中文页可能只占原页的 60%–70%。工作流比较中英文文本的有效纵向跨度：

```text
fill_ratio = 中文文本纵向跨度 / 英文文本纵向跨度
gate       = fill_ratio >= configured threshold
```

未达门槛时优先增加字号；受长 URL 等横向因素限制时再调整行距。密集页自动回落到能够完整容纳内容的最大字号。标题页和图文页单独复查，避免把图内文字误算为正文。

### 8. 合并输出并执行 QA

中文页面生成完成后，可以输出独立中文版，也可以与原文交错合并：

```text
1   English page 1
2   Chinese page 1
3   English page 2
4   Chinese page 2
...
```

交错版适合在 PC 双页视图中左右对照，也方便读者边读边发现问题。

每次完整构建至少检查：

- 原文、中文和交错版页数；
- 奇偶页是否严格配对；
- 空白页、替换字符与连续重复文本；
- 图片是否保留，文字是否越过页面边界；
- 中文页面密度是否达到配置门槛；
- 章节、图文、长 URL 和其他异常页的 PNG 渲染结果。

![质量检查与可恢复构建](docs/diagrams/workflow-quality-loop.svg)

视觉模型适合复查少量异常页，而不是无差别读取全书每一页。可重复的页面应尽量由确定性规则完成，从而降低时间与模型成本。

## 项目结构

```text
.
├── books/<book>/
│   ├── native/pages/                  # 逐页原生结构 JSON
│   ├── translations/                  # 原始译文与语义译文
│   └── layout/                        # 页面分类和布局规则
├── config/                            # 跨页与排版配置
├── src/pdftranslate/                  # 当前兼容模块名，后续迁移为 paradoc
│   ├── inspector.py                   # PDF 结构提取
│   ├── cross_page.py                  # 跨页一致性检查
│   ├── localizer.py                   # 基础页面生成
│   └── layout_qa.py                   # 页面密度与结构 QA
├── docs/diagrams/                     # Excalidraw 源文件与 SVG 流程图
├── output/pdf/                        # 本地输出，不提交
└── tests/
```

## 安装与运行

要求 Python 3.11+、[uv](https://docs.astral.sh/uv/) 和可用的中文字体。

```powershell
git clone https://github.com/gavinisagi/paradoc.git
cd paradoc
uv sync
```

检查一本新书：

```powershell
uv run paradoc-inspect "C:\path\to\book.pdf" `
  --output-root "books\my_book" `
  --count 8 `
  --dpi 220
```

上面的工作流图描述完整实践。公开版提供结构提取、跨页校验、基础排版和交错输出。翻译需外部完成，并以 JSON 传给排版器。运行 `uv run paradoc-build --help` 查看参数。

## 设计原则

1. **译文质量是不可变量。** 排版困难不能成为删减内容的理由。
2. **自然段优先于 PDF block。** 几何块只是证据，不是语义真相。
3. **页面结构优先依据文本、几何和跨页证据判断。** 有歧义时记录待核页，支持读图的会话可按页复核。
4. **图像默认不可变。** 图内翻译是独立任务。
5. **模型处理判断，程序处理重复工作。** 视觉模型只升级复查异常页。
6. **每个阶段都应可恢复。** 原生结构、冻结译文、语义 JSON、分段 PDF 和 QA 报告都是 checkpoint。
7. **读者反馈是最终质量信号。** 自动门槛发现异常，实际阅读判断是否自然。

## 通用工作流的验收目标

目标是在事先定义的真实使用分布中，至少 95% 的文档达到 80/100。按整份文档计分，记录成功、失败及需要人工干预的文档。当前尚无足够的独立样本估计这一比例。

- 建议评分权重为翻译准确与完整 40 分，阅读顺序和语义结构 25 分，版式与可读性 25 分，文件与页序完整性 10 分。缺页、整段漏译、关键数字或单位错误、表格错配、正文不可读均判该文档未通过。
- 用同一入口和提示词测试书籍、论文、说明书、报告、表单、幻灯片及扫描或混合文档。记录语言、栏数、文本层和图表密度，分别报告各类通过数和总数。当前需外部 OCR 的文件须计入端到端结果。
- 修改规则时同时测试应触发和不应触发的文档，并另留未参与调参的文档作盲测。图书名、特定年份、固定页号或某本书的坐标属于任务数据，不作为通用规则的触发条件。

## Roadmap

- [ ] 验证不依赖 EPUB 派生或预清洗结构的纯 PDF 输入，能否达到当前版本的段落还原、样式保留和排版质量。

## 当前限制

- 最适合具有正常文本层的出版 PDF；扫描件尚需 OCR/修复流程。
- 复杂书籍仍可能需要少量特殊页配置。
- 图片内部文字通常保留原文，自动重建仍属实验能力。
- 默认 CJK 字体的标题与正文共用字形；复杂页面规则仍可能需要调整。
- 自动 QA 不能替代真实阅读；专业出版仍需要编辑、校对和版权审查。

## 贡献、版权与许可

每个新增的特殊案例都应附一段可复制给 Agent 的提示词，写清触发现象、要检查的证据、需要用户判断的问题、修复范围和验收条件。提交通用规则时，另附一个外观相似但应保持原排版的反例。

欢迎贡献 PDF text layer 异常案例、多栏与跨页阅读顺序、CJK 排版度量、语义角色识别、公开测试样本及自动布局评估方法。

代码可以开源，但输入书籍、译文、截图和生成 PDF 可能受第三方版权保护。不要公开提交无授权的原书、整书译文或派生 PDF；示例应使用自有、公共领域或明确允许再分发的内容。

项目代码采用 [AGPL-3.0-only](LICENSE)。
