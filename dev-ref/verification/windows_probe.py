"""Windows verification probe for FileWalker (CAD Appendix I).

Purpose
    Answers, with measurements, the assumptions and open issues of the CAD that
    can only be checked on a real Windows PC. It is NOT part of the product.

Rules this script follows
    * Python standard library only. No network access of any kind.
    * Writes only inside ./probe-output/ next to this file (reports and the
      long-path test folder, which it removes again).
    * Never opens, reads or hashes a file unless you ask for --hash-bench, and
      then it skips cloud-only files. It never deletes or changes anything
      outside ./probe-output/.
    * Reports contain counts and timings, never file or folder names. Your
      home folder is shown as "~". Read a report before you share it.

Usage (from a terminal)
    python windows_probe.py                      basic facts + long paths
    python windows_probe.py --onedrive "PATH"    cloud-only attributes (A-03..A-05)
    python windows_probe.py --hash-bench "PATH"  hash throughput (OI-07)
    python windows_probe.py --treeview           Treeview capacity (A-09)
    python windows_probe.py --dpi                scaling facts (OI-09)

Nothing here was run on Windows by the author. Treat every result as new data.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
OUT = HERE / "probe-output"
IS_WINDOWS = sys.platform == "win32"

# Windows file attribute flags (winnt.h)
ATTR = {
    "READONLY": 0x00000001,
    "HIDDEN": 0x00000002,
    "SYSTEM": 0x00000004,
    "DIRECTORY": 0x00000010,
    "SPARSE_FILE": 0x00000200,
    "REPARSE_POINT": 0x00000400,
    "OFFLINE": 0x00001000,
    "RECALL_ON_OPEN": 0x00040000,
    "PINNED": 0x00080000,
    "UNPINNED": 0x00100000,
    "RECALL_ON_DATA_ACCESS": 0x00400000,
}
CLOUD_ONLY_MASK = ATTR["OFFLINE"] | ATTR["RECALL_ON_OPEN"] | ATTR["RECALL_ON_DATA_ACCESS"]


def scrub(text: str) -> str:
    """Replace the user's home folder with '~' so a report does not name the user."""
    home = os.path.expanduser("~")
    return text.replace(home, "~") if home and home != "~" else text


def attr_names(attrs: int) -> list[str]:
    return sorted(name for name, bit in ATTR.items() if attrs & bit and name != "DIRECTORY")


def error_record(exc: BaseException) -> dict:
    return {
        "ok": False,
        "error": type(exc).__name__,
        "winerror": getattr(exc, "winerror", None),
        "errno": getattr(exc, "errno", None),
        "message": scrub(str(exc))[:200],
    }


# --------------------------------------------------------------------------
# Basic facts: A-01, A-07, A-10, OI-02, LongPathsEnabled
# --------------------------------------------------------------------------
def probe_basic() -> dict:
    r: dict = {
        "python": sys.version.replace("\n", " "),
        "python_version_tuple": list(sys.version_info[:3]),
        "implementation": platform.python_implementation(),
        "executable_name": os.path.basename(sys.executable),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "is_windows": IS_WINDOWS,
        "started_with": os.path.basename(sys.argv[0]),
    }
    # Tk without opening a window
    try:
        import tkinter

        interp = tkinter.Tcl()
        r["tkinter"] = {
            "ok": True,
            "TkVersion": tkinter.TkVersion,
            "tcl_patchlevel": interp.eval("info patchlevel"),
        }
    except Exception as exc:  # noqa: BLE001 - report whatever happens
        r["tkinter"] = error_record(exc)
    # sqlite3
    try:
        import sqlite3

        r["sqlite3"] = {"ok": True, "sqlite_version": sqlite3.sqlite_version}
    except Exception as exc:  # noqa: BLE001
        r["sqlite3"] = error_record(exc)
    # write test in the probe folder
    try:
        OUT.mkdir(exist_ok=True)
        probe_file = OUT / ".write-test"
        probe_file.write_text("x", encoding="utf-8")
        probe_file.unlink()
        r["write_probe_output_folder"] = {"ok": True}
    except Exception as exc:  # noqa: BLE001
        r["write_probe_output_folder"] = error_record(exc)

    if not IS_WINDOWS:
        r["windows_only_checks"] = "skipped: not running on Windows"
        return r

    import ctypes
    import winreg

    r["windows_version"] = list(platform.win32_ver())
    try:
        r["elevated_IsUserAnAdmin"] = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception as exc:  # noqa: BLE001
        r["elevated_IsUserAnAdmin"] = error_record(exc)
    try:
        lang = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        r["ui_language_langid"] = hex(lang)
    except Exception as exc:  # noqa: BLE001
        r["ui_language_langid"] = error_record(exc)
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            value, kind = winreg.QueryValueEx(key, "AppsUseLightTheme")
            r["AppsUseLightTheme"] = {"value": value, "reg_type": kind}
    except Exception as exc:  # noqa: BLE001
        r["AppsUseLightTheme"] = error_record(exc)
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem"
        ) as key:
            value, kind = winreg.QueryValueEx(key, "LongPathsEnabled")
            r["LongPathsEnabled"] = {"value": value, "reg_type": kind}
    except Exception as exc:  # noqa: BLE001
        r["LongPathsEnabled"] = error_record(exc)
    return r


# --------------------------------------------------------------------------
# Long paths: A-06, OI-06. Tests open / hash / rename / move / delete.
# --------------------------------------------------------------------------
def make_long_path(base: Path, target_len: int) -> tuple[list[str], str]:
    """Return (directory parts, file name) so that len(base/parts/file) == target_len."""
    parts: list[str] = []
    cur = len(str(base))
    while target_len - cur - 1 > 120:
        parts.append("d" * 60)
        cur += 61
    name_len = target_len - cur - 1
    return parts, "f" * max(1, name_len)


def _step(fn) -> dict:
    try:
        value = fn()
        out = {"ok": True}
        if value is not None:
            out["value"] = value
        return out
    except Exception as exc:  # noqa: BLE001
        return error_record(exc)


def _prefixed(path: str, use_prefix: bool) -> str:
    if use_prefix:
        return "\\\\?\\" + os.path.abspath(path)
    return path


def probe_long_paths() -> dict:
    if not IS_WINDOWS:
        return {"skipped": "not running on Windows"}
    OUT.mkdir(exist_ok=True)
    base = OUT / "lp-tmp"
    results: dict = {}
    # Exact full lengths of the file path, in characters.
    for target in (250, 259, 260, 261, 281, 400):
        results[str(target)] = {}
        for use_prefix in (False, True):
            label = "with_prefix" if use_prefix else "plain"
            steps: dict = {}
            parts, fname = make_long_path(base, target)
            dir_path = os.path.join(str(base), *parts)
            file_path = os.path.join(dir_path, fname)
            sibling_dir = os.path.join(str(base), "sibling-" + label + str(target))
            real_len = len(file_path)
            steps["file_path_length"] = real_len
            steps["mkdir"] = _step(lambda: os.makedirs(_prefixed(dir_path, use_prefix), exist_ok=True))
            if not steps["mkdir"]["ok"]:
                results[str(target)][label] = steps
                _cleanup(base)
                continue

            def create() -> None:
                with open(_prefixed(file_path, use_prefix), "wb") as fh:
                    fh.write(b"filewalker probe")

            steps["create"] = _step(create)

            def hash_it() -> str:
                digest = hashlib.sha256()
                with open(_prefixed(file_path, use_prefix), "rb") as fh:
                    digest.update(fh.read())
                return digest.hexdigest()[:12]

            steps["open_and_hash"] = _step(hash_it)
            steps["stat"] = _step(lambda: os.stat(_prefixed(file_path, use_prefix)).st_size)
            renamed = file_path[:-1] + ("g" if file_path[-1] != "g" else "h")
            steps["rename"] = _step(
                lambda: os.replace(_prefixed(file_path, use_prefix), _prefixed(renamed, use_prefix))
            )
            current = renamed if steps["rename"]["ok"] else file_path
            target_file = os.path.join(sibling_dir, "moved")
            steps["mkdir_sibling"] = _step(lambda: os.makedirs(_prefixed(sibling_dir, use_prefix), exist_ok=True))
            steps["move_shutil"] = _step(
                lambda: shutil.move(_prefixed(current, use_prefix), _prefixed(target_file, use_prefix)) and None
            )
            after_move = target_file if steps["move_shutil"]["ok"] else current
            steps["delete"] = _step(lambda: os.remove(_prefixed(after_move, use_prefix)))
            results[str(target)][label] = steps
            _cleanup(base)
    _cleanup(base)
    return results


def _cleanup(base: Path) -> None:
    """Remove only the test folder this script created, also when paths are long."""
    if base.name != "lp-tmp" or base.parent != OUT:
        return
    try:
        if base.exists() or os.path.exists("\\\\?\\" + str(base)):
            shutil.rmtree("\\\\?\\" + str(base), ignore_errors=True)
    except Exception:  # noqa: BLE001 - cleanup must never stop the probe
        pass


# --------------------------------------------------------------------------
# OneDrive attributes and no-hydration: A-03, A-04, A-05, OI-05
# --------------------------------------------------------------------------
def scan_attributes(root: str) -> dict:
    files = dirs = reparse_dirs = long_paths = errors = 0
    size_all = size_cloud = 0
    max_len = 0
    combos: Counter[str] = Counter()
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    max_len = max(max_len, len(entry.path))
                    if len(entry.path) >= 260:
                        long_paths += 1
                    try:
                        st = entry.stat(follow_symlinks=False)
                        attrs = getattr(st, "st_file_attributes", 0)
                        if entry.is_dir(follow_symlinks=False):
                            dirs += 1
                            if entry.is_symlink() or (attrs & ATTR["REPARSE_POINT"]):
                                reparse_dirs += 1
                            else:
                                stack.append(entry.path)
                            continue
                    except OSError:
                        errors += 1
                        continue
                    files += 1
                    size_all += st.st_size
                    key = "+".join(attr_names(attrs)) or "(none)"
                    combos[key] += 1
                    if attrs & CLOUD_ONLY_MASK:
                        size_cloud += st.st_size
        except OSError:
            errors += 1
    cloud_files = sum(count for key, count in combos.items()
                      if any(flag in key.split("+") for flag in ("OFFLINE", "RECALL_ON_OPEN", "RECALL_ON_DATA_ACCESS")))
    return {
        "files": files,
        "folders": dirs,
        "reparse_folders_not_entered": reparse_dirs,
        "errors": errors,
        "max_path_length": max_len,
        "paths_260_or_longer": long_paths,
        "logical_size_all_bytes": size_all,
        "logical_size_cloud_only_bytes": size_cloud,
        "cloud_only_files_by_mask": cloud_files,
        "attribute_combinations": dict(combos.most_common()),
    }


def probe_onedrive(path: str) -> dict:
    if not IS_WINDOWS:
        return {"skipped": "not running on Windows (file attributes are Windows only)"}
    if not os.path.isdir(path):
        return {"ok": False, "error": "folder not found"}
    first = scan_attributes(path)
    second = scan_attributes(path)
    same = first["attribute_combinations"] == second["attribute_combinations"]
    return {
        "pass_1": first,
        "pass_2_attribute_combinations_identical": same,
        "note": (
            "Pass 2 repeats the enumeration. Identical attribute combinations are consistent with "
            "A-04 (enumeration does not hydrate), but not proof: also check in Explorer that "
            "online-only files are still online-only (WINDOWS-VERIFICATION.md, step 5)."
        ),
    }


# --------------------------------------------------------------------------
# Hash throughput: OI-07. Skips cloud-only files.
# --------------------------------------------------------------------------
def _hash_file(path: str) -> int:
    digest = hashlib.sha256()
    total = 0
    with open(path, "rb") as fh:
        while chunk := fh.read(1024 * 1024):
            digest.update(chunk)
            total += len(chunk)
    return total


def probe_hash_bench(root: str, max_mb: int) -> dict:
    if not os.path.isdir(root):
        return {"ok": False, "error": "folder not found"}
    limit = max_mb * 1024 * 1024
    picked: list[str] = []
    picked_bytes = skipped_cloud = 0
    stack = [root]
    while stack and picked_bytes < limit:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    try:
                        st = entry.stat(follow_symlinks=False)
                        attrs = getattr(st, "st_file_attributes", 0)
                        if entry.is_dir(follow_symlinks=False):
                            if not (entry.is_symlink() or attrs & ATTR["REPARSE_POINT"]):
                                stack.append(entry.path)
                            continue
                    except OSError:
                        continue
                    if attrs & CLOUD_ONLY_MASK:
                        skipped_cloud += 1
                        continue
                    if picked_bytes + st.st_size <= limit:
                        picked.append(entry.path)
                        picked_bytes += st.st_size
        except OSError:
            continue
    if not picked:
        return {"ok": False, "error": "no locally available files found"}
    runs = []
    for workers in (1, 2, 4, 1):  # the last run shows the effect of the operating system file cache
        start = time.perf_counter()
        done = 0
        errors = 0
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for result in pool.map(_safe_hash, picked):
                if result < 0:
                    errors += 1
                else:
                    done += result
        elapsed = time.perf_counter() - start
        runs.append({
            "workers": workers,
            "seconds": round(elapsed, 2),
            "mb_per_second": round(done / 1024 / 1024 / elapsed, 1) if elapsed else None,
            "errors": errors,
        })
    return {
        "files_hashed": len(picked),
        "megabytes": round(picked_bytes / 1024 / 1024, 1),
        "cloud_only_files_skipped": skipped_cloud,
        "runs": runs,
        "note": "The operating system caches files, so later runs are usually faster. Compare run 1 with the last run (also 1 worker) before drawing a conclusion about the worker count.",
    }


def _safe_hash(path: str) -> int:
    try:
        return _hash_file(path)
    except OSError:
        return -1


# --------------------------------------------------------------------------
# Treeview capacity: A-09, OI-08. Needs a display.
# --------------------------------------------------------------------------
def probe_treeview(rows: int = 150_000) -> dict:
    try:
        import tkinter as tk
        from tkinter import ttk

        root = tk.Tk()
    except Exception as exc:  # noqa: BLE001
        return error_record(exc)
    root.title("FileWalker probe: Treeview with %d rows" % rows)
    root.geometry("900x500")
    cols = ("depth", "direct", "total", "not_downloaded", "status")
    tree = ttk.Treeview(root, columns=cols, show="tree headings")
    tree.heading("#0", text="Folder")
    for col in cols:
        tree.heading(col, text=col)
    scroll = ttk.Scrollbar(root, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    tree.pack(side="left", fill="both", expand=True)
    scroll.pack(side="right", fill="y")
    result: dict = {"rows": rows}
    start = time.perf_counter()
    for i in range(rows):
        tree.insert("", "end", iid=str(i), text="D:\\Shared\\Suppliers\\folder-%06d" % i,
                    values=(i % 8, i % 40, i % 900, 0, "Has files" if i % 3 else "Empty"))
        if i % 5000 == 0:
            root.update_idletasks()
    root.update()
    result["insert_seconds"] = round(time.perf_counter() - start, 2)
    start = time.perf_counter()
    order = sorted(tree.get_children(""), key=lambda iid: tree.set(iid, "total"), reverse=True)
    for index, iid in enumerate(order):
        tree.move(iid, "", index)
    root.update()
    result["sort_seconds"] = round(time.perf_counter() - start, 2)
    result["note"] = (
        "Scroll the list with the mouse wheel and the scrollbar, then close the window. "
        "Write down whether scrolling felt smooth (this is a human judgement)."
    )
    root.mainloop()
    return result


# --------------------------------------------------------------------------
# Scaling facts: OI-09. Needs a display.
# --------------------------------------------------------------------------
def probe_dpi() -> dict:
    try:
        import tkinter as tk
        from tkinter import ttk

        root = tk.Tk()
    except Exception as exc:  # noqa: BLE001
        return error_record(exc)
    r: dict = {
        "tk_pixels_per_inch": round(root.winfo_fpixels("1i"), 1),
        "tk_scaling": root.tk.call("tk", "scaling"),
        "screen_pixels": [root.winfo_screenwidth(), root.winfo_screenheight()],
    }
    if IS_WINDOWS:
        import ctypes

        try:
            r["GetDpiForSystem"] = ctypes.windll.user32.GetDpiForSystem()
        except Exception as exc:  # noqa: BLE001
            r["GetDpiForSystem"] = error_record(exc)
    root.title("FileWalker probe: scaling")
    ttk.Label(root, text="Sample text 0123456789 - can you read this comfortably?").pack(padx=20, pady=10)
    tree = ttk.Treeview(root, columns=("a", "b"), height=5)
    tree.heading("#0", text="Folder")
    tree.heading("a", text="Total")
    tree.heading("b", text="Status")
    for i in range(5):
        tree.insert("", "end", text="D:\\Shared\\Suppliers\\VendorA-%d" % i, values=(i * 12, "Has files"))
    tree.pack(padx=20, pady=10)
    ttk.Button(root, text="Close").pack(pady=10)
    root.bind("<Return>", lambda _e: root.destroy())
    r["note"] = (
        "Judge the window by eye at each Windows display scale (Settings > System > Display > Scale) "
        "and note whether text and rows are blurry, too small or cut off. Close it with Enter."
    )
    root.mainloop()
    return r


# --------------------------------------------------------------------------
def main() -> int:
    parser = argparse.ArgumentParser(description="FileWalker Windows verification probe (CAD Appendix I)")
    parser.add_argument("--onedrive", metavar="PATH", help="folder to inspect for cloud-only attributes (read-only)")
    parser.add_argument("--hash-bench", metavar="PATH", help="hash locally available files and report MB/s")
    parser.add_argument("--max-mb", type=int, default=500, help="data limit for --hash-bench (default 500)")
    parser.add_argument("--treeview", action="store_true", help="Treeview capacity test (opens a window)")
    parser.add_argument("--dpi", action="store_true", help="scaling facts (opens a window)")
    parser.add_argument("--skip-long-paths", action="store_true", help="skip the long-path test")
    args = parser.parse_args()

    report: dict = {"created": datetime.now().isoformat(timespec="seconds"), "script": "windows_probe.py"}
    report["basic"] = probe_basic()
    if not args.skip_long_paths:
        report["long_paths"] = probe_long_paths()
    if args.onedrive:
        report["onedrive"] = probe_onedrive(args.onedrive)
    if args.hash_bench:
        report["hash_bench"] = probe_hash_bench(args.hash_bench, args.max_mb)
    if args.treeview:
        report["treeview"] = probe_treeview()
    if args.dpi:
        report["dpi"] = probe_dpi()

    OUT.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    text = scrub(json.dumps(report, indent=2, ensure_ascii=False))
    target = OUT / ("probe-%s.json" % stamp)
    target.write_text(text, encoding="utf-8")
    print(text)
    print("\nReport written to: " + scrub(str(target)))
    print("Read it before you share it. It contains counts and timings, no file names.")
    return 0


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())
