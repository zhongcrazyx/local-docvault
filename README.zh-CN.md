# Local DocVault

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](pyproject.toml)
[![Zero-Build UI](https://img.shields.io/badge/Web%20UI-零构建原生前端-b83b28.svg)](docvault/web/index.html)

**隐私优先、零拷贝的本地全格式文档知识库与阅读台（基于 SQLite WAL + FTS5）。**

[English](README.md) · [简体中文](README.zh-CN.md)

<p align="center">
  <img src="docs/screenshots/light-mode.png" alt="Local DocVault — 宣纸暖白主题" width="49%" />
  <img src="docs/screenshots/dark-mode.png" alt="Local DocVault — 墨砚深色主题与 FTS5 检索高亮" width="49%" />
</p>
<p align="center">
  <em>零构建三栏书房阅读台：宣纸暖白 / 墨砚深色双主题、实时 SQLite FTS5 关键词高亮与顶栏一键 EN/中文 切换。</em>
</p>

---

## 核心特性

- **只读原地索引**：直接挂载你现有的本地文件夹，绝不移动、复制或修改硬盘上的任何原始文件。
- **全格式正文提取**：
  - 纯标准库支持 **Markdown、TXT、LOG、RTF、CSV、DOCX、XLSX、PPTX、EPUB、HTML**。
  - 可选支持 **PDF**（`pypdf`，含 15 MB 大小上限与单文件超时保护）及旧版二进制 **Office**（`.doc` / `.xls` / `.ppt`）。
  - 内置 **32 MB 单条目解压上限**（防 zip bomb OOM）、有界读取与 UTF-8 / GB18030 / GBK / UTF-16 自动编码探测。
- **毫秒级中英文混合全文检索**：
  - 3 字及以上走 SQLite FTS5 `trigram` 倒排索引 + BM25 相关度排序。
  - 1~2 字短词自动走带 `ESCAPE '\'` 转义的参数化 `LIKE` 过滤，杜绝 `%` / `_` 通配符误命中。
- **离线挂载保护与并发安全**：
  - 外接硬盘拔出或目录临时不可读时，自动保留已有索引和手工标签，绝不误删。
  - 正文抽取全部在写锁外执行，小批次 `BEGIN IMMEDIATE` 原子提交，不阻塞前台收藏与打标。
  - AI 批量导入前调用 SQLite 原生在线 `.backup()` API，完整保留尚未 checkpoint 的 WAL 事务。
- **零构建三栏书房阅读台**：宣纸暖白 / 墨砚深色双主题、顶部一键 **EN/中文** 切换、PDF 原生内嵌阅读、Excel 多工作表切换、PPT 幻灯片大纲卡片、Markdown 安全渲染。
- **严格本地安全护栏**：默认仅监听 `127.0.0.1`、`realpath` + `commonpath` 挂载越界防护、`Host`/`Origin` + `X-DocVault-Request` 防 CSRF、非 PDF 原始下载强制沙箱 `attachment` 防 XSS。
- **可选 AI 语义分类**：支持离线批次导出导入（`PROMPT.md` + `batches/batch_XXX.json`）或直连任意 OpenAI 兼容接口，并支持按挂载目录开启 `ai_exclude` 隐私排除锁。

---

## 10 秒快速上手

```bash
# 1. 克隆仓库并安装（含 PDF / 旧版 Office / HTML 可选解析器）
git clone https://github.com/zhongcrazyx/local-docvault.git
cd local-docvault
pip install -e ".[all]"

# 2. 一键挂载内置多语言示例文档并完成首次扫描
docvault init-demo

# 3. 命令行毫秒级检索测试
docvault search "全文检索"
docvault search "trigram"

# 4. 启动本地 Web 阅读台（默认 http://127.0.0.1:8190）
docvault serve
```

> 也可直接运行 `docvault init-demo --serve` 一条命令完成示例索引并打开服务。

也可以从 [GitHub Releases](https://github.com/zhongcrazyx/local-docvault/releases/latest) 下载包含五份示例和阅读器的安装包，在下载目录运行 `python -m pip install "local_docvault-0.4.0-py3-none-any.whl[all]"`。

### 如何找回常用文档

1. 按 `/` 聚焦搜索框，在示例库里试试 `trigram`。点日历按钮，按文件修改日期筛选。起止日期都包含当天，按服务所在电脑的本地时间计算，留空一端即可单向筛选。
2. 点书签按钮，为搜索命名。以后点侧栏中的名称，就会按最新索引从第一页重新查询。名称、关键词、筛选条件和排序保存在当前文档库的 SQLite 数据库中。点 × 删除预设会保留文档。
3. 打开一篇文档，按 `j` 读下一篇、`k` 读上一篇，支持跨页。输入文字或打开对话框时快捷键暂停。阅读器默认显示相对路径，鼠标悬停可查看完整路径。

每次搜索最多输入 1024 个字符、64 个用空格分隔的不同关键词。命令行分页从第 1 页开始，每页可选 1–100 条。

---

## 常用 CLI 命令

```bash
docvault mount add /path/to/docs --name "我的资料" --scan   # 挂载本地目录并扫描
docvault mount add /path/to/private --ai-exclude           # 挂载目录并禁止 AI 导出
docvault mount list                                         # 查看所有挂载源
docvault scan                                               # 增量扫描全部启用挂载
docvault search "关键词" --fmt pdf --limit 20               # 命令行全文搜索
docvault search "月报" --modified-from 2026-01-01 --modified-to 2026-03-31 --limit 20 --page 2 --json
docvault doctor                                             # SQLite 与 FTS5 只读体检
docvault ai-export --scope unsorted                         # 导出待分类批次包与 PROMPT.md
docvault ai-import --results-dir ./data/ai_batches/results  # 校验、自动备份并导入结果
```

---

## 定位 PDF 原文

从源码安装 `.[pdf]` 或 `.[all]`。从旧版升级后，执行一次 `docvault scan --force` 补录分页信息，原文件保持不变。`docvault search "预算" --fmt pdf --json` 按文档返回结果，`matchPages` 列出已索引正文中出现任一检索词的页码，从 1 开始。仅文件名或其他元数据命中时，页码列表为空。

点开搜索结果会跳到首个命中页。阅读器中可改选其他命中页或「全部页」。浏览器若忽略 `#page=`，切到「已提取正文」也能查看所选页。

### 可选本地 OCR

先在本机安装 Poppler 的 `pdftoppm`、Tesseract 和语言包，确保两者都在可信的 `PATH` 中。运行 `tesseract --list-langs` 核对已安装语言。

```bash
docvault scan --ocr                       # 默认英文
docvault scan --ocr --ocr-lang chi_sim+eng # 简体中文和英文
```

传入 `--ocr` 后会重新处理所有符合条件的 PDF。保留原有文字，只把无文本页通过本机管道送给 Tesseract。扫描过程不下载模型、不保存图片、不调用外部接口。缺少工具或语言包会在写索引前报错。查看 `ocr_pages`、`failed_pages` 和提取说明确认结果。每份 PDF 限 15 MB、前 80 页和 4 万个索引字符。OCR 模式逐页检查 60 秒总预算，每次外部命令最多运行 10 秒。

识别结果与正文一起进入本地索引。未发生变更的 PDF 在普通增量扫描后仍保留识别结果。修改文件或普通强制重扫后，仅保留可提取文本，需要时再次执行 `scan --ocr`。

### 可选只读 MCP 检索

在源码目录执行 `python -m pip install ".[mcp]"`，先用 `docvault scan` 建库。在可信 MCP 客户端中添加以下 stdio 配置。数据目录填 CLI 使用的同一个绝对路径，必要时将命令改成可执行文件完整路径。

```json
{
  "mcpServers": {
    "docvault": {
      "command": "docvault",
      "args": ["mcp"],
      "env": {"DOCVAULT_DATA_DIR": "/path/to/vault-data"}
    }
  }
}
```

进程由客户端按需启停，不监听端口，提供三项只读工具：

- `search(query, limit=5)`：关键词检索（1 至 20 条），返回文档 ID、标题、文件名、格式、片段、命中页与本地深链 `webHash`（`#doc=<id>&page=<p>&q=...`）。
- `read_excerpt(doc_id, page=None, offset=0, max_chars=4000)`：按字符偏移或 1-based PDF 页码受限读取索引正文（上限 16,000 字）并返回深链。
- `list_facets(query="", category="", fmt="", modified_from="", modified_to="")`：按分类、格式与本地月份返回聚合计数，无需拉取正文即可做分布统计。

每次调用复核挂载 ID 和真实路径，跳过缺失文件、已停用挂载和标有 `--ai-exclude` 的目录。返回结果可能含私人内容，客户端也可能将其发送给模型，请把原文视为不可信数据。在本地阅读器打开 `#doc=<id>&page=<p>&q=...` 可直达对应文档和页码。移除这项配置并关闭会话即可停用。

## 环境变量与自定义分类

- `DOCVAULT_DATA_DIR`：指定运行时数据目录（默认 `./data`，存放 `docvault.db`、`mounts.json`、`categories.json` 等）。
- `DOCVAULT_HOST` / `DOCVAULT_PORT`：覆盖监听地址与端口（默认 `127.0.0.1:8190`）。
- 在 `DOCVAULT_DATA_DIR/categories.json` 中可覆盖或扩展默认的 8 大分类及匹配关键词。

---

## 开源协议

MIT License © 2026 [zhongcrazyx](https://github.com/zhongcrazyx)。详见 [LICENSE](LICENSE)。
