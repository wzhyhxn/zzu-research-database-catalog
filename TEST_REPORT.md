# P0 测试报告

**测试日期为 2026-12-14（北京时间）。** 在 Windows x64 上使用 CPython 3.14.6 和 [Python 官方 3.10.11 嵌入发行包](https://www.python.org/downloads/release/python-31011/)。Windows 安装用例通过子进程调用 Windows PowerShell 5.1，禁用个人配置。测试目录与真实客户端隔离。

## 运行结果

| 对象 | 发现 | 通过 | 失败 | 错误 | 跳过 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 初始源码，Python 3.14.6 | 17 | 16 | 1 | 0 | 0 |
| 合并额外快照回归及安装修复，Python 3.14.6 | 18 | 18 | 0 | 0 | 0 |
| 同一阶段，Python 3.10.11 | 18 | 18 | 0 | 0 | 0 |
| 增加完整更新测试后首次运行，Python 3.10.11 | 41 | 39 | 0 | 1 | 1 |
| 首次推送前，Python 3.10.11 | 42 | 41 | 0 | 0 | 1 |
| 首次推送前，Python 3.14.6 | 42 | 41 | 0 | 0 | 1 |
| 短路径修复后，Python 3.10.11 | 43 | 42 | 0 | 0 | 1 |
| 短路径修复后，Python 3.14.6 | 43 | 42 | 0 | 0 | 1 |

两种 Python 运行同一套用例，结果不累加。最终唯一跳过项是原生 POSIX Bash 安装测试。

**安装器问题。** 初始唯一失败为 `test_powershell_local_installer_idempotent`。第一次安装成功，第二次在比较内容时无法解析 `Get-FileHash`。改用 .NET SHA-256 后保留原断言，另加一项显式禁用该命令的测试，检查不变时返回 False、变更时更新及备份保留。另在 PowerShell 7.6.9 下执行预览、首次安装和重复安装，确认预览未写入文件，安装结果依次为 True、False。安装副本运行 `stats` 返回 200 库、40 个 CARSI 标记，覆盖一致。

**临时目录清理。** 完整更新测试将一条简介清空，程序按预期拦截覆盖下降。Python 3.10 在退出临时目录时出现 Windows 错误 145，掩盖了原始校验异常。对共享冲突及目录暂时非空加入有限清理重试，其他错误照常抛出。增加模拟重试测试，确认保留原始校验错误，两个解释器均复测通过。

## GitHub Actions 跨平台复核

[首次运行](https://github.com/wzhyhxn/zzu-research-database-catalog/actions/runs/49282626338) 的 macOS 和 Ubuntu 四组通过。Windows 两组各发现 42 项，39 项通过、1 项失败、1 项错误、1 项平台跳过。两项异常都发生在 PowerShell 安装阶段。使用带源缓存的临时目录和 Windows 8.3 短路径在本机复现了 `Unexpected cache path`。修复前新增用例失败，修复后通过。安装器先展开已存在目录，再构造暂存路径，保留缓存清理的目录边界检查。

[修复后的运行](https://github.com/wzhyhxn/zzu-research-database-catalog/actions/runs/49283283974) 对应 [94438d8](https://github.com/wzhyhxn/zzu-research-database-catalog/commit/94438d804438ee340d3889df97618b62f49b9f27)。下表按单个 Python 版本计数。每组先运行资产核对，再执行单元测试。

| 运行环境 | Python | 发现 | 通过 | 失败及错误 | 平台跳过 |
| --- | --- | ---: | ---: | ---: | --- |
| Windows | 3.10、3.14 | 43 | 42 | 0 | 1 项 Bash |
| macOS | 3.10、3.14 | 43 | 40 | 0 | 3 项 Windows PowerShell |
| Ubuntu | 3.10、3.14 | 43 | 40 | 0 | 3 项 Windows PowerShell |

## 实际覆盖

| 位置 | 核对内容 |
| --- | --- |
| `test_catalog.py` | 资产、馆方统计、14 组查询的前六名、CARSI 过滤、13 组工具挂接、全部模板方案、SQLite、CSV 合格与不合格样本、试用过期 |
| `test_metaersp.py` | 6 项离线模拟，含 detail 与 concise、多标签交叉、未知 ID、请求失败保护、HTML 及 URL 清洗 |
| `test_pipeline.py` | 合成 HAR 导入、脱敏、工具匹配、旧 ID 重绑、快照差异、Windows 两次安装 |
| `test_release.py` | 混合响应、冲突拒绝、筛选失效、网络超时与 TLS 退避、访问拒绝不重试、日期时区、嵌套认证、权限冲突、引用损坏、重复更新、回滚与安装备份 |
| `verify_assets.py` | 七份发布资产、索引双向一致性、按词表重算、日期、状态和 README 自动区块 |

## 在线采集与离线重建

单独实测简表及两轮完整详情采集。最终一轮 51 次请求成功。中间一次尝试在“档案”筛选时连接异常并停止，未写候选文件。此异常单列记录，不计入离线单元测试。两轮成功结果按全部记录和反查报告比对一致。复用带时间戳的固定输入再次重建，确认重复执行没有数据差异。原始输入含供应商访问参数，不随包发布。

## 复现

在解压后的仓库根目录执行。系统仅提供 `python3` 或 `py` 时替换解释器名。

```sh
python --version
python -m unittest discover -s tests -v
python pipeline/verify_assets.py
python .agents/skills/zzu-research-database-catalog/scripts/catalog.py stats
python .agents/skills/zzu-research-database-catalog/scripts/catalog.py find "知网" --carsi
```

独立核验在线采集可按 [README](README.md) 的维护流程执行。目录可能变化，先预览并核对差异。重放旧采集需要相应的原始文件，检查随包资产无需网络。

## 未执行或未证实

- 本机 Windows 未执行 POSIX Bash 测试。该用例已在 macOS 和 Ubuntu 的 GitHub Actions 中执行。
- 未创建新标签、测试候选远程标签安装、发布 GitHub Release 或实际加载各客户端。未对断电、并发写入或硬件故障做容灾测试。
- 未登录数据库、VPN 或 CARSI，未测试全文、数据导出、专用 API/MCP 或收费工具。CSV 用例使用合成数据。公开核验历史样本未在本轮重复请求。
