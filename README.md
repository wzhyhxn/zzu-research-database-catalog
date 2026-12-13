# ZZU Research Database Catalog · 郑州大学研究数据库离线目录

面向郑州大学师生的离线研究查库 Skill 与命令行工具，基于 [Agent Skills](https://agentskills.io/specification) 规范构建，参考并改造自 MIT 开源项目 [GarryKin824/research-database-catalog](https://github.com/GarryKin824/research-database-catalog)（厦大版）。

告诉你的 AI 你需要什么数据或正在做什么研究，调用 `/zzu-research-database-catalog` 后，它可以离线推荐郑州大学图书馆候选数据库与权威公开数据源、提示 **VPN / CARSI** 校外访问路径、列出可选的 **API / MCP / CLI / 开源工具**，并帮助你规划最小验证样本或审计本地导出的 CSV 文件。

## 核心特性（相较原版的郑大定制与增强）

- **彻底解耦高校硬编码**：修复原版 `catalog.py` 对厦大详情 URL 的硬编码白名单，改为由 `snapshot.json` 驱动的通用校级配置。
- **零依赖离线检索引擎**：仅使用 Python 3.10+ 标准库，内置常见缩写同义扩展（`CNKI`、`WOS`、`SD`、`EI`、`CSMAR`、`SciFinder`、`PubMed` 等），支持 `--status`、`--group`、`--carsi` 过滤、`stats` 统计与试用库过期自动告警。
- **贴合郑州大学优势学科**：内置 5 个研究取数模板，覆盖 **化学/材料/药学、临床医学/公共卫生、上市公司/经济金融、政策/宏观统计、工程专利与中原古籍地方文献**，并收录 14 个权威官方公开数据源。
- **完整可复现的数据采集与同步工具链（`pipeline/`）**：
  - `fetch_zzu_catalog.py`：支持探测 `https://resourcelib.zzu.edu.cn/databaseList` 前端接口、分页 API 抓取，以及从浏览器 DevTools 导出的 `.har` / `.json` / `.html` 一键导入。
  - `normalize_catalog.py`：字段归一化、HTML 清洗、别名注入、CARSI/VPN 标记与 Schema 校验。
  - `build_tool_kb.py` & `match_tools.py`：内置 195 条已清洗的跨校通用工具知识库（`pipeline/data/tool_kb.json`），同步全量郑大目录后自动为各商业/学术库匹配 API/MCP/CLI 候选。
  - `sync_matches.py` & `diff_snapshot.py`：自动重绑研究场景引用、校验零孤儿 ID、生成新旧快照变更与过期试用报告。

> **当前内置快照状态**：已接入郑州大学图书馆 MetaERSP 数据库导航（馆代码 `051002`，`https://resourcelib.zzu.edu.cn/databaseList`）实时全量快照，共收录 **200 条唯一馆藏**（中文商业 67 条、外文商业 53 条、免费/开放获取 80 条，全部带官方精确详情页 `databaseDetail?databaseNum=...` 链接，并已对含口令参数的链接自动脱敏）+ **14 条权威官方公开数据源** + **52 条已验证匹配的可选 API/MCP/CLI 工具调查**。

---

## 快速使用（本地 CLI）

需要 Python 3.10+ 标准库（Windows 可用 `python3` 或 `py`）。输出为 UTF-8 JSON：

```sh
python3 .agents/skills/zzu-research-database-catalog/scripts/catalog.py stats
python3 .agents/skills/zzu-research-database-catalog/scripts/catalog.py projects
python3 .agents/skills/zzu-research-database-catalog/scripts/catalog.py find "化学"
python3 .agents/skills/zzu-research-database-catalog/scripts/catalog.py find "WOS" --carsi
python3 .agents/skills/zzu-research-database-catalog/scripts/catalog.py show zzu-DB_fb68d16e7e554983bf60e186f9e92295
python3 .agents/skills/zzu-research-database-catalog/scripts/catalog.py plan clinical-medicine-public-health biomedical-literature-search
python3 .agents/skills/zzu-research-database-catalog/scripts/catalog.py build-sqlite zzu-catalog.sqlite3
```

审计本地导出的研究样本 CSV：

```sh
python3 .agents/skills/zzu-research-database-catalog/scripts/catalog.py audit-csv sample.csv \
  --required stock_code trade_date close \
  --key stock_code trade_date \
  --date-column trade_date --start 2020-01-01 --end 2025-12-31
```

---

## 部署到 AI 客户端

支持 `agy`（Google Antigravity）、`codex`、`claude`、`gemini`、`opencode`、`kimi`、`codebuddy` 7 大客户端。

### Windows（PowerShell）

```powershell
# 克隆仓库
git clone https://github.com/wzhyhxn/zzu-research-database-catalog.git
cd zzu-research-database-catalog

# 直接从当前本地仓库安装到 Antigravity 用户级 Skill 目录
./scripts/update-skill.ps1 -Local -Client agy

# 安装到指定项目的 Claude Code 目录（先用 -WhatIf 预览）
./scripts/update-skill.ps1 -Local -Client claude -ProjectRoot D:\path\to\project -WhatIf

# 从正式发布标签安装/升级
./scripts/update-skill.ps1 -Version v1.0.0 -Client agy
```

### macOS / Linux（Bash）

```bash
./scripts/update-skill.sh --local --client agy
./scripts/update-skill.sh --local --client claude --project-root /path/to/project
./scripts/update-skill.sh --version v1.0.0 --client codex
```

---

## 同步郑大馆网全量目录（升级为 169+ 实时快照）

当你在可访问 `https://resourcelib.zzu.edu.cn/databaseList` 的网络环境（公网、校园网或学校 VPN）下时，推荐任选以下两种方式之一一键同步全量目录：

### 方式 A：直接调用郑大 MetaERSP 官方接口（一键更新，推荐）

```sh
# 1. 拉取郑大 MetaERSP 全量目录（馆代码 051002；可改 --show-mode list 获取含简介版本）
python3 pipeline/fetch_zzu_catalog.py --metaersp --output pipeline/raw/zzu_raw_catalog.json

# 2. 清洗归一化 + 自动匹配 199 条工具知识库 + 自动同步项目引用
python3 pipeline/normalize_catalog.py pipeline/raw/zzu_raw_catalog.json --snapshot-mode live_portal_snapshot
python3 pipeline/match_tools.py
python3 pipeline/sync_matches.py --auto-rebind
```

### 方式 B：浏览器 DevTools 导出 `.har` 或 `.json`（最稳妥，支持需 VPN 场景）

1. 在浏览器打开 `https://resourcelib.zzu.edu.cn/databaseList`，按 `F12` 打开 `Network` 面板并刷新页面（可切换全部/大分页）。
2. 右键请求列表选择 **Save all as HAR with content**（保存为 `zzu.har`），或复制列表接口 JSON 响应为 `zzu.json`。
3. 运行完整流水线（导入 → 归一化 → 自动匹配 195 条工具库 → 自动重绑研究模板引用）：

```sh
python3 pipeline/fetch_zzu_catalog.py --from-har zzu.har --output pipeline/raw/zzu_raw_catalog.json
python3 pipeline/normalize_catalog.py pipeline/raw/zzu_raw_catalog.json --snapshot-mode live_portal_snapshot
python3 pipeline/match_tools.py
python3 pipeline/sync_matches.py --auto-rebind
```

对比新旧快照变化（新增、下架、试用转正与过期提醒）：

```sh
python3 pipeline/diff_snapshot.py old_catalog.jsonl .agents/skills/zzu-research-database-catalog/assets/catalog.jsonl --format markdown
```

---

## 运行自动化测试

```sh
python3 -m unittest discover -s tests -v
```

## 郑州大学校外访问常用入口

- **图书馆主页**：`https://library.zzu.edu.cn/` / `https://lib.zzu.edu.cn/`
- **数据库导航**：`https://resourcelib.zzu.edu.cn/databaseList`
- **学校 VPN**：通过郑州大学综合服务门户（`http://login6.zzu.edu.cn/`）或学校指定 VPN 客户端接入校园内网。
- **CARSI 联邦认证（免 VPN）**：`https://ds.carsi.edu.cn/` 或各数据库机构登录入口（如知网 `https://fsso.cnki.net/`），选择“郑州大学”统一身份认证登录。

## 来源与授权

本项目代码与文档采用 MIT 许可证，基于 [GarryKin824/research-database-catalog](https://github.com/GarryKin824/research-database-catalog)（MIT License）二次开发并保留原版权声明。目录仅保留公开资源名称、索引元数据、官方链接和事实摘要；所链接平台与订购内容的使用均须遵守郑州大学图书馆及各出版商授权条款。本项目由社区独立维护。
