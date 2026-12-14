# 变更记录

## v1.0.1 候选 · 2026-12-14 · 未发布

在 v1.0.0 和未发布的 P0 修改之上，本次更新集中修复馆方数据采集、快照交付和安装问题。

### 目录与科研证据

- 重新获取郑州大学图书馆公开详情。保留 200 个数据库 ID。199 个库有简介，188 个有馆方学科，187 个有馆方资源类型，40 个命中 CARSI。
- 统一处理分组与平铺响应，按 `databaseNum` 合并交叉分组。记录采集时间、逐词命中数及零命中词，保留馆方空值。
- 分开记录导航分组、原始建设状态、兼容分类、访问建议和本地补充词。修正 PMC 误用 PubMed 别名、世界银行报告入口误挂 WDI 工具的问题。
- 清理上游学校专属知识库条目，修正研究模板中的订购断言及 OpenAlex 认证说明，将已归档的 elsapy 标为历史参考。
- 完善 Agent 的证据引用、访问提示与最小样本验证步骤。保留既有检索排序、研究场景和工具可选设计。

### 工程修复

- 新增 `pipeline/refresh_catalog.py` 和 `pipeline/verify_assets.py`。更新前重建并核对七份资产，检查引用、反链、日期及覆盖，写入失败时尝试恢复旧文件。README 的快照区块随发布流程同步。
- 清除脚本、样式、嵌套认证参数和可见凭据。加入超时、有限退避重试、结构异常与失效筛选检查。
- PowerShell 改用 .NET SHA-256，解除对 `Get-FileHash` 的依赖。安装前展开已有目录的 Windows 8.3 短路径，避免缓存清理时误报越界。Bash 加入内容比较、备份和替换失败恢复逻辑。
- 增加离线回归和三平台 CI 配置。保持 Python 3.10+、标准库运行环境、MIT License 与上游版权。

### 升级注意事项

- 保留 `stats`、`projects`、`project`、`find`、`show`、`plan`、`build-sqlite`、`audit-csv` 和 `--data-dir`。新增统计与来源字段，旧快照缺失馆方统计时仍可查询。
- 单独运行 `normalize_catalog.py` 或 `build_tool_kb.py` 默认写入 `pipeline/output/`。更新内置目录请改用 `refresh_catalog.py --apply`。旧原始文件缺采集时间时须用 `--checked-on` 提供真实日期。
- 通用采集 CLI 移除 `--cookie`，限公开元数据。仅需简表时继续使用 `--show-mode concise`。

## v1.0.0 · 已发布

基准提交 `13ae5194da0204c255ec119d2bea1bf4d6edee8f`。包含郑大离线目录、工具调查、研究计划、SQLite 构建及 CSV 审计。
