# 部署指南

## 一、路径约定

系统所有可变数据都在**项目外**的统一目录，项目仓库本身保持干净。

```
<E:>\dev\                          # IW_DEV_ROOT
├── industry-weekly\               # 代码仓库（git）
└── .venv-industry-weekly\         # 虚拟环境（在仓库外，避免入 git）

<E:>\cache\                        # IW_CACHE_ROOT
├── pip\                           # PIP_CACHE_DIR
├── npm\                           # NPM_CONFIG_CACHE
├── tmp\                           # TMP / TEMP
└── ms-playwright\                 # PLAYWRIGHT_BROWSERS_PATH（约 440MB）
```

这样设计的原因：

1. **venv 不进 git**，避免误提交几万个文件
2. **pip/npm/playwright 缓存不在 C 盘**，满足「不占用系统盘」约束
3. **报告产物在 `reports/`（已 gitignore）**，随时可删不影响代码

## 二、Windows 部署

### 2.1 一键安装

```powershell
cd E:\dev\industry-weekly
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

`install.ps1` 做的事：

1. 检测 Python（3.11+）
2. 在 `E:\dev\.venv-industry-weekly` 创建 venv
3. 设置 `PIP_CACHE_DIR`/`TMP`/`TEMP` 指向 `E:\cache`
4. `pip install -e ".[dev,browser]"`
5. 从 `.env.example` 生成 `.env`（若不存在）
6. 打印后续步骤

### 2.2 安装 Playwright 浏览器（PDF 与 SPA 站点需要）

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH = "E:/cache/ms-playwright"
E:\dev\.venv-industry-weekly\Scripts\python.exe -m playwright install chromium
```

**必须设 `PLAYWRIGHT_BROWSERS_PATH`**，否则会装到 `C:\Users\<user>\AppData\Local\ms-playwright`（约 440MB）。

### 2.3 日常运行

```powershell
.\run.ps1 doctor
.\run.ps1 run --client demo-chemical
.\run.ps1 run --client all
```

`run.ps1` 自动处理：
- venv 多候选探测
- `chcp 65001` + `PYTHONIOENCODING=utf-8`（否则中文输出乱码）
- E 盘缓存变量注入

### 2.4 PowerShell 脚本编码注意

本仓库所有 `.ps1` 文件是 **UTF-8 with BOM**。

Windows PowerShell 5.1 读取无 BOM 的 UTF-8 文件会按 GBK 解码，中文会变成乱码（`鍊欓€夌洏`）并导致语法错误。修改 `.ps1` 后若出现诡异的语法报错，先检查 BOM：

```powershell
$bytes = [System.IO.File]::ReadAllBytes(".\run.ps1")
if ($bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF) {
    "有 BOM"
} else {
    "无 BOM，需要补"
}
```

补 BOM：

```powershell
$c = Get-Content ".\run.ps1" -Raw
[System.IO.File]::WriteAllText((Resolve-Path ".\run.ps1"), $c, (New-Object System.Text.UTF8Encoding($true)))
```

## 三、Linux / macOS 部署

```bash
git clone <repo> industry-weekly
cd industry-weekly
chmod +x install.sh run.sh
./install.sh
./run.sh doctor
```

`install.sh` 默认把 venv 放在项目上级目录的 `.venv-industry-weekly`，缓存放在 `~/.cache/industry-weekly`。

## 四、定时运行

### 4.1 状态说明

**Windows 计划任务自动安装为 BLOCKED**：`schtasks.exe` 与 COM `Schedule.Service` 均被主机安全策略拦截（`PROGRAM BLOCKED BY SECURITY POLICY`）。

已保留 `schedule_install.ps1` / `schedule_remove.ps1`，但在受限环境下无法执行。**不尝试绕过安全策略。**

详见 `docs/SCHEDULING.md`，提供三种手动方案：

- **方案 A**：管理员权限运行 `schedule_install.ps1`
- **方案 B**：`taskschd.msc` 图形界面手动创建
- **方案 C**：启动文件夹放快捷方式（最简单）

### 4.2 Linux cron

```cron
# 每周一 08:00 生成上周周报
0 8 * * 1 cd /opt/industry-weekly && ./run.sh run --client all >> /var/log/industry-weekly.log 2>&1
```

## 五、邮件发送

默认**不发送**，只生成 `.eml` 草稿。

真实发送需要**双开关**：

```bash
industry-weekly run --client demo-chemical --send --yes
```

同时在 `branding/config.env` 或系统环境变量配置 SMTP：

```dotenv
SMTP_HOST=smtp.example.com
SMTP_PORT=465
SMTP_USER=you@example.com
SMTP_PASSWORD=***
SMTP_FROM=you@example.com
SMTP_USE_SSL=true
```

> 生产环境建议用系统环境变量注入 SMTP 密码，不要写进文件。

## 六、C 盘占用审计

`audit_c_drive.ps1` 提供基线对比与归因：

```powershell
# 建立基线
.\audit_c_drive.ps1 -Baseline

# 一段时间后对比
.\audit_c_drive.ps1 -Compare
```

输出会区分：

- **C 盘总增长**
- **本项目相关增长**（按路径归因到项目）
- **第三方增长**（微信、飞书、系统日志等）

判定标准：本项目相关增长应 < 100MB。

### 6.1 已知的 C 盘占用来源

| 来源 | 大小 | 处理 |
|---|---|---|
| pip 缓存（历史） | 2.3GB | 已删除；`.env` 写死 `PIP_CACHE_DIR` |
| npm `_cacache` | 529MB | 已删除；`.env` 写死 `NPM_CONFIG_CACHE` |
| Playwright Chromium | 440MB | 已改到 `E:\cache\ms-playwright` |
| 微信 / 飞书 / 系统日志 | 后台持续增长 | 非本项目，建议用户自行清理 |

## 七、故障排查

### 中文输出乱码

```powershell
chcp 65001
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"
```

`run.ps1` 已内置这三项。若直接调 python 出现乱码，手动加。

### PowerShell 报一堆语法错误

检查 `.ps1` 是否有 UTF-8 BOM（见 2.4）。

### PDF 不生成

```
Chromium: BrowserType.launch: Executable doesn't exist at ...
WeasyPrint: cannot load library 'libgobject-2.0-0'
```

- Chromium 缺失 → 执行 2.2 的安装命令，确认 `PLAYWRIGHT_BROWSERS_PATH`
- WeasyPrint 在 Windows 需 GTK 运行库，通常不可用 → **PDF 走 Chromium 即可**

### 采集全部 0 条

按顺序排查：

```bash
industry-weekly doctor
industry-weekly sources        # 看启用状态
```

1. 客户 `source_whitelist` 是否把所有源都排除了
2. `source_overrides` 是否把源关掉了
3. 目标站点是否改版（选择器失效 → 报 `error: 选择器未匹配`）
4. 是否被 robots 拒绝（记 `robots_blocked`）

### 报告里出现其他行业内容

检查客户的 `industry_anchors`：

- 是否混入了「价格」「出口」「开工率」等通用词
- 是否依赖 `keywords` 自动推导锚点（应在 `industry_anchors` 显式声明）

参考 `tests/test_industry_anchor.py` 的 `test_steel_news_rejected_for_chemical`。
