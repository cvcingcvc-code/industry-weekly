# 已知问题

按「影响程度 × 是否阻塞使用」排序。每条都注明**是否可通过配置绕过**，以及**我们为什么这样处理**。

---

## 一、阻塞级

### 1.1 Windows 计划任务自动安装 BLOCKED

**现象**

```
schtasks.exe        → PROGRAM BLOCKED BY SECURITY POLICY
COM Schedule.Service → 同样被拦截
```

**影响**：无法一键注册定时任务，必须手动配置。

**处理**：**不尝试绕过安全策略。**状态标记为 `BLOCKED`，脚本保留（`schedule_install.ps1` / `schedule_remove.ps1`），在 `docs/SCHEDULING.md` 提供三种手动方案：

- 方案 A：管理员权限运行脚本
- 方案 B：`taskschd.msc` 图形界面
- 方案 C：启动文件夹快捷方式（最简单）

**已验证可用**：`run.ps1 --client all` 手动/半自动执行正常。

---

## 二、行业覆盖问题

### 2.1 纺织行业长期只 1 条（数据源客观缺失）

**现象**：`demo-textile` 采集 30 条，保留 1 条，且该条来自综合财经源（不是纺织垂直源）。早前该客户为 0 条。

**根因**：四个纺织垂直源实测全部 HTTP 000 不可达：

| 源 | 结果 |
|---|---|
| tex-asia | HTTP 000 |
| ctei | HTTP 000 |
| chinayarn | HTTP 000 |
| 168tex | HTTP 000 |

**这是数据覆盖限制，不是代码缺陷。**

**处理**：如实报告，报告模板中说明「本期无符合行业锚点的信息」，**不通过下调 `score_threshold` 造出内容**。

**修复方向**（需人工/采购介入）：

1. 采购商业纺织数据源
2. 尝试其他可访问的行业站
3. 手工维护 RSS 清单

### 2.2 文旅/物流依赖 SPA 站点，QA 需人工复核

**现象**：

- `tourism-pinchain` / `tourism-traveldaily` 列表页可采（78 / 39 条候选），详情页正文由 JS 注入，静态 HTML 的 body 仅 1 字 / 660 字
- `ship.sh`（航运界）列表页用相对日期（「1天前」），需换算

**已处理**：

- 相对日期已支持换算（`_parse_relative_date`），标 `DATE_EXACT` 而非 `DATE_ASSUMED`
- 安装 Chromium 后 QA 用 Playwright 渲染，文旅正文可取到 2774 / 2508 字

**仍存在**：QA 对部分 SPA 页面仍只能标「需人工复核」——这是正确行为，不是误判。

### 2.3 SMM 站点结构特殊

**现象**：SMM（上海有色网）站内有三类链接：

| 链接形态 | 性质 | 处理 |
|---|---|---|
| `hq.smm.cn/<品种>/list/<id>` | 数据看板栏目页 | 已由 `_LISTING_URL_RE` 过滤 |
| `hq.smm.cn/<品种>/<id>` | 品种行情数据页 | 已由 `url_pattern: news.smm.cn/news/` 限定排除 |
| `news.smm.cn/news/<ID>` | 真实新闻 | 正常采集 |

**踩过的坑**：「光伏组件招标汇总」「镀锌、氧化锌、压铸锌合金」这些标题看着像新闻，实际是数据看板页，没有发布日期与正文，被当成新闻收进报告后 QA 判「正文疑似模板页」。

**修复**：`smm-metal` 源加 `url_pattern: "news.smm.cn/news/"`，只收真新闻（首页实测 100 条可用）。

**仍存在**：SMM 新闻页正文也是 JS 渲染，QA 可能抓不到（实测某条只取到 23 字），标「需人工复核」。

### 2.4 新能源覆盖薄弱（仅 1 条）

**现象**：`demo-newenergy` 采集 47 条，保留 1 条（SMM 的汽车出口专题），QA 未能自动核实。

**原因**：

- 没有可用的新能源垂直源（电池、光伏、储能方向）
- SMM 有色/汽车内容与新能源主题只部分相关

**建议**：接入电池网、OFweek 光伏/储能、北极星太阳能等垂直源（未实测，需先验证可达性与 robots）。

### 2.5 `stats-gov-cn` 偶发 HTTP 502

**现象**：国家统计局站点偶发 502。

**处理**：系统记为 `error: HTTP 502 ...`，**不中断其他源**，`source_health.failed += 1`。这是正常的降级行为。

---

## 三、功能局限

### 3.1 PDF 依赖 Chromium

**现象**

```
Chromium: BrowserType.launch: Executable doesn't exist at ...
WeasyPrint: cannot load library 'libgobject-2.0-0'
```

**根因**

- Chromium 未安装 → 路径不存在
- WeasyPrint 在 Windows 需要 GTK 运行库，通常缺失

**处理**：三级降级 Chromium → WeasyPrint → 跳过（产物列表标「未生成」+ 原因）。PDF 走 Chromium 即可，已实测 253KB 正常产出。

### 3.2 规则模式的判断深度有限

**现象**：无 LLM 时，影响分析是模板化的（按分类套用「属于行业面上的变化，建议作为背景信息」）。

**处理**：**如实声明**。报告里的模式标签是：

> 规则模式（未调用大模型：关键词匹配 + 原文句提取）

趋势段措辞降级为「仅作分布描述，未包含因果判断；建议接入 LLM 后重跑」。

**不做**：不把规则结果包装成「AI 深度分析」。

### 3.3 摘要依赖列表页或 meta description

**现象**：部分条目只有标题，摘要补抓失败时报告里是「仅有标题可判断，需打开原文确认细节」。

**原因**：列表页只给标题；详情页 meta description 缺失或需 JS 渲染。

**处理**：明确标注，不虚构摘要。

### 3.4 去重只看标题相似度

**现象**：同一事件被不同媒体用差异较大的标题报道时可能重复保留。

**当前实现**：rapidfuzz `token_set_ratio` 阈值判定。

**局限**：不做语义去重（需 embedding）。

### 3.5 邮件发送需双开关

**行为**：`--send` 必须配合 `--yes` 才真正发送，默认只生成 `.eml` 草稿。

**原因**：防止误发客户邮件。这是**故意的限制**，不是缺陷。

---

## 四、环境相关

### 4.1 PowerShell 5.1 中文乱码

**现象**：`.ps1` 报 13 个语法错误，中文变 `鍊欓€夌洏锛?`。

**根因**：UTF-8 无 BOM 的文件被 PS 5.1 按 GBK 解码。

**处理**：所有 `.ps1` 转为 UTF-8 **with BOM**。`run.ps1` 内置 `chcp 65001` + `PYTHONIOENCODING=utf-8` + `PYTHONUTF8=1`。

**注意**：修改 `.ps1` 后务必保持 BOM，否则会复发。检查方法见 `docs/DEPLOYMENT.md` 第 2.4 节。

### 4.2 Python 输出重定向到文件时无进度

**现象**：`> log.txt` 后日志文件一直是 0 字节，直到进程结束。

**根因**：Python 对文件输出默认全缓冲（不是行缓冲）。

**处理**：这是预期行为。要看实时进度用 `python -u` 或用报告目录的时间戳推断。

### 4.3 C 盘占用

**历史情况**：曾涨 856MB，归因结果：

| 来源 | 大小 | 是否本项目 |
|---|---|---|
| pip 缓存 | 2.3GB（历史累积） | 是（已清理） |
| npm `_cacache` | 529MB | 是（已清理） |
| 微信 | 405MB | 否 |
| 飞书 / WorkBuddy 日志 | 后台 ~1.4GB/小时 | 否 |

**当前措施**：

- `.env` 写死 `PIP_CACHE_DIR` / `NPM_CONFIG_CACHE` / `TMP` / `TEMP` / `PLAYWRIGHT_BROWSERS_PATH` 到 E 盘
- `audit_c_drive.ps1` 提供 `-Baseline` / `-Compare`，按路径归因区分「本项目写入」与「第三方写入」

**判定标准**：本项目相关增长 < 100MB。

**重要**：不能仅以「`.env` 存在」作为隔离成功的证据——必须实际审计子进程是否继承了这些变量。见 `docs/DEPLOYMENT.md` 第六节。

---

## 五、已修复（保留记录供追溯）

| 问题 | 根因 | 修复 | 回归测试 |
|---|---|---|---|
| 化工报告全是钢材 | 「价格」「开工率」被当行业锚点 | 泛词黑名单扩容 + 显式锚点不混入 keywords | `test_steel_news_rejected_for_chemical` |
| **文旅/所有列表页源 0 条** | `select_sources` 手工重建 `Source` 丢 `url_pattern`/`assume_recent` | 改用 `dataclasses.replace()` | `test_override_enables_but_keeps_all_fields` |
| 出口新闻进任何行业 | 「出口」被当锚点 | `accept_generic_macro` 显式开关 + 宏观词二次校验 | `test_macro_term_only_counts_once` |
| 假定日期与无日期无法区分 | `published_str` 未处理 assumed | 显示「日期未标注（推定近期）」 | `test_assume_recent_marks_assumed` |
| **同一篇条目出现在两段** | `core_items` 与 `policy_market_items` 各自从全集取 | 核心段 URL 从分类段排除 + `has_category` 区分文案 | `test_item_not_shown_twice_across_sections` |
| **锚点与关键词口径不一致** | 正文放行要求 ≥2 锚点，关键词却看标题+摘要 | 改为 ≥1 正文锚点 + ≥2 关键词 | `test_single_body_anchor_with_two_keywords_accepted` |
| **行业锚点不参与打分** | 锚点只做准入闸门，不加分 | 标题命中锚点即达阈值 3 分 | `TestTitleAnchorScores` |
| **SEO 模板被当摘要** | 隆众资讯 meta 是站级模板 | `is_keyword_stuffing` + 段落相关性兜底 | `test_keyword_stuffing_detected` |
| **栏目页被当新闻** | SMM 用 `/list/` 与品种页承载数据看板 | `_LISTING_URL_RE` + `url_pattern` 限定 | `test_list_pages_filtered` |
| 相对日期被降级为「推定」 | 只解析绝对日期 | `_parse_relative_date`（1天前/昨天/今天） | `test_relative_date_parsed_as_exact` |
| 文旅误收外贸宏观数据 | `accept_generic_macro` 被误设 true | 关闭该客户开关 | `test_foreign_trade_data_rejected_for_tourism` |
| `--client all` 不支持 | CLI 只接受单客户 | 增加 `all` 分支串行执行 | 手动验证 |
| `run.ps1` 找不到 venv | 路径多剥一层（`E:\` 而非 `E:\dev`） | `$DevRoot = Split-Path $RepoRoot -Parent` | 手动验证 |
| `.ps1` 中文乱码 | UTF-8 无 BOM | 全部转 UTF-8 with BOM | 手动验证 |

完整过程见 `docs/rsi/`。

---

## 六、不在计划内（明确不做）

| 事项 | 原因 |
|---|---|
| 绕过反爬（Cookie/验证码/付费墙） | 合规红线 |
| 采集个人信息 | 合规红线 |
| 本地跑大模型 | 用户硬性要求（一律云端 API） |
| 降低请求间隔到 3 秒以下 | 合规红线 |
| 为凑数量下调 `score_threshold` | 会破坏产品可信度 |
| 把规则模式包装成大模型分析 | 欺骗客户 |
