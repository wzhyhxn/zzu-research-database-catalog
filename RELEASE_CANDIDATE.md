# GitHub Release 候选说明

**建议版本 v1.0.1**。本次优先修复 v1.0.0 的快照交付、安装和证据一致性问题，将用户侧检索扩展留给 v1.1.0。候选代码已推送到 `main`，尚未创建 v1.0.1 标签或发布 Release。

## 英文提交信息

```text
fix: refresh ZZU MetaERSP metadata and validate catalog updates before publishing

Rebuild the bundled catalog from public detail and filter responses.
Separate library metadata from access guidance, check cross-file references,
and make repeat installs independent of the PowerShell Get-FileHash command.
```

## 中文发布说明草稿

### 郑州大学研究数据库离线目录 v1.0.1

本次更新修复了 README 与实际安装快照不一致的问题。2026 年 12 月 14 日从郑州大学图书馆公开导航重新采集 200 个数据库，全部沿用原有 ID。另有 14 个外部公开来源。

- 199 个库含简介，188 个有馆方学科，187 个有馆方资源类型。未命中的标签留空。
- 40 个库被馆方列入 CARSI 筛选。试用和自建筛选本次均未命中。个人登录、字段、年份、全文、导出及 API 权限仍需核实。
- 采集结果先在临时目录校验，原始采集日随快照保留。CLI 可直接核对实际覆盖率与快照统计。
- 修复 Windows PowerShell 重复安装失败，改进 Bash 重复安装与备份逻辑。
- 继续使用 Python 3.10+ 标准库，日常检索无需联网。保留原有命令和私有目录选项。

**升级提示**　安装本地包请使用 `-Local` 或 `--local`。维护者更新请改用 `pipeline/refresh_catalog.py`。单独运行清洗或知识库构建默认生成预览文件。旧原始文件需要注明原采集日，通用抓取已移除 Cookie 参数。详见 [变更记录](CHANGELOG.md) 和 [测试报告](TEST_REPORT.md)。

## 发布前检查清单

- [x] 核对 v1.0.0 基准、上游声明及 MIT LICENSE。
- [x] 采集真实公开元数据，核对两轮成功结果、日期、筛选统计和旧 ID。
- [x] 复核研究模板、反向引用、外部核验、可选工具和 README。
- [x] 运行 Windows 本地离线测试及重复安装回归。
- [x] 在 macOS 和 Ubuntu 执行 Bash 安装测试，核对 [三平台六组 CI](https://github.com/wzhyhxn/zzu-research-database-catalog/actions/runs/49283283974)。
- [ ] 维护者复核馆方简介的再分发条件、含 HTTP 的附加入口及冲突条目。
- [x] 复查实际提交差异，排除 HAR、原始响应、账号资料、CSV、SQLite、缓存及构建输出。已纳入 `.agents`、`.github`、`.gitattributes` 和 `.gitignore`。
- [ ] 维护者决定版本号后再创建标签，核对发布标签与预期提交一致。在隔离目录从该标签安装，运行 `stats` 和 `find`。
- [ ] 对最终上传的压缩包核对 SHA-256，在发布页记录测试环境及尚未验证范围。

如发布前更新快照，请同步更新上述草稿、质量报告和回归样本。当前文稿中的数字只适用于本次候选。
