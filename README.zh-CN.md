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

也可以从 [GitHub Releases](https://github.com/zhongcrazyx/local-docvault/releases/latest) 下载包含五份示例和阅读器的安装包，在下载目录运行 `python -m pip install "local_docvault-0.2.0-py3-none-any.whl[all]"`。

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

## 环境变量与自定义分类

- `DOCVAULT_DATA_DIR`：指定运行时数据目录（默认 `./data`，存放 `docvault.db`、`mounts.json`、`categories.json` 等）。
- `DOCVAULT_HOST` / `DOCVAULT_PORT`：覆盖监听地址与端口（默认 `127.0.0.1:8190`）。
- 在 `DOCVAULT_DATA_DIR/categories.json` 中可覆盖或扩展默认的 8 大分类及匹配关键词。

---

## 开源协议

MIT License © 2026 [zhongcrazyx](https://github.com/zhongcrazyx)。详见 [LICENSE](LICENSE)。
