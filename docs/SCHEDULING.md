# 自动调度安装说明（Windows）

> **当前状态：BLOCKED（脚本已就绪，自动安装被环境策略拦截）**
>
> 脚本 `schedule_install.ps1` / `schedule_remove.ps1` 已编写完成并通过语法校验，
> 但本机在 `schtasks.exe` 注册计划任务时被安全策略拦截：
>
> ```
> PROGRAM BLOCKED BY SECURITY POLICY
> The sandbox prevented a program on the configured Program Blacklist from starting:
>   - schtasks.exe (C:\WINDOWS\system32\schtasks.exe)
> ```
>
> 按项目硬性规则，**不绕过安全策略、不修改黑名单、不使用等价系统接口强行注册**。
> 因此自动调度标记为 BLOCKED，改为提供手动安装路径。
>
> 已完整验证可用的替代方案：`.\run.ps1 --client all --week latest`（见下文）。

---

## 一、先确认手动运行正常（无需管理员权限）

在安装定时任务之前，先跑通手动方案。这一步已验证通过。

```powershell
cd E:\dev\industry-weekly
.\run.ps1 doctor                       # 环境自检
.\run.ps1 --client all --week latest   # 为全部客户生成一期周报
```

预期输出（真实运行结果）：

```
共 2 个客户，串行生成：demo-manufacturing, demo-textile
### demo-manufacturing
  报告周期：2026年第49周（2026-11-30 至 2026-12-06）
  采集完成：37 条原始条目，5 次 HTTP 请求，0 个源失败
  去重完成：保留 33 条，剔除 4 条重复
  打分完成（rule 模式）：保留 5 条，低于 3 分剔除 28 条
  渲染完成：Markdown / HTML / PDF / 社交版 -> reports\2026-12-06\demo-manufacturing
### demo-textile
  ...
```

产物位置：`reports\<周目录>\<客户 id>\`

---

## 二、手动安装计划任务（三选一）

### 方案 A：以管理员身份运行脚本（推荐）

如果你本机的安全策略允许 `schtasks.exe`，用管理员 PowerShell：

```powershell
cd E:\dev\industry-weekly
.\schedule_install.ps1                          # 每周一 08:00，全部客户
.\schedule_install.ps1 -Time 07:30              # 改时间
.\schedule_install.ps1 -Client demo-manufacturing -Force   # 只跑一个客户
```

卸载：

```powershell
.\schedule_remove.ps1                            # 删除 IndustryWeeklyReport 任务
```

> 该脚本只做一件事：在系统计划任务库里创建一条名为 `IndustryWeeklyReport` 的任务。
> 不写注册表、不改 PATH、不装服务。卸载脚本可完全清除。

### 方案 B：图形界面「任务计划程序」

不依赖 `schtasks.exe`，适合命令被限制的机器。

1. 按 `Win + R`，输入 `taskschd.msc`，回车。
2. 右侧点 **创建任务**（不是「创建基本任务」，因为需要更细的设置）。
3. **常规** 选项卡：
   - 名称：`IndustryWeeklyReport`
   - 选择「不管用户是否登录都要运行」需要勾选，但会要求输入密码；
     若希望无密码运行，改用「只在用户登录时运行」。
   - 勾选「使用最高权限运行」。
4. **触发器** 选项卡 → 新建：
   - 开始任务：`按计划`
   - 设置：`每周`
   - 开始日期：任意今天
   - 时间：`08:00:00`
   - 重复间隔：不勾选
   - 星期：勾选 `星期一`
5. **操作** 选项卡 → 新建：
   - 操作：`启动程序`
   - 程序或脚本：`powershell.exe`
   - 添加参数：
     ```
     -NoProfile -ExecutionPolicy Bypass -File "E:\dev\industry-weekly\run.ps1" --client all --week latest
     ```
   - 起始于：`E:\dev\industry-weekly`
6. **条件** 选项卡：
   - 取消勾选「只有在计算机使用交流电源时才启动此任务」
   - 取消勾选「只有在以下网络连接可用时才启动」（否则断网就不跑）
7. **设置** 选项卡：
   - 勾选「允许按需运行任务」
   - 「如果此任务已经运行，以下规则适用」选 `请勿启动新实例`
   - 「如果任务失败，按以下频率重新启动」：`每 5 分钟`，尝试 `3` 次
8. 点 **确定**。之后可在任务列表里右键 → **运行** 手动触发一次验证。

### 方案 C：用启动文件夹（最简单，但只在登录时触发）

如果你只想「开机后每周一自动跑」，不追求服务级可靠性：

1. 按 `Win + R`，输入 `shell:startup`，回车。
2. 新建 `industry-weekly.cmd`，内容：

```cmd
@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "E:\dev\industry-weekly\run.ps1" --client all --week latest >> "E:\dev\industry-weekly\logs\weekly.log" 2>&1
```

缺点：不会判断星期几，每次登录都会跑。适合临时试用。

---

## 三、验证定时任务真的生效

安装后用任意一种方式手动触发一次：

```powershell
# 方案 A 安装的
schtasks /Run /TN IndustryWeeklyReport

# 方案 B 图形界面安装的：右键任务 → 运行
```

然后检查两处：

```powershell
# 1) 运行日志（计划任务的后台输出重定向到这里）
Get-Content E:\dev\industry-weekly\logs\schedule-last.log -Tail 40

# 2) 产物与运行清单
Get-ChildItem E:\dev\industry-weekly\reports\<最新周目录>\*\run.json
```

`run.json` 里有本次运行的完整快照：条目数、耗时、成本、数据源状态、QA 结果。

---

## 四、为什么 BLOCKED 不影响项目可用性

调度是「何时触发」的问题，不是「能不能运行」的问题。核心链路已验证：

| 环节 | 状态 | 证据 |
| --- | --- | --- |
| 采集 → 去重 → 打分 → 渲染 | 通过 | 两客户真实运行，产物齐全 |
| 多客户串行（`--client all`） | 通过 | 五金 5 条 / 纺织 6 条，互不污染 |
| PDF 生成 | 通过 | 243KB / 278KB，2 页 |
| QA 抽样核实 | 通过 | 4/5 通过，详见各客户 `qa.md` |
| 运行清单与成本 | 通过 | `run.json` + `reports/cost.csv` |
| **系统级定时注册** | **BLOCKED** | `schtasks.exe` 被 Program Blacklist 拦截 |

换言之：随时可以手动（或由任意外部调度器、CI、cron）调用
`run.ps1 --client all`，功能完整；只是「Windows 自带调度器自动拉起」这一步
需要你在本机按上文任选一种方式完成。
