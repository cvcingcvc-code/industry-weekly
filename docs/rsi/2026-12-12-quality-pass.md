# RSI-018 ~ RSI-022：报告质量与召回率的一轮系统修复

**日期**：2026-12-12
**触发**：RSI-015 修复后首次全客户重跑，发现"保留数异常偏低且多个客户恰好都是 1 条"和"同一条目在报告里出现两次"。

本轮共发现 5 个独立问题，其中 3 个是设计缺陷（不是配置问题）。

---

## RSI-018：同一篇条目在报告里出现两次

### 现象

AI 客户报告（1 条）里，「大模型公司，开始重金雇人省钱」同时出现在：

- 第一段「本周行业核心动态」
- 第三段「政策与市场变化」

### 根因

```python
def core_items(self, limit=5):
    return sorted(self.items, key=...)[:limit]        # 全量排序取前 N

def policy_market_items(self):
    grouped = self.by_category()
    return grouped.get("policy", []) + grouped.get("market", [])  # 按分类全量
```

第一段不分类、第三段按分类全量，**两个集合有交集**。

### 影响

不只是重复展示。只有 1 条时，读者会以为"本周有两条动态"，属于误导。

### 修复

第一段"占用"的条目 URL 从后续分类段排除，并区分两种"段落为空"：

```python
def _core_urls(self, limit=5) -> set[str]:
    return {i.url for i in self.core_items(limit)}

def policy_market_items(self, exclude_core=True):
    items = grouped.get("policy", []) + grouped.get("market", [])
    return [i for i in items if i.url not in self._core_urls()] if exclude_core else items

def has_category(self, *names) -> bool:
    """该分类有条目（不论是否已被第一段占用）"""
```

模板据此区分文案：

- 本当没有 → 「本期无政策或市场面的显著变化」
- 有但已展示 → 「本期政策与市场类信息已在上方「核心动态」中列示，此处不重复」

### 回归测试

`test_item_not_shown_twice_across_sections`、`test_raw_material_not_duplicated`、`test_other_category_items_still_listed`（第 6 条仍要落到专属段落）。

### 教训

> 多个"取数入口"共用一个集合时，必须明确谁是全集、谁是补集。
> 各自独立地从全集取，就一定会重叠。

---

## RSI-019：`body_exception` 与关键词命中口径不一致

### 现象

诊断脚本打印出矛盾结论：

```
 1 | 8点1氪丨...李飞飞出任AMD副总裁 | 命中客户关键词 2 个（推理、算力）；无行业锚点，降为无关
```

「算力」明明在 `industry_anchors` 里，却判"无行业锚点"。

### 根因

```python
hits = _weighted_hits(item, client.keywords)      # 看 title + snippet
anchors = _keyword_hits(item.title, anchor_list)  # 只看 title
body_anchors = _keyword_hits(item.snippet, anchor_list)
...
body_exception = len(body_anchors) >= 2 and bool(hits)   # 要凑够 2 个
```

两处不一致：

1. 关键词命中算标题+摘要，锚点却分两处算
2. 正文放行要求 ≥2 个锚点

这系统性误杀 36氪 这类源——**标题口语化（"8点1氪丨..."），行业信息全在摘要里**。

### 修复

```python
body_exception = len(body_anchors) >= 1 and len(hits) >= 2
```

理由：锚点本身已过泛词黑名单（价格/出口/关税/开工率等全部剔除），1 个正文锚点已足以证明行业归属；再加 2 个关键词命中做双重约束。

### 回归测试

```python
def test_single_body_anchor_with_two_keywords_accepted()   # 应放行
def test_body_anchor_without_enough_keywords_rejected()    # 仍应拒绝
def test_steel_still_rejected_after_relaxation()           # 不得回潮
```

### 教训

> 同一个判定（"这条属于本行业吗"）如果用两套文本范围计算，必然产生
> "关键词说命中、锚点说没有"的自相矛盾结果。

---

## RSI-020：`industry_anchors` 只做准入、不参与打分

### 现象

```
 1 | [液碱] ：供应宽松未改，华东液碱行情弱平衡 | 仅弱相关
 1 | [隆众聚焦]：供需博弈叠加利润挤压，磷酸后市预期承压偏弱 | 仅弱相关
```

标题已明确点名「液碱」「磷酸」，而这两个词正是客户声明的行业锚点，却判 1 分淘汰。

### 根因

`industry_anchors` 只用于"是否属于本行业"的闸门判断（`score = min(score, 1)`），**从不加分**。打分完全依赖 `keywords`：

```python
hits, hit_weight = _weighted_hits(item, client.keywords)
```

而化工客户的 `keywords` 里没有 液碱/磷酸/苯酐（它们在 `industry_anchors` 里）。

### 影响

客户明确声明"这些词代表我的行业"，系统却认为它们不构成相关性——违背配置语义。

### 修复

```python
# 标题里直接出现行业锚点：行业归属是明确事实
if anchors:
    score = max(score, 3)
    if not hits:
        reasons.append(f"标题命中行业锚点（{'、'.join(anchors[:3])}）")
```

放在排除词判定之前，保证 `exclude_keywords` 仍能把它压回去（测试 `test_anchor_boost_does_not_override_exclusion` 守护）。

### 回归测试

`TestTitleAnchorScores` 三项。

### 教训

> 配置项声明的语义，必须贯穿到所有用到它的环节。
> 只在一个环节生效（这里只做闸门），等于半个配置。

---

## RSI-021：站点 SEO 模板被当成摘要

### 现象

化工报告里出现这样的"摘要"：

> 隆众资讯提供液氯快讯,今日液氯价格,液氯产量,液氯企业价格,液氯市场行情,液氯进出口数据,液氯库存,液氯价格日报,最新液氯价格走势,辅助客户了解价格波动原因,研判行情趋势。

两个问题：

1. 零信息量，全是关键词堆砌
2. **连品种都写错**——原文讲液碱，模板写液氯

QA 判"摘要仅 5% 能在原文找到"，判定正确（真阳性）。

### 根因

`enrich_snippets` 直接取 `meta[name=description]`，不做任何质量判断。隆众资讯的 meta 是**站级模板**，所有页面同一段话。

### 修复

两步：

**① 识别堆砌句** `is_keyword_stuffing()`：逗号分隔短语多 + 命中 ≥3 个模板标记词 + 同一片段重复 ≥4 次。

**② 候选列表 + 相关性兜底**：meta 候选跳过堆砌句，继续尝试 `<p>` 段落，但要求与标题有实质词汇重合：

```python
if len(text) >= 40 and _shares_title_token(text, item.title):
    candidates.append(text)
```

`_shares_title_token` 用 CJK 二元组匹配并剔除「市场/价格/行情/今日」等高频词，避免把侧栏"热门关键词"段落当成正文。

### 效果

修复前 vs 修复后（同一篇液碱文章）：

| | 摘要 |
|---|---|
| 修复前 | `隆众资讯提供液氯快讯,今日液氯价格,液氯产量...`（模板） |
| 修复后 | `近期华东液碱行情涨跌互现。江苏区域内部分化明显，部分企业库存承压，叠加非铝需求疲软…`（正文） |

苯酐那篇更明显，修复后摘要带数字：

> 导语：11月下旬，国内萘法苯酐装置出现集中意外停车…截止12月10日，江苏邻法苯酐市场价格9400元/吨，较11月底低点上涨800元…

### 回归测试

`test_keyword_stuffing_detected`、`test_normal_summary_not_flagged`、`test_shares_title_token`。

### 一次失败的中间尝试（保留记录）

第一版修复是"检测到堆砌就直接留空摘要"。结果条目从 12 → 6：液碱/磷酸/合成橡胶/环己酮全部因为没有摘要被抓不到关键词而淘汰。

这说明"简单丢弃"不是好方案。第二版改为"换一个候选来源"，才同时拿到数量和 质量。

### 教训

> 遇到脏数据，先想"有没有更好的来源"，再想"要不要丢掉"。
> 直接丢弃会连带丢掉真实内容。

---

## RSI-022：摘要补抓预算不足，把可入选条目饿死

### 现象

修复 RSI-019（标题锚点可入选）后，化工从 6 条涨到 14 条，但 **QA 通过率从 80% 掉到 20%**。

### 根因

```python
filled = collector.enrich_snippets(dedup.kept, limit=16, preferred=client.keywords)
```

化工缺摘要 38 条，预算只有 16 条。超预算的条目只能靠标题判断，QA 自然核不上。

而且 `preferred` 只传 `keywords`，**标题带锚点的条目优先级不高**——恰恰是最可能入选的那批没被补抓。

### 修复

```python
preferred = list(client.keywords) + list(client.industry_anchors)
filled = collector.enrich_snippets(dedup.kept, limit=28, preferred=preferred)
```

代价：同域名 3 秒/次，28 条约 84 秒。化工单期耗时 70s → 112s。

### 效果

| 指标 | limit=16 | limit=28 + anchors 优先 |
|---|---|---|
| 保留条目 | 14 | 15 |
| QA 通过率 | 20%（1/5） | **80%（4/5）** |
| 耗时 | 70s | 112s |

### 教训

> "少抓一点省时间"的优化，代价可能是"报告变薄且不可核实"。
> 周报是低频任务，时间预算应该让位给质量。

---

## 本轮净效果（2026 年第 49 周，同一批数据）

| 客户 | 修复前保留 | 修复后保留 | 说明 |
|---|---|---|---|
| 化工与原材料 | 8 | **15** | 品种词可入选 + 真实摘要 |
| 文旅 | 5 | 待定 | 同时修正了宏观误收 |
| 物流与国际贸易 | 1 | 待定 | 新增航运界源 |
| 跨境电商 | 2 | 待定 | |
| 电子制造 | 1 | 待定 | 补封装/NAND 等术语 |
| 人工智能与软件 | 1 | 待定 | 补 20 个行业术语 |
| 通用制造 | 1 | 待定 | |
| 新能源 | 1 | 待定 | |
| 纺织 | 0 | 待定 | 仍缺垂直源 |

**这些数字的提升没有一项来自下调 `score_threshold`。** 全部来自：修 bug、补行业术语、接入新源、改进摘要提取。

---

## 仍未解决

| 问题 | 状态 |
|---|---|
| 纺织垂直源全部不可达 | 未解决：需采购或人工维护 RSS |
| 物流仅有 1 个垂直源 | 部分解决：航运界可用，覆盖面仍窄 |
| `E:\cache` 被外部清理导致 Chromium 丢失 | 已重装；建议把 `PLAYWRIGHT_BROWSERS_PATH` 指向项目内目录以免被清理 |
| 语义去重 | 未做 |
