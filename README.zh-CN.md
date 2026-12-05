# popup-tracer — 弹窗终结者

找出是哪个进程弹出了广告窗口，让你干掉罪魁祸首，而不是只关掉窗口。

Windows 桌面上突然弹出一个广告窗口，任务管理器里有几十个进程——
到底是谁弹出来的？popup-tracer 就是回答这个问题的：它枚举顶层窗口，
用 `GetWindowThreadProcessId` 拿到每个窗口所属的 PID，再用 `psutil`
把 PID 解析成 exe 路径，并按“像广告弹窗的程度”排序（小窗口、总在最前、
没有任务栏按钮、标题像广告）。

> 英文说明见 [README.md](README.md)

## 安全第一

- **任何删除/禁用/卸载操作之前都会先预览。** 每个破坏性操作都会先打印
  将要做什么，必须加 `--yes` 才会执行，`--dry-run` 下则一律只报告、不改动。
- **禁用自启动会先备份注册表值**（保存为 `<name>.reg.txt` 文件），
  然后再从 Run 键删除。
- **全部处理都在本地完成。** 不上传任何数据，本工具没有任何网络代码。
  `--log` 只写入你指定的本地文件。
- 弹窗评分只是**启发式判断，不是定论**——动手杀进程之前，务必先核对
  exe 路径。杀错进程（比如浏览器或 Explorer）会关掉你正在用的程序。

## 环境要求

- **Windows 10 / 11**（本工具仅支持 Windows；Linux 下的表现见下文）
- Python 3.9+
- `pywin32` 和 `psutil`

```powershell
pip install -r requirements.txt
```

## 用法

```powershell
# 监视 10 秒内新出现的窗口——在这期间触发弹窗，然后查看它的主人
python popup_tracer.py --trace 10

# 列出当前所有顶层窗口，最像弹窗的排在前面
python popup_tracer.py --list

# 当前前台窗口属于哪个进程？
python popup_tracer.py --foreground

# 只显示高分候选
python popup_tracer.py --list --min-score 5

# 把结果保存到本地 JSON Lines 日志
python popup_tracer.py --trace 10 --log findings.jsonl
```

### 处理罪魁祸首

假设 `--trace` 报告 `pid=4242`、`ad.exe`、
`C:\Users\you\AppData\Roaming\adware\ad.exe`：

```powershell
# 1. 只预览，什么都不改
python popup_tracer.py --kill 4242 --dry-run

# 2. 真正结束该进程（先打印将要做的事，必须加 --yes）
python popup_tracer.py --kill 4242 --yes

# 3. 禁止它开机自启（先备份 Run 键的值）
python popup_tracer.py --disable-autostart "C:\Users\you\AppData\Roaming\adware\ad.exe" --yes

# 4. 查找它的卸载项（只读，仅打印）
python popup_tracer.py --uninstall-info "C:\Users\you\AppData\Roaming\adware\ad.exe"
```

> `--disable-autostart` 会删除 `HKCU` / `HKLM` 下
> `Software\Microsoft\Windows\CurrentVersion\Run` 中指向该 exe 的项。
> 改 `HKLM` 需要以管理员身份运行终端。如果 Run 键里找不到，
> 该程序可能是通过计划任务、服务或“启动”文件夹自启的，请再检查这些地方。

## 示例输出

见 [`demo-output.txt`](demo-output.txt)——一份在 Windows 上的真实风格示例
运行记录，已明确标注为示例。摘录：

```
New windows (newest first)
============================

score=10 | hwnd=0x1234 | pid=4242 | proc=ad.exe | title='恭喜你中奖了！免费领取'
    | class=Chrome_WidgetWin_1 | rect=100,100-500,400
    | visible=True topmost=True | exe=C:\Users\test\AppData\Roaming\adware\ad.exe
    why: title looks ad-like, always-on-top (topmost),
         tool window (no taskbar button), small window (400x300)

Newest popup's owner: pid=4242 proc=ad.exe exe=C:\Users\test\AppData\Roaming\adware\ad.exe
```

## 工作原理

1. `win32gui.EnumWindows` 枚举顶层窗口，读取标题、窗口类、矩形和可见性，
   `GetWindowThreadProcessId` 得到所属 PID。
2. `psutil` 把 PID 解析为进程名和 exe 路径。
3. 评分函数给弹窗可能性打分：可见 + 小窗口 + 总在最前 + 工具窗口
   （无任务栏按钮）+ 广告味标题得分高；全屏窗口和系统进程
   （`explorer.exe`、`Progman` 等）得分低。
4. `--trace` 先对窗口集合拍快照，轮询几秒，报告期间新出现的窗口——
   最新的排在最前。

评分 / 解析 / 格式化逻辑是纯 Python，不调用 win32，可在任何平台上
做单元测试（`test_popup_tracer.py`）。

## 纯 PowerShell 备用方案（不需要 Python）

没有 Python 时，用下面这行列出进程及其 exe 路径，手动找到可疑的 exe，
再从任务管理器结束它：

```powershell
Get-Process | Select-Object Id, ProcessName, Path | Sort-Object ProcessName | Format-Table -AutoSize
```

想看进程的父进程和命令行（真正的罪魁祸首常常是启动它的那个程序）：

```powershell
Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, Name, ExecutablePath, CommandLine | Format-List
```

## 在 Linux / macOS 上运行

本工具无法在非 Windows 系统上枚举窗口，因此在 Linux/macOS 上，
实时模式会明确提示“Windows only”并退出——但 `--help` 和 `--dry-run`
预览仍可工作，纯逻辑也可照常测试：

```bash
python3 -m py_compile popup_tracer.py test_popup_tracer.py
python3 popup_tracer.py --help
python3 popup_tracer.py --kill 4242 --dry-run
python3 -m pytest test_popup_tracer.py -v   # 或：python3 -m unittest test_popup_tracer -v
```

## 致谢 / 灵感来源

本仓库的所有代码均为原创、从零编写，未复制任何现有项目的代码。
其*思路*受到以下知名系统工具的启发，在此如实说明：

- **Microsoft Sysinternals Process Explorer**——查看窗口所属进程的
  经典工具（十字准星 / "Find Window's Process" 功能）。
- **Microsoft Sysinternals Autoruns**——检查自启动项的参考工具，
  包括 Run 注册表键。
- **Windows 任务管理器**——知道是哪个进程后，结束它的内置方式。

## 许可证

MIT——见 [LICENSE](LICENSE)。
