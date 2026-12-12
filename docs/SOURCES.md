# 数据源指南

## 一、当前数据源清单

共 20 个源，全局默认启用 7 个，其余由客户 `source_overrides` 按需打开。

| # | ID | 名称 | 类型 | 默认 | 说明 |
|---|---|---|---|---|---|
| 1 | `ndrc-news` | 国家发改委 · 新闻发布 | HTML | ✅ | 政策原文，权威性最高 |
| 2 | `mofcom-news` | 商务部 · 新闻发布 | HTML | ○ | 外贸/关税政策 |
| 3 | `stats-gov-cn` | 国家统计局 · 最新发布 | HTML | ✅ | 宏观数据；偶发 HTTP 502 |
| 4 | `customs-stats` | 海关总署 · 统计快讯 | HTML | ○ | 进出口数据 |
| 5 | `ftchinese` | FT 中文网 · 每日新闻 | RSS | ✅ | 财经视角 |
| 6 | `kr36` | 36氪 | RSS | ✅ | 科技/新经济 |
| 7 | `ithome` | IT之家 | RSS | ○ | 消费电子 |
| 8 | `chinanews-finance` | 中新网 · 财经 | RSS | ✅ | 综合财经 |
| 9 | `chinanews-it` | 中新网 · IT | RSS | ○ | 科技 |
| 10 | `solidot` | Solidot · 科技 | RSS | ○ | 科技趣闻 |
| 11 | `cifnews-ccee` | 雨果网 · 跨境出口 | HTML | ✅ | 跨境电商垂直 |
| 12 | `smm-metal` | 上海有色网 SMM | HTML | ✅ | 有色金属行情 |
| 13 | `mysteel` | 我的钢铁网 | HTML | ✅ | 钢铁行情 |
| 14 | `chem-100ppi` | 中国化工产品网 100ppi | HTML | ✕ | **已停用**：JS Cookie 反爬 |
| 15 | `chem-chemall` | 中国化工网 ChemAll | HTML | ○ | 化工垂直 |
| 16 | `chem-oilchem` | 隆众资讯 OilChem | HTML | ○ | 化工垂直，URL 含日期 |
| 17 | `bbc-business` | BBC Business | RSS | ○ | 英文源 |
| 18 | `tourism-pinchain` | 品橙旅游 Pinchain | HTML | ○ | 文旅垂直；正文需 Playwright |
| 19 | `tourism-traveldaily` | 环球旅讯 TravelDaily | HTML | ○ | 文旅垂直；正文需 Playwright |
| 20 | `competitor-sample` | 竞品示例 · 官网新闻 | HTML | ○ | 竞品监测模板 |

图例：✅ 默认启用　○ 默认关闭　✕ 已停用

## 二、源定义字段

```yaml
- id: chem-oilchem                    # 唯一标识，被 source_overrides 引用
  name: 隆众资讯 OilChem · 化工       # 展示名（进入报告来源栏）
  kind: html                          # html | rss
  url: "https://www.oilchem.net/"     # 列表页地址
  selector: "body"                    # CSS 选择器，命中列表容器
  title_selector: ""                  # 可选，标题专用选择器
  url_pattern: "oilchem.net/26-"      # 只保留 href 含该子串的链接
  category_hint: market               # raw_material | policy | market | competitor
  region: CN                          # CN | global
  lang: zh                            # zh | en
  enabled: false                      # 全局默认开关
  frequency_days: 1                   # 建议抓取频率
  max_items: 12                       # 单次最多取多少条
  assume_recent: true                 # 无日期时按"近期"处理
  note: "化工垂直媒体，URL 内含日期"   # 备注，出现在 sources 列表
```

### 2.1 `url_pattern` 的作用

列表页里有大量导航、广告、专题链接。`url_pattern` 是**最省事的过滤方式**：

```yaml
url_pattern: "/article/"       # 只保留文章页
url_pattern: "oilchem.net/26-" # 只保留带年份的资讯页
```

不设则所有同域链接都进入候选（标题长度 ≥8 才过滤）。

### 2.2 `assume_recent` 的语义

| 设置 | 列表页有日期 | 列表页无日期 |
|---|---|---|
| `false`（默认） | 按日期过滤，早于周期则丢弃 | **跳过该条**（避免误收旧闻） |
| `true` | 按日期过滤 | 收录，标 `DATE_ASSUMED`，报告显示「日期未标注（推定近期）」 |

**建议**：能拿到日期就不要开 `assume_recent`。开了必须在报告里接受"日期不可信"的标注。

### 2.3 `category_hint` 对报告分段的影响

| 值 | 进入报告哪一段 |
|---|---|
| `raw_material` | 二、原材料及成本变化 |
| `policy` | 三、政策与市场变化 |
| `market` | 一、本周行业核心动态 |
| `competitor` | 一、核心动态（标注竞品） |

## 三、新增数据源：六步检查法

### 第 1 步：能否访问

```bash
curl -I --max-time 15 https://example.com/
```

看状态码。200/301 可继续；403/404/超时 → 放弃。

### 第 2 步：是否静态 HTML

```bash
curl -s --max-time 20 https://example.com/ | wc -c
curl -s --max-time 20 https://example.com/ | grep -c "<a "
```

判断标准：

| 返回大小 | 含义 |
|---|---|
| > 20KB，`<a ` 数十个 | 静态 HTML，`kind: html` 可采 |
| 几百字节 ~ 2KB | **反爬空壳页**，放弃（如 100ppi 的 681 字节 JS Cookie 页） |
| 20KB 但 `<a ` 很少 | SPA 空壳，列表需 JS 渲染 → 放弃或用 Playwright |

### 第 3 步：robots.txt

```bash
curl -s https://example.com/robots.txt
```

- 404 → 视为允许（系统已实现此逻辑）
- 有 `Disallow: /` → **放弃，不绕过**
- 有针对性 `Disallow` → 放弃该路径

### 第 4 步：找出真实链接形态

```bash
curl -s https://example.com/ | grep -o 'href="[^"]*"' | sort -u | head -40
```

据此决定 `url_pattern`。

### 第 5 步：确认是否有日期

```bash
curl -s https://example.com/ | grep -oE '[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{2}-[0-9]{2}' | head -10
```

- 列表页有日期 → `assume_recent: false`
- 只在 URL 里有日期 → 系统支持解析（`/26-1211-11-` 与 `/2026/12/11/` 两形态），仍可 `false`
- 完全没有 → `assume_recent: true`

### 第 6 步：验证 selector 能命中

```bash
python -c "
import httpx
from bs4 import BeautifulSoup
r = httpx.get('https://example.com/', follow_redirects=True)
soup = BeautifulSoup(r.text, 'lxml')
c = soup.select_one('body')
print('anchors:', len(c.find_all('a', href=True)))
"
```

如果 `body` 下锚点数量异常少，说明内容在 JS 里。

## 四、已停用的源与原因

### 4.1 `chem-100ppi`（中国化工产品网）

- **症状**：返回 681 字节 HTML，正常应 40KB+
- **原因**：JS Cookie 反爬（`HW_CHECK` 校验）
- **处理**：停用，改用 `chem-chemall` + `chem-oilchem`
- **不做**：不绕过反爬机制

### 4.2 纺织垂直源（未入库，实测不可达）

| 尝试的源 | 结果 |
|---|---|
| tex-asia | HTTP 000（连接失败） |
| ctei（中国纺织经济信息网） | HTTP 000 |
| chinayarn | HTTP 000 |
| 168tex | HTTP 000 |

**结论**：纺织行业当前**客观上缺少可访问的垂直数据源**。该系统在纺织客户上本期保留 0 条，是数据覆盖限制，不是代码缺陷。**不通过下调 `score_threshold` 制造"有内容"的假象。**

替代方案（需人工介入）：
1. 采购商业纺织数据源
2. 用 Playwright 走部分 JS 站
3. 手工维护行业 RSS 清单

### 4.3 SPA 站点的处理

`tourism-pinchain` / `tourism-traveldaily`：

- **列表页**：静态可采（实测 78 / 39 条候选）
- **正文**：SPA 渲染，静态 HTML 的 body 只有 1 字（pinchain）和 660 字（traveldaily 仅导航页脚）

处理：QA 阶段用 Playwright 渲染后取到 2774 / 2508 字真实正文。需安装 Chromium：

```bash
PLAYWRIGHT_BROWSERS_PATH=E:/cache/ms-playwright python -m playwright install chromium
```

## 五、数据源健康度监控

每次运行都会记录：

```json
"source_health": {"ok": 1, "empty": 5, "failed": 1, "disabled": 0, "robots_blocked": 0}
```

`run.json` 里每个源的明细：

```json
{"id": "stats-gov-cn", "name": "国家统计局 · 最新发布", "kind": "html",
 "count": 0, "status": "error: HTTP 502 for http://www.stats.gov.cn/sj/zxfb/"}
```

### 状态语义

| 状态 | 含义 | 要不要处理 |
|---|---|---|
| `ok` | 正常采到条目 | 否 |
| `ok-empty` | 请求成功但 0 条 | **要查**：选择器失效？URL 改版？ |
| `error: ...` | 请求或解析失败 | 要看错误类型 |
| `disabled` | 配置关闭 | 否 |
| `robots_blocked` | robots 禁止 | 否（合规） |

### 排查 `ok-empty`

这是最容易被忽略的情况——**请求成功所以不报错，但采不到东西，等于静默失效**。

按顺序查：

1. `selector` 是否还命中？（改版常见）
2. `url_pattern` 是否过于严格？（链接结构变了）
3. 页面是否转成 SPA？（内容进 JS 了）
4. 是否被识别为机器人返回了空列表？

**实际案例**：文旅补源后仍 0 条，`ok-empty` 出现在两个新源上。根因不是这两条配置，而是 `pipeline.py` 的 `select_sources()` 手工重建 `Source` 对象时漏了 `url_pattern` 和 `assume_recent` 字段，导致所有列表页源的 `assume_recent` 退回默认 `false`，无日期条目全被跳过。

这类 bug 的特征是「配置看起来对，日志显示请求成功，但结果为空」。修复方式是用 `dataclasses.replace()` 而非逐字段重建，并加回归测试 `tests/test_pipeline.py::test_override_enables_but_keeps_all_fields`。

## 六、合规红线

以下行为**不在本项目范围内**，且不应通过修改代码实现：

- 绕过登录、付费墙、验证码
- 伪造 Cookie / 请求头以规避反爬
- 突破 robots.txt 的 `Disallow`
- 采集个人隐私信息（姓名、电话、身份证、住址、社交账号）
- 整段转载原文（只允许摘要 + 链接）

系统内置的 `DomainThrottle` 强制每域名 ≥3 秒间隔，这是硬下限，不提供配置项来降低。
