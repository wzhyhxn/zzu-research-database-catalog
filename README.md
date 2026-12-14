# ZZU Research Database Catalog

郑州大学研究数据库离线目录 · Agent Skill

An offline Agent Skill and Python CLI for discovering Zhengzhou University library resources, tracing public sources and checking small research exports. Queries run locally with the Python 3.10+ standard library.

输入研究问题后，Agent 可以检索馆方目录、解释候选库与取数需求的关系，并给出可核验的入口和小样本检查步骤。项目由社区独立维护。使用前请核对 [郑州大学图书馆](https://library.zzu.edu.cn/) 和 [数据库导航](https://resourcelib.zzu.edu.cn/databaseList)。

## 当前快照

<!-- snapshot:start -->
采集于 **2026-12-14**（北京时间）。按 databaseNum 去重后共 **200** 个库，中文资源 67、免费OA资源 80、外文资源 53。另有 14 个外部公开来源。

| 简介 | 馆方学科 | 馆方资源类型 | CARSI 筛选 | 试用 | 自建 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 199 | 188 | 187 | 40 | 0 | 0 |
<!-- snapshot:end -->

每列独立按库计数。学科和类型允许多选，未命中时留空。`group` 表示导航分组，`status` 沿用历史分类，原始建设状态另存。免费分组与商业状态可能同时出现。个人登录、字段、回溯年份、全文、导出与 API 权限均须另核。详见 [数据质量报告](DATA_QUALITY_REPORT.md)。

## 从研究问题开始

例如，“我想分析 A 股上市公司公告前后的股价变化，怎样验证公告日和交易日？”可先运行 `projects`，再查看下列两个取数方案。

```sh
python .agents/skills/zzu-research-database-catalog/scripts/catalog.py plan listed-company-disclosure-trading disclosure-originals
python .agents/skills/zzu-research-database-catalog/scripts/catalog.py plan listed-company-disclosure-trading stock-trading
```

先从披露原文确认公告时间，再从行情候选库核对交易日、复权口径及停牌处理。抽取两家公司，对照公告前后交易日和一个非交易日，验证跨表连接及缺失原因。取得相应授权后再扩大样本。

## 离线命令

在仓库根目录运行。按环境将 `python` 换为 `python3` 或 `py -3`。子命令以 UTF-8 输出 JSON。`find` 支持 `--group`、`--status`、`--carsi` 和 `--limit`，多词以空格分隔。`show` 查看完整记录与工具依据，`project <项目ID>` 查看项目原文。SQLite 仅写入新路径。

```sh
python .agents/skills/zzu-research-database-catalog/scripts/catalog.py stats
python .agents/skills/zzu-research-database-catalog/scripts/catalog.py projects
python .agents/skills/zzu-research-database-catalog/scripts/catalog.py find "化学"
python .agents/skills/zzu-research-database-catalog/scripts/catalog.py find "WOS" --carsi
python .agents/skills/zzu-research-database-catalog/scripts/catalog.py show zzu-DB_fb68d16e7e554983bf60e186f9e92295
python .agents/skills/zzu-research-database-catalog/scripts/catalog.py plan clinical-medicine-public-health biomedical-literature-search
python .agents/skills/zzu-research-database-catalog/scripts/catalog.py build-sqlite zzu-catalog.sqlite3
```

审计本地导出的研究样本 CSV：

```sh
python .agents/skills/zzu-research-database-catalog/scripts/catalog.py audit-csv sample.csv \
  --required stock_code trade_date close \
  --key stock_code trade_date \
  --date-column trade_date --start 2020-01-01 --end 2025-12-31
```

`audit-csv` 通过时退出码为 0，样本未通过为 1，参数或输入错误为 2。即使首尾日期覆盖区间，内部仍可能缺期。使用私有目录时，在子命令前加 `--data-dir <目录>`，不要提交原始样本。

## 安装与更新

解压后应在根目录看到 `README.md` 和 `.agents/skills/zzu-research-database-catalog/`。支持 [Agent Skills](https://agentskills.io/specification) 的客户端可直接加载完整 Skill 目录。也可安装独立副本，支持 `codex`、`agy`、`claude`、`gemini`、`opencode`、`kimi`、`codebuddy`。重新启动客户端后确认实际加载位置和快照日期。

Windows PowerShell 5.1 或 PowerShell 7

```powershell
./scripts/update-skill.ps1 -Local -Client agy -WhatIf
./scripts/update-skill.ps1 -Local -Client agy
./scripts/update-skill.ps1 -Local -Client claude -ProjectRoot D:/path/to/project -WhatIf
```

macOS 或 Linux 上的 Bash

```bash
bash scripts/update-skill.sh --local --client agy --dry-run
bash scripts/update-skill.sh --local --client agy
bash scripts/update-skill.sh --local --client claude --project-root /path/to/project --dry-run
```

自定义父目录用 `-SkillsDir` 或 `--skills-dir` 替代客户端参数。相同版本且文件未变时无需重复备份。更新时备份位于客户端 skills 目录同级的 `skill-backups`。回滚前退出客户端，将现有副本移出扫描路径，再把备份恢复为原目录名。不要把本地源码目录设为自己的安装目标。

标签安装需要 Git。PowerShell 用 `-Version` 代替 `-Local`，可加 `-ExpectedCommit` 校验 40 位提交号。Bash 用 `--version` 代替 `--local`，要求仓库已有该标签。当前候选包请使用本地模式，从旧标签安装会取回旧快照。

## 维护者更新目录

日常查询全程离线。更新时仅访问公开目录元数据。MetaERSP 馆代码 `051002`，应用代码 `meta_bc`。默认 detail 获取全量记录，读取馆方两个词表后逐项查询，每次仅传一个筛选条件，再核对 CARSI、试用和自建。请求默认间隔 0.8 秒。只对短暂连接故障及部分服务端错误做有限重试。遇到认证要求、拒绝或限流即停止。

```sh
# 采集一次，使用新文件名保留旧原始数据
python pipeline/fetch_zzu_catalog.py --metaersp --retries 2 --output pipeline/raw/candidate.json
# 上一步成功后，离线预览同一个文件
python pipeline/refresh_catalog.py --from-raw pipeline/raw/candidate.json
# 核对变更后写入
python pipeline/refresh_catalog.py --from-raw pipeline/raw/candidate.json --apply
python pipeline/verify_assets.py
python -m unittest discover -s tests -v
```

也可用 `python pipeline/refresh_catalog.py --apply` 直接采集并更新，不留原始文件。默认先在临时目录清洗、匹配工具、同步引用并核对七份资产，全部通过才写入和更新本页统计。覆盖数或 ID 减少时默认停止。核对具体差异后仅可对固定的 `--from-raw` 追加 `--accept-drop`。未解决的失效引用仍会阻止更新。请串行操作，发布前另行更新有日期的报告。

### 简表及本地导入

```sh
python pipeline/fetch_zzu_catalog.py --metaersp --show-mode concise --output pipeline/raw/concise.json
python pipeline/normalize_catalog.py pipeline/raw/concise.json --output pipeline/output/preview/catalog.jsonl
python pipeline/diff_snapshot.py .agents/skills/zzu-research-database-catalog/assets/catalog.jsonl pipeline/output/preview/catalog.jsonl --format markdown
```

可用 `--from-json`、`--from-har`、`--from-html` 导入本地公开响应，并用 `--checked-on YYYY-MM-DD` 填写原始采集日。简表和导入件只用于预览。通用 `--api-url` 仅用于公开 API，勿提供凭据。原始 JSON、HAR 可能含认证资料，不要上传。工具知识库、别名表及历史种子位于 `pipeline/data/`。单独执行 `build_tool_kb.py` 默认写入 `pipeline/output/`，未指定上游资产时只构建本地精选条目。

### 校内外访问与证据

校内从数据库导航进入。校外按学校当期 VPN 说明接入，或对馆方列出的 CARSI 候选尝试机构登录并选择“郑州大学”。可查 [CARSI](https://ds.carsi.edu.cn/)。链接经脱敏时回到馆方详情页。馆方简介可能提到历史订购年份，涉及个人访问权限时以当期馆方说明及实测为准。

可选工具调查只提供线索。`not_found` 表示目前未匹配候选，`not_run` 表示未执行工具。公开接口样本只对应核验记录中的日期、参数与返回范围。详情见 [数据模型](.agents/skills/zzu-research-database-catalog/references/data-model.md)。

## 版本与授权

[变更记录](CHANGELOG.md) · [审计报告](AUDIT_REPORT.md) · [测试报告](TEST_REPORT.md) · [路线图](ROADMAP.md) · [发布候选说明](RELEASE_CANDIDATE.md)

基于 [GarryKin824/research-database-catalog](https://github.com/GarryKin824/research-database-catalog) 改造，保留上游版权。项目代码与原创文档采用 [MIT License](LICENSE)。馆方简介、第三方元数据及所链接资源的相关权利归各自权利人所有。数据库使用、批量获取与再分发须核对相应条款。
