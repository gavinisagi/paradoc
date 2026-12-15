# ParaDoc

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB)](pyproject.toml)
[![版本 0.1.0](https://img.shields.io/badge/version-0.1.0-blue)](pyproject.toml)
[![AGPL-3.0-only](https://img.shields.io/badge/license-AGPL--3.0--only-green)](LICENSE)

把英文 PDF 或 EPUB 交给 Claude Code、Codex 或其他能运行终端命令的 Agent，得到**中文译本和英中对照本**。大模型翻译文本，本地程序生成文件。

| 输入 | 对照本怎么读 |
|---|---|
| 带文字层的 PDF | 每张英文原页后紧跟对应的中文页。扫描件需先做文字识别。 |
| 可重排 EPUB | 每段英文后紧跟中文，字号和分页随阅读器调整。保留图片、样式、目录和脚注链接。 |

## 案例

左侧是 Stripe Press 英文原页，右侧是中文成稿。[下载四页完整对照 PDF](docs/examples/stripe-gallery.pdf)

**《Boom》第 1 页 · 封面**　书名和副标题分栏，浅色章名保留在粉色底上。

![登月照片、两栏标题及作者署名的英中整页对照](docs/examples/apollo-cover.png)

**《The Scaling Era》第 6 页 · 流程图**　同一行的标签分别对应各自的箭头，读者可以沿着原来的路径读中文。

![从预训练到推理和输出的流程图局部，英中节点一一对应](docs/examples/scaling-diagram.png)

**《The Scaling Era》第 16 页 · 访谈**　节号靠左，姓名居中，保留提问与回答的分界。

![第 III 节中帕特尔与苏茨克维的署名和对话局部](docs/examples/interview-layout.png)

四份样章共 131 页，经修订、模型逐页对读和抽查，最终未发现实质性错误页。两份独立样章首轮分别有 12/23 和 24/36 页失败。[首轮与修后结果、更多样例](docs/workflow.md)

**《平面国》· 可重排 EPUB**　前三节含原版封面、两幅几何图和一条可往返的脚注。下图为中文版的住宅平面图，英文标注保留在原图内，中文图注解释两扇门的位置。以 360 × 520 点、12 点字号阅读，英文节选为 20 页，中文版 14 页，逐段对照版 26 页。[英文节选](docs/examples/flatland/flatland-en.epub) · [中文译本](docs/examples/flatland/flatland-chinese.epub) · [英中对照 EPUB](docs/examples/flatland/flatland-parallel.epub) · [原书来源](https://www.gutenberg.org/ebooks/45506)

![《平面国》中文 EPUB 中的住宅平面图与中文图注](docs/examples/flatland/house-zh.png)

## Agent 指令

安装 Git 和 uv 后，复制下面整段给 Agent，把文件名换成你的 PDF 或 EPUB 路径。首次运行需要联网。

```text
请用 ParaDoc 把「我的书.epub」翻译为简体中文，交付与输入格式相同的中文译本和英中对照本。
运行 uvx --from "git+https://github.com/gavinisagi/paradoc.git" paradoc "我的书.epub"
收到 needs_translation 后，按返回的 translations 路径逐批保存 translations.json。
• EPUB：按 documents 中的文件和单元阅读整段 source，将译文逐项填入 zh。每项对应原文中的强调、链接或普通文字，保持顺序和项数。翻译目录、图注、非空图片描述，保留注号和图中引用的字母。
• PDF：按 scenes 的物理页码和单元 ID 填写译文，保留预填字形、段落、强调和随文注号，核对跨页续句。
填齐后将 translation_status 设为 FROZEN，在同一工作区重跑原命令。
收到 built 后打开两份文件。EPUB 核对目录、插图、脚注跳转与返回，并调一次字号检查段落顺序；
PDF 核对页数和交错页序。给我文件路径，列出仍需复核的章节或页码。
```

EPUB 支持以 XHTML 为正文的可重排书籍。固定版式、加密或带字体混淆的 EPUB 暂不支持。封面和插图保留原图；图内文字可由 Agent 在反馈中按章节列出。

PDF 需要识图时，可启用轻量分流挑选封面、图表等可疑页，也可用 `--review-pages N` 点名。构建后可另跑本地 OCR 提示错号、错位或覆盖不足。**选页后由视觉 Agent 或人对照原图与译图**：确认问题就修订任务数据、重建并复查；证据不足则记录待核。[配置与可复制的复核指令](docs/workflow.md#工作流状态与识图时机)

## ParaDoc 工作流

沿实线可生成对应格式的两份成稿。**可选复核默认关闭**；启用后，视觉 Agent 或人工按选定页码对照原页和译页。

```mermaid
flowchart TB
    epub["英文 EPUB"] --> chapters["提取章节、目录与注释文字"]
    chapters --> et["Agent 翻译并冻结译文"] --> ebooks(["封装中文和英中逐段对照 EPUB"])
    source["英文 PDF"] --> extract["本地提取文字与版面"]
    extract --> translate["Agent 翻译并冻结译文"]
    translate --> render["本地排版生成译页"]
    render --> output(["交付中文版和中英交错版 PDF"])

    subgraph review["可选 · 页面复核（默认关闭）"]
        select["轻量分流推荐、OCR 告警或手动指定页码"]
        inspect["视觉 Agent 或人工对照原页与译页"]
        select -.-> inspect
    end
    render -.-> select
    inspect -. 确认缺陷后修订、重建并复查 .-> output

    style review fill:transparent,stroke:#9a7629,stroke-width:2px,stroke-dasharray:6 4
```

复核通过可直接交付；仍有疑点时，随成稿列出原 PDF 的物理页码和原因。

---

**反馈**　欢迎提交排版、翻译或安装问题。[创建 GitHub Issue](https://github.com/gavinisagi/paradoc/issues/new) · [给维护者发邮件](mailto:issue@gavinisagi.com)

<details open>
<summary>复制给 Agent：帮我发反馈邮件</summary>

```text
请帮我向 issue@gavinisagi.com 反馈 ParaDoc 问题：[描述现象]。
主题用「[ParaDoc] + 一句话描述」。正文写明实际结果、预期结果、最短复现步骤，
以及能查到的 ParaDoc 版本或提交号。请注明 PDF 物理页码或 EPUB 章节，EPUB 排版问题请附阅读器名称。
先展示邮件草稿和拟附的截图，隐去密钥和私人路径。等我确认正文与附件后再发送。
如果没有发信工具，给我可直接复制的收件人、主题和正文。
```

</details>
