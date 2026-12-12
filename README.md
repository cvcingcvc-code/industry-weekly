# 行业舆情与竞品周报自动生成系统

> 面向 B2B 中小企业的「行业情报自动化」工具：每周自动采集公开信息、按行业过滤打分、生成结构化周报（Markdown / HTML / 社交版 / PDF）、并对内容做抽样核实。

**当前版本**：`0.1.0`　**状态**：可运行原型，已通过 193 项自动化测试

---

## 一、这个项目解决什么问题

中小企业做行业情报的典型困境：

| 现状 | 结果 |
|---|---|
| 靠人工刷公众号和行业网站 | 漏信息、耗时、无法沉淀 |
| 买行业数据库 | 贵，且不针对自己业务判断 |
| 用通用 AI 直接问 | 编造数字，无法核验，不能对外发 |

本项目提供一个**可核验、可复现、成本可控**的替代方案：

- **只采集公开信息**：公开网页列表页 + 公开 RSS，遵守 robots.txt
- **每条都带原文链接**：报告正文只写摘要，判断必须可回溯
- **区分事实 / 推测 / 建议**：不让推测伪装成结论
- **无日期不当成本周**：拿不到发布日期就明确标注「推定」或「日期未标注」
- **规则模式与 LLM 模式分开声明**：不用规则跑出来的东西冒充「大模型深度分析」

---

## 二、9 个行业的真实运行结果

以下是 2026 年第 49 周（2026-11-30 ~ 12-06）的实际运行数据，**不是构造的示例**。全部客户同一批代码、0 个数据源失败。

| 行业 | 客户 | 采集 | 去重 | 保留 | 耗时 | QA 通过 |
|---|---|---:|---:|---:|---:|---|
| 化工与原材料 | 山东鲁泰化工 | 52 | 50 | **15** | 123s | 4/5 (80%) |
| 文旅 / 景区运营 | 杭州溪山文旅 | 57 | 55 | **9** | 81s | 3/5 (60%) |
| 物流与国际贸易 | 上海顺捷国际物流 | 55 | 54 | **4** | 103s | 3/4 (75%) |
| 通用制造 / 五金 | 华鑫五金 | 40 | 36 | **4** | 97s | 2/4 (50%) |
| 跨境电商 | 云帆跨境 | 38 | 37 | **3** | 44s | 2/3 (67%) |
| 人工智能 / 企业软件 | 智谱未来科技 | 45 | 45 | **3** | 22s | 3/3 (100%) |
| 电子制造 | 深圳联芯电子 | 55 | 54 | **1** | 47s | 1/1 (100%) |
| 新能源 | 常州晟阳新能源 | 47 | 46 | **1** | 82s | 0/1 (0%) |
| 纺织 / 外贸 | 嘉兴锦程纺织 | 30 | 29 | **1** | 60s | 1/1 (100%) |
| **合计** | 9 个 | **419** | **393** | **41** | 约 11 分钟 | **19/27 (70%)** |

### 怎么读这张表

**保留数差异大是正常的，也是必要的。** 不同行业的公开信息密度完全不同：

- 化工、文旅有可用的垂直媒体（隆众资讯、中国化工网、品橙旅游、环球旅讯），一周能有几十条真新闻
- 纺织的 4 个垂直源实测全部不可达（HTTP 000），所以只剩 1 条来自综合财经源的内容

**没有为了"看起来很丰满"而调低阈值。** 某周只有 1 条，报告就写 1 条，并在空段说明原因。

**QA 通过率不等于内容质量。** QA 是"能否自动核实"，重型表格页（Mysteel 调价汇总）正文是表格，自动比对重合度天然偏低，会判"需人工复核"——这是保守判定，不是内容错误。未通过的条目全部列在 `qa.md` 里等人工确认。

---

## 三、核心特性

### 2.1 采集与过滤

- **两类数据源**：RSS（feedparser）+ HTML 列表页（httpx + BeautifulSoup）
- **合规硬约束**：`urllib.robotparser` 逐域校验；每域名请求间隔硬下限 3 秒；不绕过登录与付费墙；不采集个人信息
- **行业归属校验**：行业锚点（`industry_anchors`）+ 泛词黑名单（价格、出口、关税等通用商业词不作为行业证据）
- **标题去重**：rapidfuzz `token_set_ratio` 相似度合并
- **数据源健康状态**：`ok` / `ok-empty` / `error: ...` / `disabled` / `robots_blocked`，单源失败不中断整体任务

### 2.2 日期可信度三态

| 状态 | 含义 | 报告中呈现 |
|---|---|---|
| `DATE_EXACT` | 页面上下文或 URL 中的客观日期 | `2026-12-09` |
| `DATE_ASSUMED` | 列表页无日期，按配置「视为近期」 | `日期未标注（推定近期）` + 提示以原文为准 |
| `DATE_UNKNOWN` | 无任何日期依据 | 不经 `assume_recent` 时直接丢弃 |

> 设计取舍：宁可少几条，也不把旧闻当本周新闻。

### 2.3 三段式断言模型

每条判断被强制拆成三类，报告里分列呈现，不允许混写：

- **事实**（`fact`）—— 原文里能逐字核对的句子，带 `evidence` 引用
- **推测**（`inference`）—— 基于事实的推理，明确标注「推测」
- **建议**（`recommendation`）—— 面向客户的行动建议，不与事实混排

### 2.4 报告结构（9 段固定）

1. 本周行业核心动态
2. 原材料及成本变化
3. 政策与市场变化
4. 潜在商业机会
5. 风险预警
6. 对客户业务的具体影响
7. 下周值得关注的事项
8. 整体趋势判断
9. 原始信息来源与核验状态

每段都带来源标注；第 9 段是链接清单 + 核验状态表格。

### 2.5 QA 抽样核实

生成后自动回抓原文，做数字一致性与文本重合度对照：

- 优先 Playwright 渲染（应对 SPA 站点），失败降级 httpx+bs4
- 输出 `qa.md`：逐条判定 + 低置信内容清单 + 处理建议
- **判定偏保守**：正文抓不全时标「⚠️ 需人工复核」，而不是判通过

### 2.6 成本核算

`reports/cost.csv` 幂等 upsert 记录每次运行：采集数 / 去重数 / 保留数 / 请求数 / QA 通过率 / token 数 / 金额（¥/百万 token）。未启用 LLM 时明确标记 `¥0`，不虚构节省。

---

## 四、快速开始

### 3.1 环境要求

- Windows 10/11（PowerShell 5.1+）或 Linux/macOS
- Python 3.11+
- **不要求本地 GPU，不跑本地大模型**（LLM 一律调用云端 OpenAI 兼容 API）

### 3.2 安装（Windows）

```powershell
# 1) 安装：创建 venv、装依赖、生成 .env
.\install.ps1

# 2) 检查环境
.\run.ps1 doctor

# 3) 跑一个客户
.\run.ps1 run --client demo-chemical
```

### 3.3 安装（Linux / macOS）

```bash
./install.sh
./run.sh doctor
./run.sh run --client demo-chemical
```

### 3.4 手动安装（不想用脚本）

```bash
python -m venv /path/to/.venv-industry-weekly
/path/to/.venv-industry-weekly/bin/pip install -e .
cp .env.example .env        # 然后编辑 .env
industry-weekly doctor
```

### 3.5 配置 LLM（可选）

不配置也能跑（规则模式）。要开启 LLM 增强，在 `.env` 填：

```dotenv
LLM_BASE_URL=https://your-endpoint/v1
LLM_API_KEY=sk-...
LLM_MODEL=your-model
LLM_CONCURRENCY=2
```

> 任何 OpenAI 兼容 `/chat/completions` 的服务都可用。未配置时报告会明确写「规则模式（未调用大模型）」。

---

## 五、目录结构

```
industry-weekly/
├── src/industry_weekly/          # 主程序（16 个模块，约 3700 行）
│   ├── cli.py                    # 命令行入口
│   ├── pipeline.py               # 主流程编排
│   ├── collector.py              # RSS / HTML 采集
│   ├── scorer.py                 # 行业打分、三段式断言、信号推导（最大模块）
│   ├── models.py                 # 数据结构（含日期可信度、断言类型）
│   ├── renderer.py               # Markdown / HTML / 社交版渲染
│   ├── qa.py                     # 抽样核实
│   ├── dedup.py                  # 标题去重
│   ├── cost.py                   # 成本台账
│   ├── mailer.py                 # 邮件草稿与发送
│   ├── net.py                    # 请求限速、robots、UA
│   ├── config.py                 # 配置解析
│   └── paths.py / weeks.py / collect_meta.py
├── templates/                    # Jinja2 模板（Markdown / HTML / 社交版）
├── config/
│   ├── sources.yaml              # 20 个数据源定义
│   └── clients/*.yaml            # 9 个行业客户配置
├── branding/config.env           # 品牌色、公司名、联系方式（占位模板）
├── tests/                        # 193 项自动化测试
├── docs/                         # 架构、部署、配置、数据源、RSI 日志
├── examples/                     # 脱敏样例产物
└── reports/                      # 运行产物（不入库，见 .gitignore）
```

---

## 六、命令行用法

```bash
industry-weekly <command> [options]
```

| 命令 | 作用 |
|---|---|
| `run` | 生成一期周报 |
| `qa` | 对已有报告补跑抽样核实 |
| `doctor` | 检查环境与配置（依赖、路径、LLM、Playwright） |
| `sources` | 列出数据源与开关状态 |
| `clients` | 列出客户配置 |
| `cost` | 汇总 `reports/cost.csv` |

### 常用示例

```bash
# 跑单个客户，指定周
industry-weekly run --client demo-chemical --week 2026-W49

# 跑全部客户（串行，单个失败不中断）
industry-weekly run --client all

# 只看采集和打分，不生成产物
industry-weekly run --client demo-chemical --dry-run

# 不跑 QA（快速调试）
industry-weekly run --client demo-chemical --no-qa

# 生成邮件草稿但不发送（默认行为）
industry-weekly run --client demo-chemical

# 真实发送（必须显式双开关）
industry-weekly run --client demo-chemical --send --yes

# 汇总成本
industry-weekly cost
```

> `--send` 必须配合 `--yes` 才真正发送；默认只生成 `.eml` 草稿。这是防止误发客户邮件的硬闸门。

---

## 七、客户配置指南

在 `config/clients/` 下新建 `<client-id>.yaml`：

```yaml
name: 山东鲁泰化工          # 客户名（会出现在报告标题）
industry: 化工与原材料
report_title: 鲁泰化工 · 化工与原材料周度情报   # 可选，覆盖默认标题
summary: >
  主营丙烯腈、苯酐、液碱，成本受原油与煤价影响，客户集中在华东。
  痛点：原料波动、环保限产、出口关税。

# 关键词：用于打分加分
keywords: [丙烯腈, 苯酐, 液碱, 磷酸, 合成橡胶, 环己酮, 开工率, 装置检修]

# 行业锚点：判断"这条新闻是否属于本行业"的硬证据词
# 关键：不要放"价格""出口""关税"这类任何行业都有的通用词
industry_anchors: [丙烯腈, 苯酐, 液碱, 磷酸, 合成橡胶, 环己酮, 己内酰胺]

# 排除词：命中即大幅降分（避免跨行业污染）
exclude_keywords: [钢材, 螺纹钢, H型钢, 纺织, 半导体]

competitors:
  - name: 某竞争对手
    url: https://example.com/news
    note: 同区域同品类

regions: [中国, 华东]
score_threshold: 3            # 低于此分丢弃；不要为了凑数下调

# 数据源开关：覆盖 sources.yaml 的默认值
source_overrides:
  smm-metal: false
  mysteel: false
  chem-oilchem: true

# 白名单：只允许这些源（留空=全部可用）
source_whitelist: [chem-oilchem, chem-chemall, ndrc-news, ftchinese]

# 是否接受"宏观外贸/价格数据"类通用新闻（默认 false）
accept_generic_macro: true
```

### 配置要点

- **`industry_anchors` 是防污染的命门**。写具体品种/环节词，不要写通用商业词。否则钢材新闻会进化工报告。
- **`score_threshold` 不要为了凑数量下调**。报告条目少，说明该周确实没有行业新闻，这比塞入无关内容更诚实。
- **`accept_generic_macro`** 仅在客户确实关心宏观外贸数据时打开，且系统会额外校验是否含宏观数据词。

校验配置是否被正确解析：

```bash
industry-weekly clients
```

---

## 八、数据源指南

数据源定义在 `config/sources.yaml`。当前 20 个源，默认启用 7 个。

### 7.1 源类型

```yaml
- id: chem-oilchem
  name: 隆众资讯 OilChem · 化工
  kind: html                    # html | rss
  url: "https://www.oilchem.net/"
  selector: "body"              # CSS 选择器，需命中正文区域
  url_pattern: "oilchem.net/26-" # 只保留 href 含该子串的链接，过滤导航/广告
  category_hint: market         # raw_material | policy | market | competitor
  region: CN
  lang: zh
  enabled: false                # 默认关闭，由客户 source_overrides 打开
  max_items: 12
  assume_recent: true           # 列表页无日期时按"近期"处理
  note: "化工垂直媒体，URL 内含日期"
```

### 7.2 新增数据源检查清单

1. **能不能访问**：`curl -I <url>` 看状态码；JS Cookie 反爬页（返回几百字节 HTML）要放弃
2. **列表页是否静态**：`curl` 拿到的 HTML 里能否直接看到标题？若是 SPA 空壳，`kind: html` 采不到
3. **robots.txt 是否允许**：不允的源直接放弃，不绕过
4. **`url_pattern` 是否准确**：先 `curl | grep -o 'href="[^"]*"' | sort -u` 观察真实链接形态
5. **是否有日期**：有则 `assume_recent: false`；无则设 true，报告会标注「推定」
6. **`selector` 是否命中**：别用 `body` 兜底太久，尽量定位到列表容器

### 7.3 已停用的源及原因

| 源 | 原因 |
|---|---|
| `chem-100ppi` | JS Cookie 反爬（HW_CHECK），返回 681 字节空壳，正常应 40KB |
| `stats-gov-cn` | 偶发 HTTP 502，系统记为 `error` 但不中断其他源（降级已实测） |
| `tourism-pinchain` / `tourism-traveldaily` | 正文为 SPA 渲染，需 Playwright；列表页可采 |

---

## 九、合规说明

本项目的采集行为受以下硬性约束，**不可通过配置绕过**：

- 只采集**公开可访问**的网页列表页与公开 RSS
- 严格遵守 `robots.txt`（404 视为允许，有 `Disallow` 则跳过该源）
- **每域名请求间隔硬下限 3 秒**（`DomainThrottle` 用 `threading.Lock` + `monotonic` 实现）
- **不绕过**任何登录、付费墙、验证码、反爬机制
- **不采集**个人隐私信息（姓名、手机号、身份证、住址等）
- 报告只写**摘要 + 原文链接**，不整段转载原文
- 每条信息标注来源与抓取时间

> 使用者需自行确认所采集站点在其所在司法辖区的使用条款。本项目提供技术工具，不构成法律意见。

---

## 十、测试

```bash
# 全量
pytest

# 带覆盖率
pytest --cov=industry_weekly

# 代码规范
ruff check src tests
ruff format --check src tests
```

**当前状态**：193 项测试全部通过，`ruff check` 无告警。

测试覆盖的关键行为（重点不是覆盖率数字，而是"这些行为不能被偷偷改坏"）：

| 测试文件 | 项数 | 守护的关键行为 |
|---|---|---|
| `test_collector.py` | 31 | 日期三态、相对日期换算、SEO 堆砌识别、列表页过滤 |
| `test_config.py` | 30 | 配置解析、覆盖优先级、客户定位 |
| `test_scorer.py` | 25 | 打分、行业锚点、泛词黑名单、三段式断言 |
| `test_qa.py` | 17 | 数字一致性、重合度、模板页判定 |
| `test_renderer.py` | 20 | 9 段顺序、事实/推测/建议分列、跨段去重 |
| `test_industry_anchor.py` | 16 | 跨行业污染拦截、标题锚点打分、宏观数据范围 |
| `test_examples_sanitized.py` | 14 | 样例不得含本机绝对路径 / venv 位置（回归：files 字段泄露 `E:\dev\...`） |
| `test_dedup.py` | 12 | 相似标题合并、保留最长摘要 |
| `test_mailer.py` | 11 | 邮件草稿、List-Unsubscribe、双开关拦截 |
| `test_cost.py` | 10 | CSV 幂等 upsert、字段完整性 |
| `test_pipeline.py` | 7 | 数据源字段装配完整（回归：override 丢字段导致源全空） |

---

## 十一、已知问题

| 问题 | 影响 | 当前状态 |
|---|---|---|
| Windows 计划任务自动安装被安全策略拦截 | 无法一键注册定时任务 | **BLOCKED**，脚本保留，提供 3 种手动方案（见 `docs/SCHEDULING.md`） |
| 纺织行业本周 0 条 | 垂直源 tex-asia / ctei / chinayarn / 168tex 均 HTTP 000 不可达 | 客观数据源限制，非代码缺陷；**不通过降阈值凑数** |
| SPA 站点正文需 Playwright | 未装浏览器时 QA 判「需人工复核」 | 已支持降级；`PLAYWRIGHT_BROWSERS_PATH` 可指向非 C 盘 |
| PDF 依赖 Playwright Chromium | 缺内核时无 PDF | 可用 `playwright install chromium` 修复 |
| 未接入付费数据源 | 部分行业深度不足 | 商业化阶段接入 |

完整清单见 `docs/KNOWN_ISSUES.md`。

---

## 十二、商业化说明

这个仓库是**工具本体**，可直接自用。商业化的三条路径：

1. **免费引流**：用 9 个行业的公开样例报告做内容获客，引导到定制服务
2. **付费定制**：按客户配置行业锚点、数据源、报告品牌（Logo/配色/联系方式），按月交付
3. **私有部署**：客户内网部署 + 自有数据源接入

详见 `commercial/` 目录。许可为 MIT，允许商用；但请自行承担采集合规责任。

---

## 十三、许可证

[MIT](LICENSE) © 2026

第三方依赖说明见 `docs/THIRD_PARTY.md`。

---

## 十四、致谢与声明

- 所有 `config/clients/demo-*.yaml` 中的客户均为**虚构演示**，不对应任何真实企业
- `examples/` 中的样例为**脱敏**产物
- 报告中的判断分「事实 / 推测 / 建议」三类，使用者应自行复核后再对外使用
