#!/usr/bin/env python3
"""
popup-tracer (弹窗终结者) — find which process owns a popup ad window.

Windows-only tool. On non-Windows systems the win32 parts are guarded so
``--help`` and ``--dry-run`` still work and print a clear "Windows only"
message instead of crashing on import.

Original code, written from scratch for this project. The general idea
(find a window's owner process via the Win32 API, then resolve the PID
with psutil) is the same idea used by many well-known system tools;
see README.md "Acknowledgements / inspiration".

Safety:
  * Nothing is killed, disabled or uninstalled without a preview first.
  * Every destructive action requires ``--yes``.
  * ``--dry-run`` only reports and changes nothing.
  * All processing is local; nothing is uploaded anywhere.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

__version__ = "0.1.0"

# ---------------------------------------------------------------------------
# Platform guard — win32 / psutil are optional at import time.
# ---------------------------------------------------------------------------

IS_WINDOWS = sys.platform.startswith("win")

try:
    import psutil  # type: ignore
except Exception:  # pragma: no cover - psutil may be absent on Linux CI
    psutil = None  # type: ignore

try:
    if IS_WINDOWS:
        import win32api  # type: ignore
        import win32con  # type: ignore
        import win32gui  # type: ignore
        import win32process  # type: ignore
    else:
        raise ImportError("win32 modules are Windows-only")
except Exception:
    win32api = win32con = win32gui = win32process = None  # type: ignore

WIN32_AVAILABLE = win32gui is not None and win32process is not None


def require_windows() -> bool:
    """Print a clear message and return False when not on Windows."""
    if not IS_WINDOWS or not WIN32_AVAILABLE:
        print(
            "popup-tracer is Windows only.\n"
            "This machine is not Windows (or pywin32 is not installed), so "
            "live window enumeration is unavailable here.\n"
            "Run this tool on Windows with:  pip install -r requirements.txt\n"
            "See demo-output.txt for an example run on Windows.",
            file=sys.stderr,
        )
        return False
    return True


# ---------------------------------------------------------------------------
# Pure logic — no win32 calls, unit-testable on any platform.
# ---------------------------------------------------------------------------

AD_KEYWORDS = (
    "广告", "ad", "ads", "popup", "弹窗", "推广", "优惠", "抽奖",
    "免费领", "点击", "下载", "安装",
)


@dataclass
class WindowInfo:
    """One top-level window, as observed (or as faked in tests)."""

    hwnd: int = 0
    title: str = ""
    class_name: str = ""
    left: int = 0
    top: int = 0
    right: int = 0
    bottom: int = 0
    visible: bool = False
    pid: int = 0
    exe: str = ""
    process_name: str = ""
    topmost: bool = False
    tool_window: bool = False  # WS_EX_TOOLWINDOW: no taskbar button
    owner_hwnd: int = 0

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)

    @property
    def area(self) -> int:
        return self.width * self.height

    def to_dict(self) -> dict:
        data = asdict(self)
        data["width"] = self.width
        data["height"] = self.height
        data["area"] = self.area
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "WindowInfo":
        known = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: v for k, v in data.items() if k in known})


def score_popup(window: WindowInfo) -> tuple[int, list[str]]:
    """Rank how likely a window is an ad popup. Returns (score, reasons).

    Higher score = more popup-like. Invisible windows are never popups.
    This is a heuristic, not a verdict — the user always decides.
    """
    reasons: list[str] = []
    score = 0

    if not window.visible:
        return -100, ["not visible"]

    if not window.title.strip():
        score += 1
        reasons.append("no title")
    else:
        lowered = window.title.lower()
        if any(k in lowered for k in AD_KEYWORDS):
            score += 3
            reasons.append(f"title looks ad-like: {window.title!r}")

    if window.topmost:
        score += 3
        reasons.append("always-on-top (topmost)")

    if window.tool_window:
        score += 2
        reasons.append("tool window (no taskbar button)")

    if window.owner_hwnd:
        score += 1
        reasons.append("owned by another window")

    # Small floating windows are typical of popups; full-screen windows are not.
    if 0 < window.area < 250_000:
        score += 2
        reasons.append(f"small window ({window.width}x{window.height})")
    elif window.area >= 1_500_000:
        score -= 2
        reasons.append("large / near full-screen window")

    # Well-known system shells are rarely the ad itself.
    if window.process_name.lower() in {"explorer.exe", "dwm.exe", "shellexperiencehost.exe"}:
        score -= 3
        reasons.append(f"system process {window.process_name}")

    if window.class_name.lower() in {"shell_traywnd", "progman", "workerw"}:
        score -= 5
        reasons.append(f"system window class {window.class_name}")

    return score, reasons


def rank_windows(windows: list[WindowInfo]) -> list[tuple[int, list[str], WindowInfo]]:
    """Score every window and return them sorted, most popup-like first."""
    scored = [(score, reasons, w) for w in windows for score, reasons in [score_popup(w)]]
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored


def format_window(window: WindowInfo, score: int | None = None) -> str:
    """One human-readable line for a window."""
    parts = [
        f"hwnd=0x{window.hwnd:X}",
        f"pid={window.pid}",
        f"proc={window.process_name or '?'}",
        f"title={window.title!r}",
        f"class={window.class_name}",
        f"rect={window.left},{window.top}-{window.right},{window.bottom}",
        f"visible={window.visible} topmost={window.topmost}",
    ]
    if window.exe:
        parts.append(f"exe={window.exe}")
    if score is not None:
        parts.insert(0, f"score={score}")
    return " | ".join(parts)


def format_report(
    windows: list[WindowInfo],
    *,
    min_score: int = 0,
    heading: str = "Popup candidates",
) -> str:
    """Plain-text report for a ranked list of windows."""
    lines = [heading, "=" * len(heading), ""]
    ranked = rank_windows(windows)
    shown = [(s, r, w) for s, r, w in ranked if s >= min_score]
    if not shown:
        lines.append(f"No windows scored >= {min_score}.")
        lines.append("Try --min-score -100 with --list to see everything.")
        return "\n".join(lines)
    for score, reasons, window in shown:
        lines.append(format_window(window, score=score))
        if reasons:
            lines.append(f"    why: {', '.join(reasons)}")
        lines.append("")
    lines.append(f"{len(shown)} window(s) shown out of {len(windows)} total.")
    return "\n".join(lines)


def parse_window_record(record: dict) -> WindowInfo:
    """Parse a loose dict (e.g. from JSON) into a WindowInfo.

    Missing fields get safe defaults; unknown fields are ignored.
    This is the parsing path used by tests and by ``--log`` round-trips.
    """
    data = dict(record)
    for key in ("hwnd", "pid", "left", "top", "right", "bottom", "owner_hwnd"):
        if key in data:
            try:
                data[key] = int(data[key])
            except (TypeError, ValueError):
                data[key] = 0
    for key in ("visible", "topmost", "tool_window"):
        if key in data:
            data[key] = bool(data[key])
    return WindowInfo.from_dict(data)


# ---------------------------------------------------------------------------
# Windows-only helpers (guarded by require_windows() at the call sites).
# ---------------------------------------------------------------------------

def resolve_process(pid: int) -> tuple[str, str]:
    """PID -> (process name, exe path) via psutil; empty strings on failure."""
    if psutil is None or pid <= 0:
        return "", ""
    try:
        proc = psutil.Process(pid)
        return proc.name(), proc.exe()
    except Exception:
        return "", ""


def _collect_window(hwnd: int, out: list[WindowInfo]) -> None:
    assert win32gui is not None and win32process is not None
    try:
        title = win32gui.GetWindowText(hwnd)
        class_name = win32gui.GetClassName(hwnd)
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        visible = bool(win32gui.IsWindowVisible(hwnd))
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        name, exe = resolve_process(pid)
        out.append(WindowInfo(
            hwnd=hwnd, title=title, class_name=class_name,
            left=left, top=top, right=right, bottom=bottom,
            visible=visible, pid=pid, exe=exe, process_name=name,
            topmost=bool(ex_style & win32con.WS_EX_TOPMOST),
            tool_window=bool(ex_style & win32con.WS_EX_TOOLWINDOW),
            owner_hwnd=int(win32gui.GetWindow(hwnd, win32con.GW_OWNER) or 0),
        ))
    except Exception:
        # A window can vanish mid-enumeration; skip it rather than aborting.
        pass


def enumerate_windows() -> list[WindowInfo]:
    """All current top-level windows."""
    assert win32gui is not None
    found: list[WindowInfo] = []
    win32gui.EnumWindows(lambda hwnd, _: _collect_window(hwnd, found), None)
    return found


def get_foreground_window() -> WindowInfo | None:
    """The current foreground window, or None."""
    assert win32gui is not None
    hwnd = win32gui.GetForegroundWindow()
    if not hwnd:
        return None
    found: list[WindowInfo] = []
    _collect_window(hwnd, found)
    return found[0] if found else None


def trace_new_windows(duration: float = 10.0, poll_interval: float = 0.5) -> list[WindowInfo]:
    """Watch for newly appeared top-level windows for ``duration`` seconds.

    Returns the new windows, newest first. Polling (not a hook) keeps the
    tool dependency-free and easy to audit.
    """
    before = {w.hwnd for w in enumerate_windows()}
    deadline = time.time() + duration
    seen: dict[int, WindowInfo] = {}
    print(f"Watching for new windows for {duration:g}s — trigger the popup now…")
    while time.time() < deadline:
        for window in enumerate_windows():
            if window.hwnd not in before and window.hwnd not in seen:
                seen[window.hwnd] = window
                print(f"  + new: {format_window(window)}")
        time.sleep(poll_interval)
    # Newest first: later discoveries are at the end of insertion order.
    return list(reversed(list(seen.values())))


def kill_process(pid: int, *, dry_run: bool, confirm: bool) -> bool:
    """Kill a process. Returns True if it was (or would be) killed."""
    name, exe = resolve_process(pid)
    print(f"Would kill pid={pid} proc={name or '?'} exe={exe or '?'}"
          if dry_run else f"Killing pid={pid} proc={name or '?'} exe={exe or '?'}")
    if dry_run:
        return True
    if not confirm:
        print("Refused: --yes is required for --kill. Nothing was changed.")
        return False
    if psutil is None:
        print("psutil is not available; cannot kill.", file=sys.stderr)
        return False
    try:
        psutil.Process(pid).terminate()
        print(f"Terminated pid={pid}.")
        return True
    except Exception as exc:  # noqa: BLE001 - report the real error to the user
        print(f"Failed to kill pid={pid}: {exc}", file=sys.stderr)
        return False


def disable_autostart(exe_path: str, *, dry_run: bool, confirm: bool) -> bool:
    """Remove Run-key entries pointing at ``exe_path`` (HKCU then HKLM).

    The old value is backed up to ``<name>.reg.txt`` in the current
    directory before anything is deleted. HKLM needs admin rights.
    Returns True if an entry was (or would be) removed.
    """
    if not IS_WINDOWS:
        if dry_run:
            print(f"[dry-run] On Windows this would search the HKCU/HKLM Run keys "
                  f"for {exe_path!r}, back the value up, then delete it (needs --yes).")
            return True
        print("disable-autostart is Windows only (it edits the Run registry keys).",
              file=sys.stderr)
        return False
    import winreg  # Windows-only stdlib module

    target = os.path.normcase(os.path.abspath(exe_path))
    roots = [
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", "HKCU"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Run", "HKLM"),
    ]
    removed = False
    for root, subkey, label in roots:
        try:
            with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
                i = 0
                while True:
                    try:
                        name, value, _ = winreg.EnumValue(key, i)
                    except OSError:
                        break
                    i += 1
                    if not isinstance(value, str):
                        continue
                    # Run values often look like '"C:\\path\\app.exe" --flag'
                    first_token = value.strip().strip('"').split('"')[0]
                    if os.path.normcase(os.path.abspath(first_token)) != target:
                        continue
                    backup = f"{label}-Run-{name}.reg.txt"
                    print(f"Found autostart: {label}\\{subkey}\\{name} = {value!r}")
                    print(f"Backup file: {backup}")
                    if dry_run:
                        print("  [dry-run] would back up the value, then delete it.")
                        removed = True
                        continue
                    if not confirm:
                        print("Refused: --yes is required. Nothing was changed.")
                        return False
                    with open(backup, "w", encoding="utf-8") as fh:
                        fh.write(f"; popup-tracer backup {datetime.now(timezone.utc).isoformat()}\n")
                        fh.write(f"; {label}\\{subkey}\\{name}\n{value}\n")
                    winreg.DeleteValue(key, name)
                    print(f"  Deleted. Backup saved to {backup}.")
                    removed = True
        except PermissionError:
            print(f"  No permission to edit {label} Run key (run as administrator).")
        except OSError as exc:
            print(f"  Could not read {label} Run key: {exc}", file=sys.stderr)
    if not removed:
        print(f"No Run-key autostart entry found pointing at {exe_path}.")
    return removed


def find_uninstall_entry(exe_path: str) -> list[dict]:
    """Search Uninstall registry keys for entries whose path mentions the exe.

    Returns a list of {DisplayName, UninstallString, key} dicts. Read-only.
    """
    import winreg

    target = os.path.normcase(exe_path)
    roots = [
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    hits: list[dict] = []
    for root, subkey in roots:
        try:
            with winreg.OpenKey(root, subkey) as key:
                for i in range(winreg.QueryInfoKey(key)[0]):
                    try:
                        name = winreg.EnumKey(key, i)
                    except OSError:
                        continue
                    try:
                        with winreg.OpenKey(key, name) as sub:
                            display, _ = winreg.QueryValueEx(sub, "DisplayName")
                            try:
                                uninstall, _ = winreg.QueryValueEx(sub, "UninstallString")
                            except OSError:
                                uninstall = ""
                    except OSError:
                        continue
                    haystack = f"{display} {uninstall}".lower()
                    if target.lower() in haystack or os.path.basename(target) in haystack:
                        hits.append({"DisplayName": display, "UninstallString": uninstall,
                                     "key": f"{subkey}\\{name}"})
        except OSError:
            continue
    return hits


# ---------------------------------------------------------------------------
# Logging / CLI
# ---------------------------------------------------------------------------

def write_log(path: str, payload: dict) -> None:
    """Append one JSON record to ``path`` (creates parent dirs as needed)."""
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    record = {"timestamp": datetime.now(timezone.utc).isoformat(), **payload}
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"Log written to {path}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="popup-tracer",
        description="Find which process owns a popup ad window, then deal with it.",
        epilog="Safety: --dry-run only reports. Destructive actions need --yes.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--list", action="store_true", help="list current top-level windows with PID/exe")
    parser.add_argument("--foreground", action="store_true", help="report the foreground window's owner")
    parser.add_argument("--trace", type=float, metavar="SECONDS", nargs="?", const=10.0,
                        help="watch for newly appeared windows for N seconds (default 10)")
    parser.add_argument("--min-score", type=int, default=0,
                        help="only show windows scoring >= N in reports (default 0)")
    parser.add_argument("--kill", type=int, metavar="PID", help="kill a process by PID (needs --yes)")
    parser.add_argument("--disable-autostart", metavar="EXE", help="remove Run-key autostart for an exe path (needs --yes; value backed up first)")
    parser.add_argument("--uninstall-info", metavar="EXE", help="show the uninstall entry for an exe (read-only)")
    parser.add_argument("--dry-run", action="store_true", help="only report, change nothing")
    parser.add_argument("--yes", action="store_true", help="confirm a destructive action (prints what it will do first)")
    parser.add_argument("--log", metavar="FILE", help="append findings/actions as JSON lines to FILE")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.dry_run and (args.kill or args.disable_autostart):
        print("[dry-run] No changes will be made.")

    # Destructive actions are the only paths that need Windows even in
    # dry-run preview mode on Linux we can still preview the *intent*.
    needs_windows = bool(args.list or args.foreground or args.trace is not None
                         or args.uninstall_info or (args.kill and not args.dry_run)
                         or (args.disable_autostart and not args.dry_run))
    if needs_windows and not require_windows():
        return 2

    log_payload: dict = {"mode": [], "dry_run": args.dry_run}
    windows: list[WindowInfo] = []

    if args.list:
        log_payload["mode"].append("list")
        windows = enumerate_windows()
        print(format_report(windows, min_score=args.min_score, heading="Top-level windows"))
        log_payload["windows"] = [w.to_dict() for w in windows]

    if args.foreground:
        log_payload["mode"].append("foreground")
        window = get_foreground_window()
        if window is None:
            print("No foreground window found.")
        else:
            score, reasons = score_popup(window)
            print(format_window(window, score=score))
            print(f"  why: {', '.join(reasons) if reasons else '—'}")
            log_payload["foreground"] = window.to_dict()

    if args.trace is not None:
        log_payload["mode"].append("trace")
        new = trace_new_windows(duration=args.trace)
        if not new:
            print("No new top-level windows appeared.")
        else:
            print(format_report(new, min_score=args.min_score, heading="New windows (newest first)"))
            culprit = rank_windows(new)[0][2]
            print(f"Newest popup's owner: pid={culprit.pid} "
                  f"proc={culprit.process_name or '?'} exe={culprit.exe or '?'}")
            log_payload["new_windows"] = [w.to_dict() for w in new]

    if args.uninstall_info:
        log_payload["mode"].append("uninstall-info")
        hits = find_uninstall_entry(args.uninstall_info)
        if not hits:
            print(f"No uninstall entry found mentioning {args.uninstall_info}.")
            print("Open Settings > Apps > Installed apps and search by name instead.")
        for hit in hits:
            print(f"{hit['DisplayName']}\n  UninstallString: {hit['UninstallString']}\n  Key: {hit['key']}")
        log_payload["uninstall_hits"] = hits

    if args.kill is not None:
        log_payload["mode"].append("kill")
        ok = kill_process(args.kill, dry_run=args.dry_run, confirm=args.yes)
        log_payload["kill"] = {"pid": args.kill, "ok": ok}

    if args.disable_autostart:
        log_payload["mode"].append("disable-autostart")
        ok = disable_autostart(args.disable_autostart, dry_run=args.dry_run, confirm=args.yes)
        log_payload["disable_autostart"] = {"exe": args.disable_autostart, "ok": ok}

    if not log_payload["mode"]:
        print("Nothing to do. Try: popup-tracer --trace 10   (or --list / --foreground)")
        print("Run with --help for all options. See demo-output.txt for an example run.")
        return 0

    if args.log:
        write_log(args.log, log_payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
