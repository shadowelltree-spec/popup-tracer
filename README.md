# popup-tracer — 弹窗终结者

Find which process owns a popup ad window, so you can kill the culprit
instead of the symptom.

A random ad window pops up on your Windows desktop. Task Manager shows
dozens of processes — which one opened it? popup-tracer answers that:
it enumerates top-level windows, resolves each window's owning PID to
an exe path via `psutil`, and ranks the windows most likely to be ad
popups (small, always-on-top, no taskbar button, ad-like title).

> **中文说明见 [README.zh-CN.md](README.zh-CN.md)**

## Safety first

- **Nothing is killed, disabled or uninstalled without a preview first.**
  Every destructive action prints what it will do, requires `--yes`,
  and is skipped entirely under `--dry-run`.
- **Dry-run by default in spirit:** run `--dry-run` first, read the
  output, then decide.
- **Autostart removal backs the registry value up first** (to a
  `<name>.reg.txt` file) before deleting it from the Run key.
- **All processing is local.** No data is uploaded anywhere; there is
  no network code at all. `--log` writes only to a local file you choose.
- The popup score is a **heuristic, not a verdict** — always check the
  exe path before killing anything. Killing the wrong process (e.g. your
  browser or Explorer) will close programs you care about.

## Requirements

- **Windows 10 / 11** (the tool is Windows-only; see below for Linux)
- Python 3.9+
- `pywin32` and `psutil`

```powershell
pip install -r requirements.txt
```

## Usage

```powershell
# Watch for the next popup for 10 seconds — trigger it, then read the owner
python popup_tracer.py --trace 10

# List current top-level windows, most popup-like first
python popup_tracer.py --list

# Who owns the window in front of you right now?
python popup_tracer.py --foreground

# Only show strong candidates
python popup_tracer.py --list --min-score 5

# Save findings to a local JSON-lines log
python popup_tracer.py --trace 10 --log findings.jsonl
```

### Dealing with a culprit

Suppose `--trace` reports `pid=4242`, `ad.exe`,
`C:\Users\you\AppData\Roaming\adware\ad.exe`:

```powershell
# 1. Preview only — changes nothing
python popup_tracer.py --kill 4242 --dry-run

# 2. Actually kill it (prints what it will do first, needs --yes)
python popup_tracer.py --kill 4242 --yes

# 3. Stop it coming back at startup (backs the Run value up first)
python popup_tracer.py --disable-autostart "C:\Users\you\AppData\Roaming\adware\ad.exe" --yes

# 4. Find its uninstall entry (read-only — just prints it)
python popup_tracer.py --uninstall-info "C:\Users\you\AppData\Roaming\adware\ad.exe"
```

> `--disable-autostart` removes entries from the `HKCU` / `HKLM`
> `Software\Microsoft\Windows\CurrentVersion\Run` keys that point at
> the given exe. `HKLM` needs an elevated (Run as administrator)
> terminal. If nothing is found there, the program may autostart via
> Task Scheduler, a service, or a Startup-folder shortcut instead —
> check those next.

## Example output

See [`demo-output.txt`](demo-output.txt) — a realistic example run on
Windows, clearly labelled as an example. A short excerpt:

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

## How it works

1. `win32gui.EnumWindows` enumerates top-level windows; for each one
   it reads the title, class, rectangle and visibility, and
   `GetWindowThreadProcessId` gives the owning PID.
2. `psutil` resolves the PID to a process name and exe path.
3. A small scoring function ranks popup-likeness: visible + small +
   topmost + tool-window (no taskbar button) + ad-like title score
   high; full-screen windows and system shells (`explorer.exe`,
   `Progman`, …) score low.
4. `--trace` snapshots the window set, polls for a few seconds, and
   reports whatever appeared in between — newest first.

The scoring / parsing / formatting logic lives in pure Python with no
win32 calls, so it is unit-tested on any platform
(`test_popup_tracer.py`).

## Pure-PowerShell fallback (no Python needed)

If you don't have Python, this one-liner lists processes with their exe
paths — match the suspicious exe by hand, then kill it from Task Manager:

```powershell
Get-Process | Select-Object Id, ProcessName, Path | Sort-Object ProcessName | Format-Table -AutoSize
```

And to find a process's parent / command line (often the real culprit
is launched by something else):

```powershell
Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, Name, ExecutablePath, CommandLine | Format-List
```

## Running on Linux / macOS

This machine cannot enumerate Windows windows, so on non-Windows the
tool refuses live modes with a clear "Windows only" message — but
`--help` and `--dry-run` previews still work, and the pure logic is
tested there:

```bash
python3 -m py_compile popup_tracer.py test_popup_tracer.py
python3 popup_tracer.py --help
python3 popup_tracer.py --kill 4242 --dry-run
python3 -m pytest test_popup_tracer.py -v   # or: python3 -m unittest test_popup_tracer -v
```

## Acknowledgements / inspiration

All code in this repository was written from scratch for this project;
no code was copied from any existing project. The *idea* is inspired
by the general approach of well-known system tools, named honestly here:

- **Microsoft Sysinternals Process Explorer** — the classic way to see
  which process owns a window (its crosshair / "Find Window's Process").
- **Microsoft Sysinternals Autoruns** — the reference for inspecting
  autostart entries, including the Run registry keys.
- **Windows Task Manager** — the built-in way to kill a process once
  you know which one it is.

## License

MIT — see [LICENSE](LICENSE).
