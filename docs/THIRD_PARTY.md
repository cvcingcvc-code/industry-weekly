# 第三方依赖与许可证

本项目自身以 MIT 许可发布。以下是运行时依赖及其许可证，均为宽松许可（MIT/BSD/Apache），可商用。

## 一、运行时依赖

| 包 | 版本约束 | 用途 | 许可证 |
|---|---|---|---|
| `httpx` | `>=0.27,<0.29` | HTTP 客户端（同步/异步） | BSD-3-Clause |
| `feedparser` | `>=6.0,<7` | RSS/Atom 解析 | BSD-2-Clause |
| `beautifulsoup4` | `>=4.12,<5` | HTML 解析 | MIT |
| `lxml` | `>=5.0,<6` | BeautifulSoup 的解析后端 | BSD-3-Clause |
| `pyyaml` | `>=6.0,<7` | 配置解析 | MIT |
| `jinja2` | `>=3.1,<4` | 模板渲染 | BSD-3-Clause |
| `python-dotenv` | `>=1.0,<2` | `.env` 加载 | BSD-3-Clause |
| `rapidfuzz` | `>=3.6,<4` | 标题相似度去重 | MIT |
| `tenacity` | `>=8.2,<9` | 重试策略 | Apache-2.0 |
| `python-dateutil` | `>=2.8,<3` | 日期解析 | Apache-2.0 / BSD-3-Clause |
| `weasyprint` | `>=62` | HTML→PDF（备选路径） | BSD-3-Clause |

## 二、可选依赖

### dev（开发/测试）

| 包 | 用途 | 许可证 |
|---|---|---|
| `pytest` | 测试框架 | MIT |
| `pytest-cov` | 覆盖率 | MIT |
| `ruff` | lint + format | MIT |
| `respx` | httpx mock | MIT |

### browser（浏览器渲染）

| 包 | 用途 | 许可证 |
|---|---|---|
| `playwright` | 浏览器自动化（PDF 生成、SPA 站点正文抓取） | Apache-2.0 |
| Chromium（浏览器内核，单独下载） | 渲染引擎 | BSD-3-Clause 等（Chromium 及其第三方组件） |

> Chromium 约 440MB，通过 `python -m playwright install chromium` 下载，不随仓库分发。
> 建议设置 `PLAYWRIGHT_BROWSERS_PATH=E:/cache/ms-playwright` 避免占用系统盘。

## 三、字体与图标

| 资源 | 说明 |
|---|---|
| `branding/logo-placeholder.svg` | 本项目自绘占位图，MIT |
| PDF 中文字体 | 由系统字体或 Chromium 默认字体提供，不随仓库分发 |

## 四、数据来源

系统本身**不附带任何新闻数据**。所有内容来自运行时采集的公开网页与公开 RSS，其版权归原站点所有。

报告仅输出：

- 条目**摘要**（简短概括，非全文）
- **原文链接**（供核验与跳转）
- 来源名称与抓取时间

使用者应遵守各来源站点的使用条款。本项目不提供、不分发原站内容。

## 五、许可证兼容性说明

- 全部运行时依赖为 MIT / BSD / Apache-2.0，与 MIT 项目兼容
- 无 GPL/AGPL 依赖，不触发传染性开源义务
- `weasyprint`（BSD）依赖系统库 GTK/Pango；在 Windows 上通常不可用，因此 PDF 默认走 Chromium

## 六、升级注意事项

升级依赖时请关注：

1. **`httpx` 0.28+** 有 API 变化（`proxies` 参数），已限制 `<0.29` 并在代码中避免使用被移除的参数
2. **`lxml` 6.x** 尚未验证，限制 `<6`
3. **`jinja2` 4.x** 可能有 `StrictUndefined` 行为变化，限制 `<4`
4. **`rapidfuzz` 4.x** 评分算法可能调整，限制 `<4`

升级后必须跑全量测试：

```bash
pytest -q && ruff check src tests
```
