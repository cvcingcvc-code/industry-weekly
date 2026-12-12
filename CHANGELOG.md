# 更新日志

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [0.1.0] - 2026-12-12

首个可运行版本。核心目标：**能真实跑出可核验的周报，且不欺骗使用者**。

### 新增

#### 采集

- RSS（feedparser）与 HTML 列表页（httpx + BeautifulSoup/lxml）双通道采集
- `DomainThrottle`：每域名请求间隔硬下限 3 秒（`threading.Lock` + `monotonic`）
- `urllib.robotparser` robots.txt 校验，404 视为放行
- 数据源健康状态四态：`ok` / `ok-empty` / `error: ...` / `disabled` / `robots_blocked`
- 单源失败不中断整体任务，失败信息汇入 `result.errors`
- URL 日期解析支持两种形态：`/2026/12/11/` 与 `/26-1211-11-`
- `extract_evidence()`：优先提取含数字的句子作为事实引用

#### 日期可信度

- 三态模型：`DATE_EXACT` / `DATE_ASSUMED` / `DATE_UNKNOWN`
- `assume_recent` 显式开关，无日期时按「近期」处理并标注「推定近期」
- `published_str` / `date_note` / `is_date_trusted()` 派生属性编码展示逻辑

#### 打分与过滤

- 行业锚点校验（`industry_anchors`）
- 泛词黑名单 `GENERIC_ANCHOR_BLACKLIST`：价格、出口、关税、汇率、开工率、装置检修、原油、煤炭、运价等不作为行业证据
- 显式声明锚点时不再混入 `keywords`
- `accept_generic_macro` 开关 + 宏观数据词二次校验
- 标题去重（rapidfuzz `token_set_ratio`）
- 竞品名识别与加权

#### 三段式断言

- `ASSERTION_FACT` / `ASSERTION_INFERENCE` / `ASSERTION_RECOMMENDATION`
- `NewsItem` 拆分为 `impact_observed`（事实）/ `impact_inference`（推测）/ `impact_action`（建议）
- `Signal` 带 `basis` 依据字段，结论可回溯
- `derive_signals()` 推导机会 / 风险 / 关注点，全部标注断言类型

#### 报告

- 9 段固定结构：核心动态 / 原材料及成本 / 政策与市场 / 商业机会 / 风险预警 / 对客户影响 / 下周关注 / 趋势判断 / 来源与核验
- 三种产物：Markdown、HTML（邮件）、社交版
- PDF 通过 Playwright Chromium 渲染（三级降级 Chromium → WeasyPrint → 跳过）
- 品牌定制：公司名、Logo、主色、联系方式、页脚
- 规则模式**显式声明**：「规则模式（未调用大模型：关键词匹配 + 原文句提取）」
- 空报告分支说明「为什么是空的」，并明确禁止下调阈值凑数

#### QA

- 抽样回抓原文，优先 Playwright 渲染，失败降级 httpx+bs4
- 数字一致性校验 + 摘要重合度 + 模板页判定
- 输出 `qa.md`：逐条判定 / 低置信清单 / 处理建议

#### 成本

- `reports/cost.csv` 幂等 upsert
- 字段：采集数 / 去重数 / 保留数 / 请求数 / QA 抽样与通过率 / 耗时 / token / 金额
- 未启用 LLM 时明确标记 ¥0

#### 配置与行业

- 9 个行业客户配置，逐个真实运行验证：化工与原材料、跨境电商、电子制造、人工智能与软件、新能源、物流与国际贸易、文旅、通用制造、纺织
- 20 个数据源定义
- `source_overrides` / `source_whitelist` 按客户隔离

#### CLI

- `run`（含 `--client all` 串行跑全部客户，单失败不中断）
- `qa` / `doctor` / `sources` / `clients` / `cost`
- `--dry-run` / `--no-qa` / `--limit-sources` / `--week`
- `--send` 必须配合 `--yes` 双开关才真正发信

#### 工程

- 193 项自动化测试
- `ruff check` / `ruff format` 全绿
- GitHub Actions CI：lint + 多版本 Python 测试 + 配置解析校验
- `audit_c_drive.ps1`：C 盘增长基线与归因审计
- 全部可见数据放在项目外（venv、缓存、报告），`.gitignore` 严格排除

### 修复

- **`select_sources` 丢失数据源字段**：手工重建 `Source` 对象漏了 `url_pattern` / `assume_recent`，导致所有列表页类数据源（品橙旅游、环球旅讯等）永远采不到条目。改用 `dataclasses.replace()`，新增 7 项回归测试
- **跨行业污染**：化工报告出现钢材新闻。根因为「价格」「开工率」被当作行业锚点。三层修复（黑名单扩容 + 显式锚点隔离 + 双例外校验）
- **同一篇条目重复出现在两段**：`core_items` 与 `policy_market_items` 各自从全集取数。改为核心段 URL 从分类段排除，并区分「本当没有」与「已在上方列示」
- **锚点与关键词判定口径不一致**：正文放行要求 ≥2 个锚点，关键词命中却看标题+摘要，导致 36氪 这类「标题口语化、正文在摘要」的源被系统性误杀。改为 ≥1 正文锚点 + ≥2 关键词
- **行业锚点不参与打分**：`industry_anchors` 只做准入闸门，标题明确点名「液碱」「磷酸」的条目仍被判 1 分淘汰。修正为标题命中锚点即达阈值
- **站点 SEO 模板被当摘要**：隆众资讯 meta description 是站级模板（「提供液氯快讯,今日液氯价格…」，连品种都写错）。增加 `is_keyword_stuffing()` 识别 + 段落相关性兜底
- **栏目页被当新闻**：SMM 用 `/list/<id>` 与品种页承载数据看板，「光伏组件招标汇总」被当成新闻收进报告。增加 `_LISTING_URL_RE` 通用过滤 + `url_pattern` 精确限定
- **相对日期被降级**：列表页只有「1天前」时退回 `assume_recent`，把有日期的条目标成「推定」。新增 `_parse_relative_date`
- **文旅误收外贸宏观数据**：`accept_generic_macro` 被误设为 true，导致「广东前11个月外贸进出口10.81万亿」进入文旅报告。已关闭
- **摘要补抓预算不足**：38 条缺摘要只补 16 条，超预算条目退化为「仅有标题」，QA 通过率跌到 20%。提高到 28 条并优先补标题带锚点的条目（化工 QA 20% → 80%）
- **出口新闻误收**：修正为需显式开启 `accept_generic_macro` 且含宏观数据词
- **假定日期与无日期无法区分**：`published_str` 增加「日期未标注（推定近期）」
- **`--client all` 不支持**：CLI 增加 `all` 分支
- **PowerShell 中文乱码**：4 个 `.ps1` 转为 UTF-8 with BOM；`run.ps1` 内置 `chcp 65001` + `PYTHONIOENCODING`
- **路径解析多剥一层**：`run.ps1` / `install.ps1` 三处修正（`E:\` → `E:\dev`）
- **C 盘累积 2.8GB 缓存**：清理 pip/npm 缓存，`.env` 固化 `PIP_CACHE_DIR` / `NPM_CONFIG_CACHE` / `TMP` / `TEMP` / `PLAYWRIGHT_BROWSERS_PATH`
- **lint 误报 RUF100**：移除未启用规则的 `noqa`
- **样例泄露本机绝对路径**：`examples/*/run.json` 的 `files` 字段保留了 `E:\dev\industry-weekly\reports\...`，随仓库公开。改为只保留文件名，并增加 `test_examples_sanitized.py`（14 项）拦住同类泄露——这类问题不会让功能测试变红，只能靠断言

### 已知限制

- **Windows 计划任务自动安装 BLOCKED**：`schtasks.exe` 与 COM 被安全策略拦截，不绕过。提供 3 种手动方案（`docs/SCHEDULING.md`）
- **纺织行业 0 条**：4 个垂直源实测 HTTP 000 不可达，属数据覆盖限制，不通过降阈值造假
- **SPA 站点正文需 Playwright**：未装 Chromium 时 QA 判「需人工复核」（真阳性，非误判）
- **WeasyPrint 在 Windows 不可用**：缺 GTK 库，PDF 走 Chromium
- **语义去重缺失**：仅标题相似度，不做 embedding
- **`ok-empty` 无主动告警**：仅统计，建议后续增加告警

---

## 版本规划

### [0.2.0] - 计划中

- `ok-empty` 主动告警
- 语义去重（embedding）
- 数据源自动健康巡检
- 多客户品牌隔离的规范化方案

### [0.3.0] - 计划中

- Web 界面（配置管理 + 报告浏览）
- 历史归档与对比视图
- 失败自动重试队列
