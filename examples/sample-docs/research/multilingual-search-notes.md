# Multilingual Full-Text Search Notes / 多语言全文检索笔记

## Overview

SQLite FTS5 includes a built-in `trigram` tokenizer that indexes every 3-character substring.
This makes it uniquely suited for mixed English and CJK (Chinese, Japanese, Korean) document collections without installing external morphological analyzers.

## 中文检索策略说明

- **3 字及以上词组**（例如「全文检索」「增量扫描」「知识管理」）：直接走 SQLite FTS5 `trigram` 倒排索引，毫秒级返回并支持 BM25 相关度排序。
- **1~2 字短词**（例如「索引」「预算」）：自动回退到带 `ESCAPE '\'` 的参数化 `LIKE` 精确子串过滤，既避免 trigram 最短 3 字符限制，又防止 `%` 与 `_` 通配符误匹配。
- **混合查询**：例如搜索 `SQLite 索引` 时，先由 FTS5 用 `SQLite` 收窄候选集，再对候选集执行短词过滤。

## Encoding Resilience

Local archives often mix UTF-8, UTF-8 with BOM, GB18030/GBK, and UTF-16 files.
Bounded reading with multi-byte boundary trimming prevents replacement characters (`U+FFFD`) when large files are sliced at byte limits.
