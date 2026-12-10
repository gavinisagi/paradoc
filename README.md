# ParaDoc

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB)](pyproject.toml)
[![版本 0.1.0](https://img.shields.io/badge/version-0.1.0-blue)](pyproject.toml)
[![AGPL-3.0-only](https://img.shields.io/badge/license-AGPL--3.0--only-green)](LICENSE)

把英文 PDF 交给 Claude Code、Codex 或其他能运行终端命令的 Agent，得到**中文版和英中交错版**。交错版里，每张英文原页后紧跟对应的中文页，方便核对段落、图表和脚注。默认流程用大模型翻译，用本地程序提取结构和排版。适合带文字层的 PDF；扫描件需要先做文字识别。

## 案例

左侧是 Stripe Press 英文原页，右侧是中文成稿。[下载四页完整对照 PDF](docs/examples/stripe-gallery.pdf)

**《Boom》第 1 页 · 封面**　书名和副标题分栏，浅色章名保留在粉色底上。

![登月照片、两栏标题及作者署名的英中整页对照](docs/examples/apollo-cover.png)

**《The Scaling Era》第 6 页 · 流程图**　同一行的标签分别对应各自的箭头，读者可以沿着原来的路径读中文。

![从预训练到推理和输出的流程图局部，英中节点一一对应](docs/examples/scaling-diagram.png)

**《The Scaling Era》第 16 页 · 访谈**　节号靠左，姓名居中，保留提问与回答的分界。

![第 III 节中帕特尔与苏茨克维的署名和对话局部](docs/examples/interview-layout.png)

四份样章共 131 页，经修订、模型逐页对读和抽查，最终未发现实质性错误页。两份独立样章首轮分别有 12/23 和 24/36 页失败。[首轮与修后结果、更多样例](docs/workflow.md)

## Agent 指令

安装 Git 和 uv 后，复制下面整段给 Agent，把 `book.pdf` 换成原文件路径。首次运行需要联网。

```text
请用 ParaDoc 将 book.pdf 译成简体中文，交付中文版和英中交错版。运行：
uvx --from "git+https://github.com/gavinisagi/paradoc.git" paradoc "book.pdf"
返回 needs_translation 时，按 next 和 scenes 中的物理页码、单元 ID 填写译文。
保留预填字形、段落、强调和随文注号，核对跨页续句。逐批保存 translations.json。
填齐后将 translation_status 设为 FROZEN，在同一工作区重跑原命令。
返回 built 后核对页数和页序，给我文件路径，并列出无文本页及仍需复核的问题。
```

需要识图时，可启用轻量分流挑选封面、图表等可疑页，也可用 `--review-pages N` 点名。构建后可另跑本地 OCR 提示错号、错位或覆盖不足。**选页后由视觉 Agent 或人对照原图与译图**：确认问题就修订任务数据、重建并复查；证据不足则记录待核。[配置与可复制的复核指令](docs/workflow.md#工作流状态与识图时机)

## ParaDoc 工作流

沿实线即可生成两份 PDF。**可选复核默认关闭**；启用后，视觉 Agent 或人工按选定页码对照原页和译页。

```mermaid
flowchart TB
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
以及能查到的 ParaDoc 版本或提交号。涉及页面时请注明原 PDF 物理页码。
先展示邮件草稿和拟附的截图，隐去密钥和私人路径。等我确认正文与附件后再发送。
如果没有发信工具，给我可直接复制的收件人、主题和正文。
```

</details>
