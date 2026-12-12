# 架构说明

## 一、总览

系统是一条**单向流水线**：配置 → 采集 → 去重 → 打分 → 信号推导 → 渲染 → QA → 成本记账。

```
┌──────────────────────────────────────────────────────────────────────┐
│                            配置层                                     │
│  config/clients/*.yaml    config/sources.yaml    branding/config.env   │
│  .env (LLM / 路径 / SMTP)                                             │
└──────────────────────────────┬───────────────────────────────────────┘
                               │  load_client() / load_sources()
                               ▼
┌──────────────────────────────────────────────────────────────────────┐
│  pipeline.select_sources()                                           │
│  白名单过滤 + source_overrides 覆盖 enabled                          │
│  ⚠ 必须用 dataclasses.replace，否则新增字段会静默丢失               │
└──────────────────────────────┬───────────────────────────────────────┘
                               ▼
┌──────────────────────────────────────────────────────────────────────┐
│                          Collector 采集                              │
│  ┌─────────────┐   ┌──────────────────┐   ┌──────────────────┐      │
│  │ robots 校验 │──▶│ DomainThrottle   │──▶│ RSS / HTML 解析  │      │
│  │ (每域名)    │   │ 硬下限 3 秒      │   │ + 日期三态判定   │      │
│  └─────────────┘   └──────────────────┘   └──────────────────┘      │
│  单源失败 → 记 error，不中断整体；source_health 汇总                 │
└──────────────────────────────┬───────────────────────────────────────┘
                               ▼
┌──────────────────────────────────────────────────────────────────────┐
│  dedup.deduplicate()   标题相似度合并（rapidfuzz token_set_ratio）   │
└──────────────────────────────┬───────────────────────────────────────┘
                               ▼
┌──────────────────────────────────────────────────────────────────────┐
│  collector.enrich_snippets()   缺摘要的条目回抓 meta description     │
│  → item.evidence = extract_evidence(desc)   （优先取含数字的句子）   │
└──────────────────────────────┬───────────────────────────────────────┘
                               ▼
┌──────────────────────────────────────────────────────────────────────┐
│                          Scorer 打分                                 │
│  规则模式（默认）：                                                  │
│    关键词命中 + 行业锚点校验 + 泛词黑名单 + 竞品名 + 排除词          │
│  行业归属双例外：                                                    │
│    body_exception  正文命中 ≥2 个锚点                                │
│    macro_exception accept_generic_macro 且含宏观数据词               │
│  未过归属校验 → score 压到 1（必被阈值淘汰）                         │
│                                                                       │
│  LLM 模式（可选）：                                                  │
│    /chat/completions + response_format=json_object                   │
│    400 时降级去掉 response_format 重试                               │
│    输出强制三段式：fact / inference / recommendation                 │
└──────────────────────────────┬───────────────────────────────────────┘
                               ▼
┌──────────────────────────────────────────────────────────────────────┐
│  scorer.derive_signals()  从保留条目推导三类信号                     │
│    → opportunities（含 basis 依据）                                  │
│    → risks（severity 分级）                                          │
│    → watch_next                                                      │
│  全部标注 assertion=inference / recommendation，不冒充事实           │
└──────────────────────────────┬───────────────────────────────────────┘
                               ▼
┌──────────────────────────────────────────────────────────────────────┐
│  renderer   Jinja2 StrictUndefined                                    │
│  ┌──────────────┐ ┌──────────────┐ ┌──────────────┐ ┌────────────┐  │
│  │ Markdown     │ │ HTML(邮件)   │ │ 社交版       │ │ PDF        │  │
│  │ 9 段结构     │ │ 9 段+样式    │ │ 一句话总结   │ │ Playwright │  │
│  └──────────────┘ └──────────────┘ └──────────────┘ └────────────┘  │
│  品牌覆盖：COMPANY_NAME / PRIMARY_COLOR / 联系方式                  │
└──────────────────────────────┬───────────────────────────────────────┘
                               ▼
┌──────────────────────────────────────────────────────────────────────┐
│  QA 抽样核实                                                         │
│  Playwright 渲染 → 失败降级 httpx+bs4                                │
│  数字一致性 + 摘要重合度 + 模板页判定                                │
│  输出 qa.md：通过率 / 低置信清单 / 处理建议                          │
└──────────────────────────────┬───────────────────────────────────────┘
                               ▼
┌──────────────────────────────────────────────────────────────────────┐
│  产物与记账                                                          │
│  reports/<week>/<client>/                                             │
│    weekly-<client>-<date>.md / .html / -social.md / .pdf / .eml      │
│    run.json（stats / source_health / counts / llm 信息）             │
│    qa.md                                                             │
│  reports/cost.csv  幂等 upsert                                       │
└──────────────────────────────────────────────────────────────────────┘
```

## 二、模块职责

| 模块 | 行数 | 职责 | 依赖方向 |
|---|---|---|---|
| `cli.py` | 283 | 命令行解析、子命令分发、`--client all` 串行编排 | 只依赖 pipeline |
| `pipeline.py` | 441 | 主流程编排、产物落盘、manifest 生成 | 依赖全部业务模块 |
| `collector.py` | 409 | RSS/HTML 采集、日期三态、evidence 提取、摘要补抓 | models, net |
| `scorer.py` | 811 | 打分、归属校验、三段式断言、信号推导 | models, config |
| `renderer.py` | 233 | 模板渲染、品牌覆盖、产物路径 | models, paths |
| `qa.py` | 365 | 原文回抓、一致性核验、QA 报告 | models, net |
| `models.py` | 208 | 数据结构与派生属性 | 无业务依赖（最底层） |
| `net.py` | 132 | HTTP 客户端、限速、robots、UA | 无 |
| `dedup.py` | 117 | 标题去重 | models |
| `cost.py` | 113 | 成本 CSV upsert | paths |
| `config.py` | 292 | 配置解析与校验 | 无 |
| `mailer.py` | 125 | 邮件草稿与发送 | config, paths |
| `paths.py` | 77 | 路径约定 | 无 |
| `weeks.py` | 65 | ISO 周计算与周期标签 | 无 |
| `collect_meta.py` | 63 | 采集元信息 | 无 |

**依赖分层原则**：`models` 和 `net` 是最底层，不允许反向依赖业务模块。`cli` 是唯一入口，业务模块不感知命令行。

## 三、关键数据结构

### 3.1 `NewsItem`（新闻条目）

```python
@dataclass
class NewsItem:
    title: str
    url: str
    source_id: str
    source_name: str
    published: datetime | None
    date_status: str          # exact | assumed | unknown
    snippet: str = ""
    evidence: str = ""        # 可核验的事实引用句
    impact_observed: str = "" # 事实：原文观察到的变化
    impact_inference: str = ""# 推测：可能的影响
    impact_action: str = ""   # 建议：建议的动作
    category: str = "market"
    score: int = 0
    ...
```

派生属性 `published_str` / `date_note` / `is_date_trusted()` 把日期可信度**编码进展示层**，避免调用方忘判。

### 3.2 `Signal`（机会/风险/关注点）

```python
@dataclass
class Signal:
    text: str                              # 结论
    basis: str = ""                        # 依据（哪条新闻/哪个统计）
    assertion: str = ASSERTION_INFERENCE   # inference | recommendation
    severity: str = "medium"
```

`basis` 字段的存在是为了让「结论可回溯」——不能只有一句判断。

### 3.3 `ReportBundle`（报告上下文）

聚合条目 + 三类信号 + 统计 + 分段视图方法：

```python
bundle.core_items(limit=5)        # 核心动态
bundle.raw_material_items()       # 原材料及成本
bundle.policy_market_items()      # 政策与市场
bundle.untrusted_date_items()     # 日期不可信条目（单独提示）
```

分段逻辑放在模型层，模板只负责展示，避免模板里写业务判断。

## 四、三个"不可退让"的设计决策

### 4.1 日期宁可缺失，不可虚构

拿到 `published=None` 时不填 `datetime.now()`。三态标记让读者一眼看出可信度。`assume_recent` 是**显式配置开关**，不是默认行为，且展示为「推定近期」。

为什么重要：行业周报的核心价值是「本周发生了什么」。把旧闻标成本周，等于产品自杀。

### 4.2 行业归属必须硬校验

`GENERIC_ANCHOR_BLACKLIST` 收录「价格、涨价、出口、关税、汇率、开工率、装置检修、原油、煤炭、运价」等通用商业词，**这些词不能作为行业归属证据**。

历史事故：化工报告里全是 H 型钢、螺纹钢。根因是把「价格」「开工率」当成了化工锚点，而钢材新闻必然含这些词。

修复后规则：
- 若 `industry_anchors` 显式声明，则**不混入** `keywords`
- 通用词命中不计为锚点
- 正文命中 ≥2 个锚点才允许例外放行

回归测试：`test_steel_news_rejected_for_chemical`。

### 4.3 规则模式必须自我声明

`mode_label` 在无 LLM 时渲染为：

> 规则模式（未调用大模型：关键词匹配 + 原文句提取）

不允许写成「AI 深度分析」。趋势段的措辞也降级为「仅作分布描述，未包含因果判断」。

理由：付费客户买的是判断质量。用规则跑的结果冒充大模型分析，是欺骗，也是一次性生意。

## 五、错误处理策略

| 场景 | 行为 |
|---|---|
| 单个数据源 HTTP 失败 | 记 `error: ...`，继续其他源，`source_health.failed += 1` |
| robots 禁止 | 跳过该源，记 `robots_blocked` |
| 列表页无条目 | 记 `ok-empty`（区别于 error，这是"正常但没内容"） |
| 选择器未命中 | 抛异常 → 记 `error`，提示选择器需更新 |
| LLM 返回 400 | 去掉 `response_format` 重试一次 |
| LLM 完全不可用 | 降级规则模式，报告中声明 |
| PDF 渲染失败 | Chromium → WeasyPrint → 跳过，产物列表标「未生成」+ 原因 |
| QA 正文抓不全 | 判「需人工复核」，不判通过 |

**核心原则**：任何单点失败都不允许导致整体静默失败。失败必须出现在 `result.errors` 和最终输出的「警告/错误」区。

## 六、扩展点

| 想加什么 | 改哪里 |
|---|---|
| 新行业 | 新增 `config/clients/<id>.yaml`，无需改代码 |
| 新数据源 | 新增 `config/sources.yaml` 条目 |
| 新产物格式 | 加 `templates/` 模板 + `renderer.py` 增加渲染分支 |
| 新打分维度 | `scorer.py` 的 `rule_score()` / `llm_score()` |
| 新 QA 检查 | `qa.py` 的 `verify()` 增加检查项与 notes |
| 换 LLM 供应商 | 只改 `.env` 的 `LLM_BASE_URL`（OpenAI 兼容即可） |
