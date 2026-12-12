# RSI 迭代日志

**RSI = Recursive Self-Improvement（递归自我改进）**

每一轮遵循固定闭环：

```
真实运行 → 发现问题 → 分析根因 → 修复 → 增加回归测试 → 重跑 → 对比 → 记录证据
```

## 铁律

1. **不得为提高测试通过率而降低验收标准**
2. **不得用虚假数据掩盖问题**（如为凑条数下调阈值）
3. **每条修复必须有回归测试固定**，否则视为未修复
4. **每条记录必须可复现**：写清命令、期望、实际
5. **失败也要记录**：未解决的问题留在「未解决」区，不删除

---

## 迭代索引

| 轮次 | 主题 | 结果 | 关键产出 |
|---|---|---|---|
| RSI-001 | 环境与选盘 | ✅ 完成 | E 盘（109.4GB 空闲） |
| RSI-002 | 数据源可达性实测 | ✅ 完成 | 15 源逐条 curl 验证 |
| RSI-003 | 路径解析错误 | ✅ 修复 | `run.ps1` / `install.ps1` 3 处 |
| RSI-004 | PowerShell 中文乱码 | ✅ 修复 | 4 个 `.ps1` 转 UTF-8 BOM |
| RSI-005 | 计划任务被安全策略拦截 | ⛔ BLOCKED | 3 种手动方案 |
| RSI-006 | `--client all` 不支持 | ✅ 修复 | 串行 + 失败不中断 |
| RSI-007 | 规则集导致的 lint 误报 | ✅ 修复 | `RUF100` |
| RSI-008 | 报告段落结构过期断言 | ✅ 修复（并加强） | 9 段顺序断言 |
| RSI-009 | 出口新闻跨行业污染 | ✅ 修复 | `accept_generic_macro` |
| RSI-010 | **化工报告全是钢材** | ✅ 修复 | 泛词黑名单 + 显式锚点 |
| RSI-011 | 假定日期无法区分 | ✅ 修复 | 「推定近期」展示 |
| RSI-012 | 化工垂直源反爬 | ✅ 规避 | 停用 100ppi，改用 chemall/oilchem |
| RSI-013 | 化工锚点缺品种词 | ✅ 修复 | 11 → 27 个品种词 |
| RSI-014 | C 盘增长 856MB | ✅ 归因 + 清理 | 审计脚本 + 环境变量固化 |
| RSI-015 | **所有列表页源 0 条** | ✅ 修复 | `dataclasses.replace` |
| RSI-016 | 文旅 0 条 | ✅ 修复（RSI-015 连带） | 0 → 5 条 |
| RSI-017 | PDF / SPA 正文不可用 | ✅ 修复 | Chromium 装到 E 盘 |
| RSI-018 | 同一篇条目重复出现在两段 | ✅ 修复 | 分段互斥 + `has_category` |
| RSI-019 | 锚点与关键词口径不一致 | ✅ 修复 | `body_exception` ≥1 锚点 + ≥2 关键词 |
| RSI-020 | 行业锚点不参与打分 | ✅ 修复 | 标题命中锚点即达标 |
| RSI-021 | SEO 模板被当摘要 | ✅ 修复 | `is_keyword_stuffing` + 相关性兜底 |
| RSI-022 | 摘要补抓预算不足 | ✅ 修复 | 28 条 + 锚点优先 |

RSI-018 ~ RSI-022 的完整记录见 [`2026-12-12-quality-pass.md`](./2026-12-12-quality-pass.md)。

---

## RSI-010：化工报告全是钢材（最严重的一次）

### 问题

化工客户（`demo-chemical`）的报告里，保留的 4 条全是：

```
2026年12月11日济源钢铁产品现款价格表（品种钢类）
Mysteel数据：全国H型钢钢厂周生产情况调查统计（20261211）
2026年12月10日国内成品油价格不作调整
Mysteel日报：钢材价格指数跌6.11元/吨（20261210）
```

一条化工内容都没有。

### 根因分析

三步定位：

**第一步**：看打分。为什么钢材新闻能过 `score_threshold: 3`？

```python
# 原 scorer.rule_score() 的行业归属校验
if not anchors:                      # 正文没命中任何行业锚点
    score = min(score, 1)            # 压到 1 分
```

问题在于 `anchors` 是怎么算的——`_industry_anchors()` 把 `keywords` **混入**了锚点列表。而化工客户的 `keywords` 里有：

```yaml
keywords: [价格, 出口, 开工率, 装置检修, ...]
```

钢材新闻 100% 含「价格」「开工率」，于是被判定为「命中行业锚点」。

**第二步**：验证假设。

```bash
grep -c "价格" <钢材新闻标题/摘要>   # 命中
```

确认「价格」在 `GENERIC_ANCHOR_BLACKLIST` 里吗？不在。黑名单当时只有十来个行业词。

**第三步**：确认这不是单客户问题。所有客户的 `keywords` 都含通用商业词 → **全部有污染风险**。

### 修复

三层：

**① 泛词黑名单扩容**（`scorer.py`）

```python
GENERIC_ANCHOR_BLACKLIST = {
    # 原有行业泛词
    "行业", "市场", "企业", "公司", "产业", "经济", "发展", "趋势",
    # 新增：通用商业/价格/贸易词
    "价格", "涨价", "跌价", "报价", "出口", "进口", "关税", "汇率",
    "开工率", "产能", "产量", "库存", "装置检修", "检修",
    "原油", "煤炭", "天然气", "运价", "运费", "物流",
    "订单", "需求", "供给", "成本", "利润",
}
```

**② 显式锚点不混入 keywords**（`_industry_anchors()`）

```python
def _industry_anchors(client):
    if client.industry_anchors:
        # 显式声明时，只用声明值 + 竞品名
        return set(client.industry_anchors) | {c["name"] for c in client.competitors}
    # 未声明时才回退到 keywords（并剔除泛词）
    return {k for k in client.keywords if k not in GENERIC_ANCHOR_BLACKLIST}
```

**③ 双例外放行**（避免矫枉过正）

```python
if not anchors:
    body_exception = len(body_anchors) >= 2 and bool(hits)   # 正文 ≥2 锚点
    macro_exception = client.accept_generic_macro and bool(_macro_hits(item))
    if not (body_exception or macro_exception):
        score = min(score, 1)
```

### 回归测试

`tests/test_industry_anchor.py`：

```python
def test_steel_news_rejected_for_chemical(chemical_client):
    """钢材新闻不得进入化工报告。"""
    item = NewsItem(
        title="Mysteel日报：钢材价格指数跌6.11元/吨",
        snippet="全国H型钢钢厂周生产情况调查统计，开工率下降，价格承压。",
        ...
    )
    assert rule_score(item, chemical_client) <= 2   # 必被阈值 3 淘汰
```

### 修复前后对比

| 指标 | 修复前 | 修复后 |
|---|---|---|
| 钢材误收条数 | 4 | **0** |
| 化工条目 | 0 | 7 |

修复后报告条目实测：

```
丙烯腈市场弱势下行
苯酐行情平淡运行
液碱价格局部上调
磷酸市场观望整理
合成橡胶丁苯橡胶价格上调
环己酮市场重心走低
```

全部是化工品种，无钢材。

### 教训

> **「关键词」和「行业锚点」是两个不同的东西。**
> 关键词是「这个词出现说明相关」，锚点是「这个词出现说明属于本行业」。
> 「价格」满足前者，完全不满足后者。把两者混用是设计缺陷，不是配置问题。

---

## RSI-015：所有列表页数据源 0 条（最隐蔽的一次）

### 问题

文旅客户补了 2 个垂直源（品橙旅游、环球旅讯）后，跑出来还是 0 条。

```json
{"id": "tourism-pinchain",     "count": 0, "status": "ok-empty"}
{"id": "tourism-traveldaily",  "count": 0, "status": "ok-empty"}
```

`ok-empty` 意味着**请求成功**，所以不报错。极隐蔽。

### 定位过程

**第一步**：怀疑源本身。直接 curl 两个站：

```bash
curl -s https://www.pinchain.com/ | wc -c        # 30656
curl -s https://www.traveldaily.cn/ | wc -c      # 237052
# 都含大量 /article/ 链接、正常标题
```

**结论**：源没问题，问题在采集器。

**第二步**：直接调 `_collect_html`：

```python
items = collector._collect_html(source, since)
# tourism-pinchain: 10 条
# tourism-traveldaily: 10 条
```

**结论**：采集器单独跑能拿到 10 条！问题在 pipeline 装配层。

**第三步**：对比配置对象。

```bash
# 直接从 sources.yaml 读
tourism-pinchain enabled=False assume=True pat='/article/'

# 经 pipeline.select_sources() 后
tourism-pinchain enabled=True assume=False pat=''      # ← 字段没了
```

**找到根因**：

```python
# pipeline.py 原代码
sources.append(
    Source(
        id=src.id, name=src.name, kind=src.kind, url=src.url,
        category_hint=src.category_hint, region=src.region, lang=src.lang,
        enabled=enabled, frequency_days=src.frequency_days,
        selector=src.selector, title_selector=src.title_selector,
        max_items=src.max_items, note=src.note,
    )
)
```

**手工逐字段重建 `Source`，漏了 `url_pattern` 和 `assume_recent`。**

丢失 `assume_recent=False`（默认值）后，逻辑变成：

```python
if published is None and source.assume_recent:   # False，不进
    date_status = DATE_ASSUMED
if published is None and date_status == DATE_UNKNOWN:
    continue                                      # ← 无日期条目全被跳过
```

这两个站的列表页**没有日期**，所以 78 条候选全部在最后一步被丢弃 → 0 条。

**影响面**：不是文旅一个客户，是**所有 `kind: html` 且列表页无日期的源**，对所有客户都失效。

### 修复

```python
# 用 replace 而非逐字段重建
sources.append(replace(src, enabled=enabled))
```

并把这段抽成可测的纯函数 `select_sources(all_sources, client)`。

### 回归测试

`tests/test_pipeline.py`（7 项），核心那条：

```python
def test_override_enables_but_keeps_all_fields():
    """override 打开 enabled 时必须保留 url_pattern / assume_recent 等字段。"""
    client = ClientConfig(client_id="c", name="c",
                          source_overrides={"tourism-pinchain": True})
    got = select_sources([FULL], client)[0]

    assert got.enabled is True
    assert got.url_pattern == "/article/"     # ← 事故核心
    assert got.assume_recent is True          # ← 事故核心
    assert got.selector == "body"
```

### 修复前后对比（文旅客户实测）

| 指标 | 修复前 | 修复后 |
|---|---|---|
| 采集条数 | 37 | **57** |
| 去重后 | 36 | 55 |
| 保留条数 | **0** | **5** |
| 主要来源 | 仅发改委 | 发改委 + 品橙 + 环球旅讯 |

### 教训

> **手工列举字段的"对象重建"是 bug 温床。**
> 每次 `Source` 加字段，所有手工重建点都要同步改，忘一个就是静默失效。
> 正确做法：`dataclasses.replace()`，或用 `**asdict()`，或干脆把 `enabled` 做成可变字段。

> **`ok-empty` 比 `error` 更危险。**
> `error` 会进 `result.errors` 并被看到；`ok-empty` 安静地返回 0 条。
> 后续应对 `ok-empty` 也输出告警提示，而不是只统计。

---

## RSI-016：文旅 0 条 → 5 条后的 QA 问题

### 问题

修复 RSI-015 后文旅有 5 条了，但 QA 抽样 5 条、通过 0 条。

### 是不是 QA 太严（假阴性）？

看 `qa.md` 的明细：

```
### 1. 年终特辑 | 2026年旅游资产证券化盘点
- **抓取方式**：httpx+bs4　**HTTP**：200　**正文长度**：1 字
- **摘要-原文重合度**：0%
**问题**：正文疑似模板页（1 字，以版权/扫码等模板文本为主），无法核实

### 2. 环球旅讯李超：旅游业下一道护城河，在AI背后
- **正文长度**：47 字
**原文正文节选**：相关文章 评论 ( 0 ) 登录后可以发表评论...
```

### 验证：是页面问题，不是 QA 问题

直接看详情页静态 HTML：

```python
body text len: 1      # pinchain
body text len: 660    # traveldaily（只有 footer/nav）
article tag: False
```

**结论**：两个站都是 SPA，正文由 JS 注入。QA 判「需人工复核」是**真阳性**，完全正确。

### 处理

1. **不改 QA 判定逻辑**（它是对的）
2. 安装 Chromium 到 E 盘：

```bash
PLAYWRIGHT_BROWSERS_PATH=E:/cache/ms-playwright python -m playwright install chromium
```

3. 验证 Playwright 渲染：

```python
fetch_with_playwright('https://www.pinchain.com/article/353975')
# status 200, len 2774
# '【品橙旅游】2026年，旅游资产证券化市场呈现出明显的创新加速与结构优化特征。
#  据公开资料整理，全年合计统计到13项旅游资产证券化产品过审...累计规模达98.89亿元...'

fetch_with_playwright('https://www.traveldaily.cn/article/191132/')
# status 200, len 2508
# '旅游科技 评论 技术前沿 环球旅讯李超：旅游业下一道护城河，在AI背后 环球旅讯 2026-12-09 11:23...'
```

数字（98.89 亿元、13 项）和日期（2026-12-09）都在，可核验。

### 教训

> **QA 通过率低时，先确认 QA 是否在说真话。**
> 「通过率 0%」有两种可能：QA 太松/太严（假阴性），或内容真的不可核验（真阳性）。
> 判断方法：打开 `qa.md` 看**具体原因**。本例原因写着「正文长度 1 字」，这显然不是 QA 的错。

> **不要为了让 QA 好看而放宽判定。**

---

## RSI-014：C 盘增长 856MB

### 问题

用户硬性要求「C 盘不得增长 > 100MB」。实测涨了 856MB。

### 归因方法

写 `audit_c_drive.ps1`：

```powershell
.\audit_c_drive.ps1 -Baseline      # 先建基线
# ...运行一段时间...
.\audit_c_drive.ps1 -Compare       # 对比 + 归因
```

脚本用 `Test-IsProjectPath()` 区分「项目路径」与「其他路径」。

### 归因结果

| 来源 | 大小 | 归属 |
|---|---|---|
| 微信 | 405MB | 非本项目 |
| 飞书 / WorkBuddy 日志 | 后台约 1.4GB/小时 | 非本项目 |
| pip 缓存（历史累积） | 2.3GB | **本项目** |
| npm `_cacache` | 529MB | **本项目** |

**本项目相关实际增长：0.00MB**（本轮运行），但历史缓存在 C 盘累积了 2.8GB。

### 修复

1. 删除 C 盘 pip cache + npm `_cacache`（2.8GB）
2. `.env` 固化：

```dotenv
PIP_CACHE_DIR=E:/cache/pip
NPM_CONFIG_CACHE=E:/cache/npm
TMP=E:/cache/tmp
TEMP=E:/cache/tmp
PLAYWRIGHT_BROWSERS_PATH=E:/cache/ms-playwright
```

3. `.gitignore` 排除 `ms-playwright/`、`.cache/`、`.audit/`

### 关键教训

> **不能仅以「`.env` 里有变量」作为隔离成功的证据。**
> `.env` 只对 Python 主进程生效；子进程（pip、playwright、npm）是否继承，必须实测验证。
> 验证方式：在子进程中打印 `os.environ`，或用 `audit_c_drive.ps1 -Compare` 看实际写入路径。

---

## 未解决问题（保留）

| 问题 | 原因 | 下一步 |
|---|---|---|
| 纺织 0 条 | 4 个垂直源全部 HTTP 000 | 采购数据源或人工维护 RSS |
| 计划任务自动安装 | 安全策略拦截 | BLOCKED，3 种手动方案 |
| 语义去重缺失 | 只做标题相似度 | 引入 embedding（需 LLM） |
| 部分源 `ok-empty` 无告警 | 只统计不提示 | 建议增加 `ok-empty` 告警输出 |
| 影刀/商业数据源 | 未接入 | 商业化阶段 |

---

## 复现全部验证的命令

```bash
# 环境
industry-weekly doctor

# 数据源状态
industry-weekly sources

# 单客户
industry-weekly run --client demo-chemical --dry-run    # 只看采集打分
industry-weekly run --client demo-chemical              # 完整产物

# 全客户
industry-weekly run --client all

# 测试
pytest -q

# 代码规范
ruff check src tests

# C 盘审计
.\audit_c_drive.ps1 -Baseline
.\audit_c_drive.ps1 -Compare
```
