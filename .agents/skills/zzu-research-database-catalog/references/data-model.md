# 数据模型与证据规则（郑州大学版）

`assets/` 中的全部文件使用 UTF-8 编码。郑州大学馆藏条目使用稳定字符串主键（实时快照前缀 `zzu-`，初始公开核验种子前缀 `zzu-seed-`）；外部公开数据源使用 `ext-` 前缀。

| 文件 | 内容 |
| --- | --- |
| `catalog.jsonl` | 郑州大学图书馆资源名称、分组、公开学科/类型、别名、简介、兼容分类与建设状态、CARSI/VPN 提示与馆方入口 |
| `external_sources.jsonl` | 通用官方公开披露、统计、生物医学、化学、专利与开放学术元数据入口 |
| `tool_options.jsonl` | 按 `source_id` 关联的可选 API、MCP、CLI、SDK 与 Agent Skill 候选调查 |
| `research_projects.json` | 面向郑大优势与通用学科的研究场景、取数需求、来源排序与核验清单 |
| `research_matches.jsonl` | 展平后的“研究需求 ↔ 来源”检索索引（由 `pipeline/sync_matches.py` 自动生成） |
| `public_checks.jsonl` | 带独立核验日期的历史公开接口样本记录 |
| `snapshot.json` | 快照日期、快照模式（`bootstrap_seed` / `live_portal_snapshot`）、馆方来源 URL、白名单前缀与行数统计 |

`--data-dir` 支持加载任意符合上述结构的兼容本地目录（例如院系内部补充清单或个人已核验笔记），原公开目录可保持只读。

## MetaERSP 详情与筛选结果

完整采集在 `snapshot.json` 中写入 `metaersp`，记录简介、学科、类型、CARSI、试用和自建的实际覆盖及筛选项数量。仅导入导航列表的旧快照可能含推断标签，不能据此宣称已核验馆方筛选结果。

- `description` 取自馆方 `intro` 的可见文本，清除 HTML 标签及认证参数。没有可用简介时省略该字段。
- `metadata.学科` 与 `metadata.类型` 按馆方词表顺序用英文分号分隔，斜线属于标签本身。未命中任何筛选项时使用空字符串。“综合”是馆方学科名称，只有实际命中才会写入。
- `access_assessment.carsi_supported` 表示是否命中馆方“CARSI访问入口”筛选。未列入筛选不能证明平台不支持 CARSI。列入筛选也不能证明个人身份已经登录成功。
- `access_assessment.metaersp_build_status` 保留馆方状态码，0 为免费、1 为自建、2 为商业、3 为试用。目录 `status` 兼容原有口径，试用和自建按馆方筛选核验，其余库参考免费分组和建设状态。两者冲突时见 `notices`。

### 可追溯字段

- `collected_at` 为采集完成时刻（带时区）。`checked_on` 取北京时间自然日。`request_count` 包含实际重试次数。历史原始数据缺日期时需明确提供原采集日，不能用重建时间代替。
- `metaersp.subject_counts` 和 `record_type_counts` 保留逐项命中数，包括零命中的词。按库计覆盖时，同一库只算一次。`stats.coverage` 从目录重算，`coverage_consistent` 为 null 表示无对应历史汇总。
- `access_assessment.metaersp_groups` 首项是主分组，后接交叉分组。`group` 归一化展示主分组。`status` 及旧键 `metadata.订购状态` 是兼容分类，均不能单独证明学校采购或个人权限。免费分组与商业建设状态冲突时不推荐直接访问。
- `provenance` 中 `official_filter` 表示馆方筛选，`source` 表示输入原值，`inferred` 表示推断，`unknown` 表示无证据，`derived` 表示按兼容规则合成，`guidance` 表示访问建议。`local_aliases` 和 `local_tags` 列出项目补充词，其余网络徽标来自馆方。简表无明确 CARSI 证据时保留布尔值 false，同时标记 unknown。
- `snapshot_mode` 的 `imported_snapshot` 用于本地导入，`bootstrap_seed` 仅供示例。仅有完整 detail 和反查报告的采集结果可经发布流程生成内置 `live_portal_snapshot`。
- 研究模板保留来源次序。`research_matches.jsonl` 按项目、需求、来源展开，来源记录中的 `research_matches` 为对应反向引用。无模板引用的库仍可独立检索。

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
- `off_campus_methods` 与 `carsi_supported`：分别给出校外访问建议和 CARSI 标记（`VPN`、`CARSI`、`公网直连`）；是否成功登录仍取决于当前有效师生身份与馆方实时开关。
- `account_login`、`fields`、`export`、`api_permission`：默认显式记录为 `not_tested`，只有实测通过后才可在本地私有副本中更新。
- `trial_period`：`catalog.py` 查询时会自动将截止日与系统当日对比，若已过期则动态附加 `trial_expired: true` 与提示说明。
- `audit-csv` 仅能检查本地 CSV 样本的缺列、空值、复合键重复及起止日期边界，无法发现区间内部缺失，完整面板核验还需结合交易日历或完整主体清单。

## 可选工具调查（`tool_options.jsonl`）

状态分为五档：`dedicated_tool`（专用工具）、`reusable_interface`（可复用官方/标准接口）、`adaptation_needed`（需适配）、`unverified_lead`（仅线索）和 `not_found`（本轮未找到）。`runtime_test` 独立于馆藏订购与账号核验；任何候选工具都不构成查库依赖。

当 `--data-dir` 指向未自带 `tool_options.jsonl` 的旧版私有目录时，`catalog.py` 仅在 `id` 与 `url` 均与内置快照严格一致时才回退复用内置工具调查，避免跨校或自定义 ID 冲突导致误挂。
