# 客户配置指南

一个客户 = 一个 YAML 文件 = 一套独立的行业判断规则。**不需要改代码。**

## 一、最小可用配置

```yaml
# config/clients/acme.yaml
name: ACME 机械
industry: 通用机械

keywords: [机床, 注塑机, 减速机, 轴承]
industry_anchors: [机床, 注塑机, 减速机, 轴承, 数控]
competitors:
  - name: 某竞品
score_threshold: 3
```

跑起来：

```bash
industry-weekly run --client acme
```

## 二、字段速查

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | str | ✅ | 客户名，出现在报告标题与页眉 |
| `industry` | str | 建议 | 行业描述 |
| `report_title` | str | 否 | 覆盖默认标题「{name} · 行业舆情与竞品周报」 |
| `summary` | str | 建议 | 客户业务背景与痛点，喂给 LLM 做相关性判断 |
| `keywords` | list | ✅ | 打分加分词 |
| `industry_anchors` | list | **强烈建议** | 行业归属硬证据词 |
| `exclude_keywords` | list | 建议 | 命中即降分（防跨行业污染） |
| `competitors` | list | 否 | `{name, url, note}` |
| `regions` | list | 否 | 地域限定 |
| `language` | str | 否 | `zh` / `en` |
| `score_threshold` | int | 是 | 保留阈值（0-5） |
| `source_overrides` | map | 否 | `{source_id: enabled}` |
| `source_whitelist` | list | 否 | 只允许这些源；空=全部 |
| `accept_generic_macro` | bool | 否 | 是否接受宏观外贸/价格数据，默认 false |

## 三、最关键的两个字段

### 3.1 `industry_anchors`（防污染命门）

**作用**：判断「这条新闻是否属于本行业」。未通过校验的条目会被压到 1 分，必被阈值淘汰。

**规则**：
- 显式声明 `industry_anchors` 后，系统**不会**再把 `keywords` 混入锚点
- 通用商业词（价格、涨价、出口、关税、汇率、开工率、装置检修、原油、煤炭、运价）**不计为锚点**
- 正文命中 ≥2 个锚点时允许例外放行

**写法对比**：

```yaml
# ❌ 错：这些词任何行业都有，等于没有校验
industry_anchors: [价格, 出口, 市场, 行业, 成本]

# ✅ 对：写具体品种、环节、专有名词
industry_anchors: [丙烯腈, 苯酐, 液碱, 磷酸, 合成橡胶, 环己酮, 己内酰胺]
```

**真实事故记录**：化工客户曾收到全是「H型钢、螺纹钢、钢材价格指数」的报告。根因是锚点里写了「价格」「开工率」，而钢材新闻必然含这些词。修复后该客户从 4 条钢材误收 → 0 条，补化工垂直源后稳定 7 条化工内容。

回归测试：`tests/test_industry_anchor.py::test_steel_news_rejected_for_chemical`

### 3.2 `score_threshold`（不要为了凑数下调）

打分是 0-5 分：

| 分数 | 含义 |
|---|---|
| 5 | 强相关：命中多个锚点 + 关键指标 + 竞品 |
| 4 | 相关：命中 2 个以上锚点 |
| 3 | 弱相关：命中 1 个锚点 + 关键词 |
| 1-2 | 边缘：只命中通用词或排除词 |
| 0 | 不相关 |

`score_threshold: 3` 是默认合理值。

**如果某周只有 0-1 条，那通常就是客观事实**——该行业本周确实没有值得报的新闻。把它降到 1 只会让报告塞满噪音。空报告模板里会明确写「为什么是空的」，并提醒**不应通过下调阈值来凑数**。

## 四、数据源控制

### 4.1 覆盖单个源

```yaml
source_overrides:
  smm-metal: false        # 关掉（钢铁行情，机械客户不需要）
  mysteel: false
  chem-oilchem: true      # 打开（默认关闭的垂直源）
```

### 4.2 白名单（更严格）

```yaml
source_whitelist:
  - chem-oilchem
  - chem-chemall
  - ndrc-news
  - ftchinese
```

白名单为空 = 所有源都可用。**白名单优先级高于 overrides**（不在白名单内的源直接被排除，overrides 不再生效）。

### 4.3 为什么必须按客户隔离

不同行业共用数据源会产生污染：

- 钢铁行情源对机械/化工客户是噪音
- 消费品 RSS 对 B2B 客户完全无关
- 一个客户的报告里出现另一个客户的行业内容 = 数据污染

`source_whitelist` + `industry_anchors` + `exclude_keywords` 三层过滤共同隔离。

## 五、品牌定制

编辑 `branding/config.env`（全局）或为客户单独准备品牌文件：

```dotenv
COMPANY_NAME=ACME 机械
TAGLINE=装备制造 · 每周情报
LOGO_PATH=acme-logo.png
PRIMARY_COLOR=#1B4D3E
ACCENT_COLOR=#E8A33D
CONTACT_EMAIL=intel@acme.example
FOOTER_NOTE=本报告来自公开渠道，仅供 ACME 内部参考。
```

> 每个客户单独品牌时，建议在部署侧用不同工作目录或环境变量切换，避免串号。

## 六、完整构建一个新客户的流程

以「化工」为例的真实步骤：

### 步骤 1：确认行业边界

```
主营：丙烯腈、苯酐、液碱
上游：原油、煤、丙烯
下游：ABS、涂料、医药中间体
痛点：原料波动、环保限产、出口关税
```

### 步骤 2：找数据源

```bash
# 试试垂直媒体能不能直连
curl -I https://www.oilchem.net/
curl -s https://www.oilchem.net/ | grep -o 'href="[^"]*"' | head -30
```

判断标准见 `docs/SOURCES.md`。

### 步骤 3：写配置

```yaml
name: 山东鲁泰化工（虚构演示）
industry: 化工与原材料
report_title: 鲁泰化工 · 化工与原材料周度情报

summary: >
  主营丙烯腈、苯酐、液碱，成本受原油与煤价影响，客户集中在华东。
  痛点：原料波动、环保限产、出口关税。

keywords: [丙烯腈, 苯酐, 液碱, 磷酸, 合成橡胶, 环己酮, 开工率, 装置检修, 原油, 煤价]
industry_anchors: [丙烯腈, 苯酐, 液碱, 磷酸, 合成橡胶, 环己酮, 己内酰胺, 双酚A, 环氧丙烷]
exclude_keywords: [钢材, 螺纹钢, H型钢, 纺织, 半导体]
competitors:
  - name: 某同业化工
    note: 同区域丙烯腈产能
regions: [中国, 华东]
score_threshold: 3
accept_generic_macro: true
source_overrides:
  smm-metal: false
  mysteel: false
  chem-oilchem: true
  chem-chemall: true
source_whitelist: [chem-oilchem, chem-chemall, ndrc-news, ftchinese, chinanews-finance]
```

### 步骤 4：验证配置解析

```bash
industry-weekly clients
```

### 步骤 5：干跑（不生成产物，只看采集与打分）

```bash
industry-weekly run --client lushitai-chem --dry-run
```

看输出中的：

```
采集完成：48 条原始条目，12 次 HTTP 请求，0 个源失败
去重完成：保留 41 条，剔除 7 条重复
打分完成（rule 模式）：保留 7 条，低于 3 分剔除 34 条
```

### 步骤 6：检查保留条目的质量

这一步最关键。打开报告看**保留的 7 条是不是真的属于化工**。如果出现钢材/纺织/半导体，回头改 `industry_anchors` 和 `exclude_keywords`。

### 步骤 7：正式跑 + 看 QA

```bash
industry-weekly run --client lushitai-chem
cat reports/<week>/lushitai-chem/qa.md
```

QA 通过率低不一定是代码问题：

- 「正文疑似模板页」→ 该站反爬或 SPA，需 Playwright
- 「数字不一致」→ 摘要里的数字原文没有，**这是真问题，必须查**

### 步骤 8：加到 all 批量跑

`--client all` 会按文件名顺序串行执行 `config/clients/` 下所有配置，单个失败不中断。

**不要在没有逐个验证前就声称"支持了 N 个行业"。**配置能被解析 ≠ 该行业能产出有效报告。

## 七、验收标准

一个行业算「真的支持了」，需要同时满足：

- [ ] 配置能被 `industry-weekly clients` 正确解析
- [ ] `--dry-run` 能采到 > 0 条原始条目（说明数据源可用）
- [ ] 保留条目 ≥ 1 条，且**逐条人工确认属于该行业**
- [ ] 报告 9 段结构完整，无 `Undefined` 渲染错误
- [ ] 无跨行业污染（化工报告里没有钢材，文旅报告里没有半导体）
- [ ] QA 报告能说清哪些条目需人工复核，且原因合理
- [ ] `reports/cost.csv` 记录了本次运行的采集数/保留数/耗时

未满足的项应如实记录在 `docs/rsi/` 的迭代日志里，而不是靠调低阈值让它"看起来通过"。
