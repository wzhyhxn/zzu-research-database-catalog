# 数据模型与证据规则（郑州大学版）

`assets/` 中的全部文件使用 UTF-8 编码。郑州大学馆藏条目使用稳定字符串主键（实时快照前缀 `zzu-`，初始公开核验种子前缀 `zzu-seed-`）；官方公开数据源使用 `ext-` 前缀。

| 文件 | 内容 |
| --- | --- |
| `catalog.jsonl` | 郑州大学图书馆资源名称、分组、公开学科/类型、别名、简介、订购或试用状态、CARSI/VPN 提示与馆方入口 |
| `external_sources.jsonl` | 通用官方公开披露、统计、生物医学、化学、专利与开放学术元数据入口 |
| `tool_options.jsonl` | 按 `source_id` 关联的可选 API、MCP、CLI、SDK 与 Agent Skill 候选调查 |
| `research_projects.json` | 面向郑大优势与通用学科的研究场景、取数需求、来源排序与核验清单 |
| `research_matches.jsonl` | 展平后的“研究需求 ↔ 来源”检索索引（由 `pipeline/sync_matches.py` 自动生成） |
| `public_checks.jsonl` | 公开接口单条样本实测结果 |
| `snapshot.json` | 快照日期、快照模式（`bootstrap_seed` / `live_portal_snapshot`）、馆方来源 URL、白名单前缀与行数统计 |

`--data-dir` 支持加载任意符合上述结构的兼容本地目录（例如院系内部补充清单或个人已核验笔记），原公开目录可保持只读。

## 证据分级（`fit`）

| `fit` | 含义与判定边界 |
| --- | --- |
| `listed_module` | 馆方目录或官方采购公告明确列示与该取数项直接对应的子库或模块 |
| `platform_coverage` | 公开资料表明该平台通常具备该类数据或期刊，具体子库与回溯年限仍需核验 |
| `official_public` | 可直接定位原发布机构或国家/国际权威平台的公开入口与接口 |
| `candidate` | 与研究主题相关，但底层覆盖或可用性尚待进一步实测确认 |
| `not_suitable` | 已有明确证据表明该来源无法满足当前取数口径 |

## 访问与核验状态（`access_assessment`）

- `catalog_checked_on`：记录馆方目录采集或核验日期。
- `off_campus_methods` 与 `carsi_supported`：标明校外访问方式（`VPN`、`CARSI`、`公网直连`）；是否成功登录仍取决于当前有效师生身份与馆方实时开关。
- `account_login`、`fields`、`export`、`api_permission`：默认显式记录为 `not_tested`，只有实测通过后才可在本地私有副本中更新。
- `trial_period`：`catalog.py` 查询时会自动将截止日与系统当日对比，若已过期则动态附加 `trial_expired: true` 与提示说明。
- `audit-csv` 仅能检查本地 CSV 样本的缺列、空值、复合键重复及起止日期边界，无法发现区间内部缺失，完整面板核验还需结合交易日历或完整主体清单。

## 可选工具调查（`tool_options.jsonl`）

状态分为五档：`dedicated_tool`（专用工具）、`reusable_interface`（可复用官方/标准接口）、`adaptation_needed`（需适配）、`unverified_lead`（仅线索）和 `not_found`（本轮未找到）。`runtime_test` 独立于馆藏订购与账号核验；任何候选工具都不构成查库依赖。

当 `--data-dir` 指向未自带 `tool_options.jsonl` 的旧版私有目录时，`catalog.py` 仅在 `id` 与 `url` 均与内置快照严格一致时才回退复用内置工具调查，避免跨校或自定义 ID 冲突导致误挂。
