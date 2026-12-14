# 目录数据质量报告

**采集完成于 2026-12-14 12:49:39（北京时间，UTC+08:00）。** 本轮快照为 `live_portal_snapshot`，含 200 个不同的数据库 ID 和 14 个外部来源。七份发布资产通过结构和引用检查。覆盖率的分母为去重后的 200 个馆方条目。

## 数据来源与采集方法

[郑州大学图书馆](https://library.zzu.edu.cn/) 的 [数据库导航](https://resourcelib.zzu.edu.cn/databaseList) 通过 [MetaERSP](https://api.metaersp.cn/metaapi) 提供公开元数据。馆代码 `051002`，应用代码 `meta_bc`。未提交个人认证资料，未调用订阅内容接口。

| 路径（相对 API 根地址） | 方法 | 最终一轮的用途 |
| --- | --- | --- |
| `/meta-bc-resource/edge/ldb/v1.5/portalLdbguideList` | POST | 1 次 detail 全量，20 次学科、25 次类型、1 次 CARSI、2 次建设状态筛选 |
| `/meta-bc-resource/edge/ldb/v1.5/getCustomSubjectList` | POST | 1 次，取得 20 个学科选项 |
| `/meta-core-resource/edge/database/v1.5/getRecordTypeList` | GET | 1 次，取得 25 个资源类型选项 |

最终一轮共 51 个请求，默认间隔 0.8 秒。按 `databaseNum` 关联各次结果。两次成功采集的全部记录与筛选汇总一致。另一次尝试在资源类型“档案”查询时发生 TLS 中断，未产出候选文件。单独核对的 concise 响应覆盖 200 个库，没有有效简介。

## 与旧版核对

| 指标 | 12 月 13 日安装快照 | 12 月 14 日发布候选 |
| --- | ---: | ---: |
| 目录 ID 数 | 200 | 200 |
| 含有效简介 | 0 | 199 |
| CARSI 标记 | 29 | 40 |
| 可追溯到馆方逐项反查的学科与类型 | 旧数据无法认定 | 188 / 187 |

两个 ID 集合相同。CARSI 名单交集为 14，本次新增标记 26，旧标记中有 15 个未命中。先前的别名提示与当前馆方筛选依据不同，不能将差额解释为授权开通或取消。原始响应含敏感参数，不随包分发。

## 覆盖与缺失

| 字段 | 有值或命中 | 比例 | 解释 |
| --- | ---: | ---: | --- |
| ID、标题、馆方详情 URL | 200 | 100% | ID 与 URL 参数逐项对应 |
| 清洗后简介 | 199 | 99.5% | CalisE读 缺失，未补写 |
| 馆方学科 | 188 | 94.0% | 37 个库多选，共 285 次关联 |
| 馆方资源类型 | 187 | 93.5% | 51 个库多选，共 286 次关联 |
| 同时有学科和类型 | 184 | 92.0% | 4 个仅有学科，3 个仅有类型，9 个两者都缺 |
| 别名 | 66 | 33.0% | 含项目补充词，不能当作馆方原文 |
| CARSI 筛选 | 40 | 20.0% | 仅表示被列入筛选 |
| 试用 / 自建 | 0 / 0 | 0% / 0% | 本次分别核对状态码 3 和 1 |
| 实际账号、字段、导出、API 权限 | 0 个库实测 | 0% | 四项均保留 `not_tested` |

馆方“综合”学科命中 95 个库。资源类型词表中有 9 项零命中，仍保留在快照中。逐词计数见 `snapshot.json` 的 `metaersp.subject_counts` 及 `record_type_counts`。没有用标题推断补齐官方空值。

**缺少学科的 12 个库**包括 Spischolar 学术资源、古籍馆数据库镜像、瀚堂典藏、阿帕比数字资源平台（全省联采）、CCS Chemistry、ChemRxiv、ChemSpider、PubChem、X-MOL、全球免费资源平台、全球科技文献数据平台和国际开放获取期刊推荐名录（OARL）。

**缺少类型的 13 个库**包括古籍馆数据库镜像、教参平台服务系统、百链、CCS Chemistry、ChemRxiv、ChemSpider、PubChem、PubScholar、X-MOL、全球免费资源平台、全球科技文献数据平台、国际开放获取期刊推荐名录（OARL）和 SciVal。

## 分组与状态交叉检查

| 主导航分组 | 商业（2） | 免费（0） | 合计 |
| --- | ---: | ---: | ---: |
| 中文 | 67 | 0 | 67 |
| 外文 | 52 | 1 | 53 |
| 免费 OA | 5 | 75 | 80 |
| 合计 | 124 | 76 | 200 |

兼容分类为正式 119、免费 OA 81。ACM Digital Library 跨组列示，按外文主组统计一次。Project MUSE 在外文组且标为免费，简介还提到历史购置情况，需按模块核实。免费组中 CALIS 联合目录、OpenSign、中国知识产权网、全球科技文献数据平台和 OARL 标为商业，均保留冲突说明，不承诺公网直连。

## 引用与发布检查

| 资产 | 数量与检查 |
| --- | --- |
| `catalog.jsonl` | 200 个馆方 ID，全部唯一，日期一致。3 条存在认证信息脱敏提示 |
| `external_sources.jsonl` | 14 个外部 ID，与馆方 ID 无交集 |
| `research_projects.json` | 5 个项目、11 项需求。项目和项目内需求 ID 已核对 |
| `research_matches.jsonl` | 51 条关联。按模板重算，逐项比对排序、证据和反向引用 |
| `public_checks.jsonl` | 1 条 2026-12-08 的世界银行历史样本记录。本轮未复测该接口 |
| `tool_options.jsonl` | 207 条调查，覆盖 200 个馆藏及 7 个外部来源。44 条含候选，共 64 次候选关联、52 个不同名称。所有运行状态均为 `not_run` |
| `snapshot.json` | 重新核对数量、日期、建设状态分布、筛选计数、学科与类型词表 |

来源重复和孤儿引用均为 0。工具条目的 URL、出处、授权说明与范围做了字段检查。通过 GitHub 查询调查数据所涉 19 个不同仓库，其中 1 个已归档。仓库可见不证明兼容或持续维护。未验证所有链接的可达性。82 个库的附加入口含 HTTP 地址，使用时优先从馆方 HTTPS 详情页进入。

## 离线复核

```sh
python pipeline/verify_assets.py
python .agents/skills/zzu-research-database-catalog/scripts/catalog.py stats
python -m unittest discover -s tests -v
```

本报告固定记录本次采集。后续更新须按实际返回重新计算覆盖与差异，不能将本报告的数字作为采集目标。
