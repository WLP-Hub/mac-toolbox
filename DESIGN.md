# MacToolbox — macOS 系统监控与优化工具箱 · 设计文档

版本 1.0 · 2026-12-31 · 运行环境要求：macOS 12+（已在 macOS 26.7 / Apple Silicon 验证），Python 3.9+（含 Tkinter），零第三方依赖。

---

## 1. 调研来源与功能提炼

| 来源 | 类型 | 提炼出的功能 |
|---|---|---|
| [exelban/stats](https://github.com/exelban/stats)（GitHub 43k+ star，MIT） | 开源监控 | CPU/GPU/内存/磁盘/网络/电池/传感器模块化监控；内存压力与 swap；磁盘 SMART；高占用进程列表；网络上下行速率与公网 IP |
| [Pearcleaner](https://pearcleaner.com/)（GitHub 11.7k star） | 开源清理 | 启动项/后台服务（LaunchAgents/Daemons）管理；开发环境缓存清理；**一切删除先入废纸篓 + 可撤销**；逐项展示待删文件再确认 |
| OnyX（Titanium Software，免费） | 维护工具 | 清缓存、重建数据库/索引（LaunchServices、字体、QuickLook）、文件系统结构校验；**每个 macOS 版本单独适配** |
| GrandPerspective / OmniDiskSweeper | 开源存储分析 | 目录体积地图、按大小排序的文件清单、从分析结果直接移入废纸篓 |
| MacRumors《10 Minute Mac Fixes》 | 论坛指南 | 精简登录项与 Launch 文件、磁盘急救（First Aid）、安全模式清系统缓存；SMC/NVRAM 重置仅限 Intel（Apple Silicon 无此操作，本工具不提供） |
| mole.fit《如何安全做 Mac 系统维护》 | 博客 | **优先停用而非删除**；Apple/受保护厂商组件只读；DNS 刷新 ≠ 路由刷新（后者会打断 VPN/代理，本工具不提供路由刷新）；Spotlight 重建只在确诊故障后做；快照删除会丢失恢复点 |
| MacPaw / CleanMyMac 博客 | 博客 | DNS 缓存刷新命令（dscacheutil + mDNSResponder）；缓存只清内容不清目录结构；系统缓存仅在排障时清 |
| 本机专家技能 macos-system-cleaner v2.2.0 | 清理引擎 | 36 类跨版本垃圾扫描（scan.py）与安全清理（clean.py）：dry-run 预览、回收站优先、逐项确认闸门、cleanup_log.json 审计 |

**结论**：社区共识的最大公约数 = 「实时监控 + 启动项治理 + 存储分析 + 缓存清理 + 硬件信息 + 网络/权限诊断 + 保守的系统维护」。本工具全部覆盖，并遵守社区公认的安全纪律（先扫后清、回收站优先、逐项确认、保护系统组件）。

---

## 2. 功能清单与模块划分

 sidebar 分四组，**只读监控（绿）与修改系统（橙/红）严格分区**：

### A. 实时监控（只读）
| 模块 | 功能 | 数据源 |
|---|---|---|
| A1 总览仪表盘 | CPU 使用率/负载、内存构成与压力、磁盘剩余、电池、网络上下行速率，全部带历史曲线；Top5 进程；2 秒自动刷新 | `top` `vm_stat` `sysctl` `df` `pmset` `netstat` `ps` |
| A2 进程监控 | 全进程表（PID/用户/CPU/内存/RSS/运行时长），搜索、按列排序、刷新频率可调；结束进程（SIGTERM 需确认，SIGKILL 双重确认） | `ps` `os.kill` |
| A3 磁盘与网络 | 各卷容量/已用/可用；磁盘 I/O 速率曲线；各网卡累计流量与实时速率；SMART 健康状态 | `df` `iostat` `netstat` `diskutil` |

### B. 系统信息（只读）
| 模块 | 功能 | 数据源 |
|---|---|---|
| B1 电池与硬件 | 电量/电源/充电状态/循环次数/最大容量/电池温度；机型/芯片/核心数/内存/系统版本/运行时长 | `pmset` `ioreg AppleSmartBattery` `sysctl` `sw_vers` `system_profiler` |
| B2 网络与权限诊断 | 网卡与 IP、默认路由、DNS 配置、Wi-Fi、Ping/域名解析测试；SIP/Gatekeeper/FileVault/防火墙状态；TCC 权限自检与一键跳转系统设置授权页 | `ifconfig` `route` `scutil` `networksetup` `csrutil` `spctl` `fdesetup` |

### C. 管理操作（会修改系统，逐项确认）
| 模块 | 功能 | 风险 |
|---|---|---|
| C1 启动项与后台服务 | 登录项、用户/系统 LaunchAgents/Daemons 清单（Label/程序/RunAtLoad/加载状态）；**停用优先于删除**；Apple 与系统组件只读保护；系统级操作只给出 sudo 命令不代跑 | 中 |
| C2 存储空间分析 | 目录体积分析（深度 1，可钻取）、大文件搜索（>500MB）、从结果移入废纸篓（可恢复） | 中 |
| C3 垃圾清理 | 集成 scan.py/clean.py：36 类扫描 → 勾选类目 → dry-run 预览 → 确认执行 → 移入废纸篓 + 审计日志；npm/Python/Docker/AI 模型等**逐项确认**；系统级类目只出命令 | 中-高 |
| C4 系统维护 | DNS 刷新、释放非活跃内存、重建 LaunchServices、字体缓存、QuickLook 重置、重启 Dock/Finder、磁盘校验、TM 快照 listing、清空废纸篓 | 低-高 |

### D. 帮助
| 模块 | 功能 |
|---|---|
| D1 关于/帮助 | 功能与权限速查、安全纪律、调研来源 |

---

## 3. 风险分级与确认机制

| 级别 | 标识 | 交互 |
|---|---|---|
| 只读 | 🟢 绿色徽章 | 无需确认 |
| 低风险修改 | 🟡 黄色徽章 | 标准确认对话框（说明影响与可恢复性） |
| 高风险/不可恢复 | 🔴 红色徽章 | 红色警示对话框 + 必须勾选「我已知晓风险」才能点执行；清空废纸篓等追加二次确认 |

硬性纪律（与专家技能一致）：
1. 清理默认 dry-run，必须显式确认才 `--apply`；默认移入废纸篓，**不提供永久删除选项**。
2. `per_item_confirm` 类目（npm/Python/Docker/快照/AI 模型/模拟器）必须逐条勾选后才写入 `--approved`。
3. 需要 sudo 的操作一律**只展示命令 + 复制按钮**，应用不索取、不代跑管理员权限。
4. TM 快照删除只给 `sudo tmutil deletelocalsnapshots` 命令，永不代跑。
5. 不动用户核心数据（文档/桌面/照片/邮件正文/钥匙串/.app 本体/源码）；Apple 启动项只读。
6. 每次清理写 `cleanup_log.json`（路径/体积/结果/去向）可审计。
7. 体积口径：Docker.raw 与 Docker 内部资源体积重叠，分开列不相加；实删体积与 df 差额分开报。

---

## 4. 权限需求矩阵

| 能力 | 所需权限 | 未授权时的行为 |
|---|---|---|
| CPU/内存/磁盘/网络/进程/电池监控 | 无需特殊权限 | 正常 |
| 结束他人/系统进程 | 属主权限；系统进程需 sudo | 捕获 EPERM，提示「权限不足」 |
| 登录项读取 | 自动化（System Events）TCC | 捕获 -1743，显示授权指引按钮 |
| 用户 LaunchAgents 启停 | 无需 sudo | 正常 |
| 系统 LaunchAgents/Daemons 启停 | sudo | 只给命令 |
| 清理 ~/Library/Mail、Containers 等 | 完全磁盘访问（FDA） | 扫描/移动失败如实报告并跳过（TCC 边界，非故障） |
| 废纸篓操作 | Finder 自动化（可选） | 降级为直接移入 ~/.Trash |
| Wi-Fi SSID | 定位服务（macOS 26） | 显示「未知（需定位权限）」 |
| 防火墙状态读取 | 部分版本需管理员 | 降级显示「无法读取」 |
| DNS 刷新/purge/字体缓存/快照删除 | sudo（+FDA 对 tmutil） | 只给命令，提示授权给实际执行命令的 App |

应用**不内置任何提权逻辑**；所有 sudo 命令交由用户在自己的终端执行。

---

## 5. 异常与兼容性处理

- **命令执行器**：统一 `shutil.which` 预检 + 超时 + 非零退出码捕获；命令缺失/被沙箱限制时降级而非崩溃（`top` 受限 → `sysctl vm.loadavg` 负载均值；`ps` 受限 → 提示）。
- **跨版本路径**：清理路径映射全部委托 scan.py（Mail Vx 目录、Big Sur+ 密封系统卷、Rosetta 缓存、Docker 新旧布局、Apple Silicon/Intel 差异）。
- **密封系统卷**：Catalina+ `/System` 只读，不在清理范围；系统级类目明确标注需 sudo。
- **Apple Silicon vs Intel**：不提供 SMC/NVRAM 重置与风扇控制（Apple Silicon 无此机制/社区已不维护）；传感器温度仅展示电池温度（SMC 键位随芯片变化，不做不可靠推断）。
- **TCC 边界**：`~/.Trash`、`com.apple.*` 容器、Mail 等读不到/移不动时如实标注「权限边界」并跳过。
- **后台线程**：所有耗时采集/扫描在 worker 线程执行，UI 通过 `after(0)` 回投主线程；按钮防重入；窗口关闭时停止定时器。
- **数据解析容错**：每个解析器独立 try/except，单字段失败不影响整表；空数据展示占位说明。
- **Tk 版本**：兼容 Tk 8.6/9.0，仅用基础 ttk 组件，无主题依赖。
- **Docker 未安装/未运行**：scan.py 自动探测跳过；UI 不报错。
- **日志与数据目录**：`~/Library/Application Support/MacToolbox/`（manifest、cleanup_log、approved 清单）。

---

## 6. 交付物与运行方式

```
MacToolbox/
├── app.py              # 入口：python3 app.py [--selftest|--smoke]
├── core.py             # 采集层：命令执行器 + 全部数据源 + 维护操作注册表
├── widgets.py          # UI 组件：曲线图/卡片/表格/风险确认对话框/异步助手
├── views_monitor.py    # A1 仪表盘 / A2 进程 / A3 磁盘网络
├── views_info.py       # B1 电池硬件 / B2 网络权限诊断 / D1 关于
├── views_manage.py     # C1 启动项 / C2 存储分析 / C3 垃圾清理 / C4 系统维护
├── vendor/             # scan.py / clean.py（macos-system-cleaner v2.2.0 引擎）
├── DESIGN.md           # 本文档
├── run.sh              # 命令行启动
└── build_app.sh        # 生成 MacToolbox.app（双击运行）
```

- 命令行：`./run.sh` 或 `python3 app.py`
- 桌面应用：`./build_app.sh` 生成 `MacToolbox.app`，双击或拖入「应用程序」
- 自检：`python3 app.py --selftest`（无 GUI 验证全部采集器）；`--smoke`（构建完整 UI 后自动退出）