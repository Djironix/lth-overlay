"""Windows specifika: langas virš iRacing, pelė kiaurai, be fokuso, prioritetas.

Ne Windows sistemose (testai, peržiūra) visos funkcijos nieko nedaro.

Antivirusams draugiškas sprendimas: jokių žemo lygio klaviatūros „hook'ų“
(dažnas klaidingo pavojaus šaltinis) - karštas klavišas registruojamas
standartiniu RegisterHotKey.
"""
from __future__ import annotations

import ctypes
import os
import sys

IS_WIN = sys.platform == "win32"

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
HWND_TOPMOST = -1
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_NOOWNERZORDER = 0x0001, 0x0002, 0x0010, 0x0200
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x0001, 0x0002, 0x0004, 0x4000

if IS_WIN:
    from ctypes import wintypes

    _u32 = ctypes.windll.user32
    _k32 = ctypes.windll.kernel32
    _GetLong = getattr(_u32, "GetWindowLongPtrW", _u32.GetWindowLongW)
    _SetLong = getattr(_u32, "SetWindowLongPtrW", _u32.SetWindowLongW)
    _GetLong.restype = ctypes.c_ssize_t
    _GetLong.argtypes = (wintypes.HWND, ctypes.c_int)
    _SetLong.restype = ctypes.c_ssize_t
    _SetLong.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
    _u32.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_uint)
    # Savos kopijos su pilnais tipais: ctypes.windll funkcijų objektai bendri visai programai (jų argtypes keičia
    # ir kiti moduliai), o 64 bitų rankenos be argtypes nukerpamos iki 32 bitų.
    _kx = ctypes.WinDLL("kernel32", use_last_error=True)
    _ux = ctypes.WinDLL("user32", use_last_error=True)
    _H, _DW, _BOOL = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL
    for _f, _res, _args in (
            (_kx.GetCurrentProcess, _H, ()),
            (_kx.GetCurrentThread, _H, ()),
            (_kx.CloseHandle, _BOOL, (_H,)),
            (_kx.CreateMutexW, _H, (ctypes.c_void_p, _BOOL, wintypes.LPCWSTR)),
            (_kx.OpenProcess, _H, (_DW, _BOOL, _DW)),
            (_kx.TerminateProcess, _BOOL, (_H, wintypes.UINT)),
            (_kx.GetProcessHandleCount, _BOOL, (_H, ctypes.POINTER(_DW))),
            (_kx.K32GetProcessMemoryInfo, _BOOL, (_H, ctypes.c_void_p, _DW)),
            (_kx.SetPriorityClass, _BOOL, (_H, _DW)),
            (_kx.GetPriorityClass, _DW, (_H,)),
            (_kx.SetThreadPriority, _BOOL, (_H, ctypes.c_int)),
            (_kx.GetThreadPriority, ctypes.c_int, (_H,)),
            (_kx.CreateToolhelp32Snapshot, _H, (_DW, _DW)),
            (_kx.Process32FirstW, _BOOL, (_H, ctypes.c_void_p)),
            (_kx.Process32NextW, _BOOL, (_H, ctypes.c_void_p)),
            (_kx.CreateJobObjectW, _H, (ctypes.c_void_p, wintypes.LPCWSTR)),
            (_kx.SetInformationJobObject, _BOOL, (_H, ctypes.c_int, ctypes.c_void_p, _DW)),
            (_kx.AssignProcessToJobObject, _BOOL, (_H, _H)),
            (_kx.GetTickCount64, ctypes.c_ulonglong, ()),
            (_ux.GetGuiResources, _DW, (_H, _DW))):
        _f.restype, _f.argtypes = _res, _args

    class _PMC(ctypes.Structure):  # PROCESS_MEMORY_COUNTERS_EX
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
                    ("PrivateUsage", ctypes.c_size_t)]

    class _PE32(ctypes.Structure):  # PROCESSENTRY32W
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("pid", wintypes.DWORD),
                    ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                    ("parent", wintypes.DWORD), ("prio", ctypes.c_long), ("flags", wintypes.DWORD),
                    ("exe", ctypes.c_wchar * 260)]

    class _JobLimits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD), ("IoInfo", ctypes.c_ulonglong * 6),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


def _hwnd(widget) -> int:
    return int(widget.winId())


def make_overlay(widget, click_through: bool = True):
    """Langas: be fokuso, ne užduočių juostoje, visada viršuje, (ne)praleidžia pelę."""
    if not IS_WIN:
        return
    h = _hwnd(widget)
    ex = _GetLong(h, GWL_EXSTYLE)
    ex |= WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_LAYERED
    if click_through:
        ex |= WS_EX_TRANSPARENT
    else:
        ex &= ~WS_EX_TRANSPARENT
    _SetLong(h, GWL_EXSTYLE, ex)
    keep_on_top(widget)


def set_click_through(widget, enabled: bool):
    if not IS_WIN:
        return
    h = _hwnd(widget)
    ex = _GetLong(h, GWL_EXSTYLE)
    ex = (ex | WS_EX_TRANSPARENT) if enabled else (ex & ~WS_EX_TRANSPARENT)
    _SetLong(h, GWL_EXSTYLE, ex)


def keep_on_top(widget):
    """Pigus kvietimas: grąžina langą į viršų, jei iRacing jį uždengė."""
    if not IS_WIN:
        return
    _u32.SetWindowPos(_hwnd(widget), HWND_TOPMOST, 0, 0, 0, 0,
                      SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER)


def register_hotkey(hotkey_id: int, mods: int, vk: int) -> bool:
    if not IS_WIN:
        return False
    return bool(_u32.RegisterHotKey(None, hotkey_id, mods | MOD_NOREPEAT, vk))


def unregister_hotkey(hotkey_id: int):
    if IS_WIN:
        _u32.UnregisterHotKey(None, hotkey_id)


def hotkey_from_msg(message) -> int | None:
    """Iš Qt native įvykio ištraukia WM_HOTKEY id."""
    if not IS_WIN:
        return None
    try:
        msg = wintypes.MSG.from_address(int(message))
    except (TypeError, ValueError):
        return None
    if msg.message == WM_HOTKEY:
        return int(msg.wParam)
    if _SHOW_MSG and msg.message == _SHOW_MSG:
        return SHOW_REQUEST
    if _QUIT_MSG and msg.message == _QUIT_MSG and int(msg.wParam or 0) == os.getpid():
        return QUIT_REQUEST
    return None


# ---- antras paleidimas: paprašom jau veikiančios programos atidaryti Control Center ----
SHOW_REQUEST = -1
QUIT_REQUEST = -2  # kita (naujesnė) kopija prašo užsidaryti; wParam = mūsų pid
_SHOW_MSG = 0
_QUIT_MSG = 0
if IS_WIN:
    try:
        _SHOW_MSG = int(_u32.RegisterWindowMessageW("LTHOverlays.ShowControlCenter"))
        _QUIT_MSG = int(_u32.RegisterWindowMessageW("LTHOverlays.Quit"))
    except (AttributeError, OSError):
        _SHOW_MSG = _QUIT_MSG = 0


def request_quit(pid: int) -> bool:
    """Paprašo kitos LTH Overlays kopijos (0.8.3+) tvarkingai užsidaryti."""
    if not IS_WIN or not _QUIT_MSG:
        return False
    return bool(_u32.PostMessageW(0xFFFF, _QUIT_MSG, int(pid), 0))


def install_root(image: str) -> str | None:
    """<diegimas>\\python\\pythonw.exe -> <diegimas>, jei šalia yra LTH Overlays.exe ir app\\run.py."""
    py = os.path.dirname(image)
    if os.path.basename(py).lower() != "python" or os.path.basename(image).lower() != "pythonw.exe":
        return None
    root = os.path.dirname(py)
    if os.path.isfile(os.path.join(root, "LTH Overlays.exe")) and os.path.isfile(os.path.join(root, "app", "run.py")):
        return root
    return None


def lth_processes() -> list:
    """Kitos veikiančios LTH Overlays kopijos: [(pid, diegimo aplankas)]. Tik skaito procesų kelius."""
    if not IS_WIN:
        return []
    out = []
    try:
        arr = (wintypes.DWORD * 4096)()
        needed = wintypes.DWORD(0)
        if not _k32.K32EnumProcesses(arr, ctypes.sizeof(arr), ctypes.byref(needed)):
            return []
        me = os.getpid()
        _k32.OpenProcess.restype = wintypes.HANDLE
        for pid in arr[:needed.value // ctypes.sizeof(wintypes.DWORD)]:
            if not pid or pid == me:
                continue
            h = _k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                continue
            try:
                buf = ctypes.create_unicode_buffer(1024)
                size = wintypes.DWORD(len(buf))
                if _k32.QueryFullProcessImageNameW(wintypes.HANDLE(h), 0, buf, ctypes.byref(size)):
                    root = install_root(buf.value)
                    if root:
                        out.append((int(pid), root))
            finally:
                _k32.CloseHandle(wintypes.HANDLE(h))
    except (AttributeError, OSError):
        return out
    return out


def end_process(pid: int) -> bool:
    """Uždaro seną LTH Overlays kopiją (tik lth_processes() rastą)."""
    if not IS_WIN:
        return False
    _k32.OpenProcess.restype = wintypes.HANDLE
    h = _k32.OpenProcess(0x0001 | 0x00100000, False, int(pid))  # PROCESS_TERMINATE | SYNCHRONIZE
    if not h:
        return False
    try:
        ok = bool(_k32.TerminateProcess(wintypes.HANDLE(h), 0))
        _k32.WaitForSingleObject(wintypes.HANDLE(h), 3000)
        return ok
    finally:
        _k32.CloseHandle(wintypes.HANDLE(h))


# ---- iRacing pit komandos (oficialus iRacing SDK broadcast pranešimas) ----
PIT_CLEAR, PIT_WS, PIT_FUEL, PIT_LF, PIT_RF, PIT_LR, PIT_RR, PIT_CLEAR_TIRES, PIT_FR, PIT_CLEAR_WS, PIT_CLEAR_FR, \
    PIT_CLEAR_FUEL = range(12)
_IRSDK_MSG = 0


def pit_command(mode: int, value: int = 0) -> bool:
    """Siunčia iRacing pit komandą (kaip black box). value: litrai kurui, kPa padangoms (0 = nekeisti)."""
    global _IRSDK_MSG
    if not IS_WIN:
        return False
    if not _IRSDK_MSG:
        _IRSDK_MSG = int(_u32.RegisterWindowMessageW("IRSDK_BROADCASTMSG"))
    BROADCAST_PIT = 9
    return bool(_u32.SendNotifyMessageW(0xFFFF, _IRSDK_MSG, BROADCAST_PIT | (int(mode) << 16), int(value) & 0xFFFF))


def request_show_running_instance() -> bool:
    if not IS_WIN or not _SHOW_MSG:
        return False
    HWND_BROADCAST = 0xFFFF
    return bool(_u32.PostMessageW(HWND_BROADCAST, _SHOW_MSG, 0, 0))


def parse_hotkey(text: str):
    """"Ctrl+Shift+E" -> (modifikatoriai, virtualus klavišas) arba None."""
    if not text:
        return None
    mods, vk = 0, None
    for part in [x.strip().lower() for x in text.split("+") if x.strip()]:
        if part in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif part == "shift":
            mods |= MOD_SHIFT
        elif part == "alt":
            mods |= MOD_ALT
        elif len(part) == 1 and (part.isalpha() or part.isdigit()):
            vk = ord(part.upper())
        elif part.startswith("f") and part[1:].isdigit() and 1 <= int(part[1:]) <= 12:
            vk = 0x6F + int(part[1:])
        else:
            return None
    if vk is None or not mods:
        return None
    return mods, vk


def single_instance(name: str):
    """Grąžina rankenėlę, jei tai vienintelė programa; None - jei jau veikia."""
    if not IS_WIN:
        return object()
    h = _kx.CreateMutexW(None, False, name)
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS (windll.GetLastError() gali būti jau perrašytas)
        if h:
            _kx.CloseHandle(h)  # kitaip mūsų rankenėlė laikytų mutex'ą gyvą ir po kito proceso išėjimo
        return None
    return h


# ---- paleidimas kartu su Windows ----
# Standartinis HKCU\...\Run įrašas (taip daro Discord, Steam, OneDrive). Anksčiau rašėm
# .vbs į Startup aplanką - antivirusai tokius skriptus dažnai laiko įtartinais, todėl
# senas failas ištrinamas (migracija).
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "LTH Overlays"


def _legacy_startup_file() -> str | None:
    base = os.environ.get("APPDATA")
    if not IS_WIN or not base:
        return None
    return os.path.join(base, "Microsoft", "Windows", "Start Menu", "Programs", "Startup", "LTH Overlays.vbs")


def _remove_legacy() -> bool:
    """Ištrina seną .vbs. Grąžina True, jei jis buvo (t. y. autostart buvo įjungtas)."""
    p = _legacy_startup_file()
    if p and os.path.exists(p):
        try:
            os.remove(p)
        except OSError:
            pass
        return True
    return False


def is_packaged() -> bool:
    """Ar paleista iš Microsoft Store (MSIX) paketo. Tada paleidimą su Windows valdo pati Windows
    (Settings > Apps > Startup), o registro Run įrašai paketui neveikia."""
    if not IS_WIN:
        return False
    try:
        n = ctypes.c_uint32(0)
        rc = ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(n), None)
        return rc != 15700  # APPMODEL_ERROR_NO_PACKAGE
    except (AttributeError, OSError):
        return False


def autostart_enabled() -> bool:
    if not IS_WIN:
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_VALUE)
            return True
    except OSError:
        return False


def set_autostart(enabled: bool, exe: str | None) -> bool:
    """Įjungia / išjungia paleidimą kartu su Windows. Programa pati laukia iRacing."""
    if not IS_WIN:
        return False
    import winreg
    _remove_legacy()
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if enabled:
                if not exe:
                    return False
                winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ, f'"{exe}" --autostart')
            else:
                try:
                    winreg.DeleteValue(k, RUN_VALUE)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False


def autostart_target() -> str | None:
    """Kurią .exe paleidžia Windows (Run įrašas), arba None."""
    if not IS_WIN:
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            val = str(winreg.QueryValueEx(k, RUN_VALUE)[0] or "")
    except OSError:
        return None
    return parse_run_value(val)


def parse_run_value(val: str) -> str | None:
    val = val.strip()
    if val.startswith('"'):
        end = val.find('"', 1)
        return val[1:end] if end > 1 else None
    return val.split(" --", 1)[0].strip() or None


def migrate_autostart(exe: str | None) -> None:
    """Senas .vbs -> registro įrašas (tik jei vartotojas jį buvo įsijungęs)."""
    if _remove_legacy() and exe:
        set_autostart(True, exe)


# ---- našumo matavimas (be psutil) ----
class ProcStats:
    def __init__(self):
        import time
        self._time = time
        self._last = None

    def sample(self):
        """(CPU % vieno branduolio, RAM MB) nuo paskutinio kvietimo."""
        t = self._time.perf_counter()
        cpu = self._cpu_seconds()
        out_cpu = 0.0
        if self._last is not None:
            dt = t - self._last[0]
            if dt > 0:
                out_cpu = (cpu - self._last[1]) / dt * 100.0
        self._last = (t, cpu)
        return out_cpu, self._rss_mb()

    @staticmethod
    def _cpu_seconds():
        import os
        tms = os.times()
        return tms.user + tms.system

    @staticmethod
    def _rss_mb():
        if IS_WIN:
            return _private_mb(_kx.GetCurrentProcess())
        try:
            with open("/proc/self/statm") as f:
                import os
                return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1048576
        except OSError:
            return 0.0


class SystemStats:
    """Viso kompiuterio apkrova (be admin teisių, be papildomų paketų):
    CPU % (GetSystemTimes), RAM (GlobalMemoryStatusEx), GPU 3D % ir VRAM (Windows PDH skaitikliai,
    tie patys, kuriuos rodo Task Manager). Ko nepavyksta nuskaityti - None."""

    def __init__(self):
        self._cpu_last = None
        self._pdh = None
        self._pdh_failed = False

    # ---- CPU ----
    def cpu(self):
        t = self._cpu_times()
        if t is None:
            return None
        idle, total = t
        out = None
        if self._cpu_last is not None:
            di, dt = idle - self._cpu_last[0], total - self._cpu_last[1]
            if dt > 0:
                out = max(0.0, min(100.0, (1.0 - di / dt) * 100.0))
        self._cpu_last = (idle, total)
        return out

    @staticmethod
    def _cpu_times():
        if IS_WIN:
            ft = [wintypes.FILETIME() for _ in range(3)]
            if not _k32.GetSystemTimes(ctypes.byref(ft[0]), ctypes.byref(ft[1]), ctypes.byref(ft[2])):
                return None
            v = [(f.dwHighDateTime << 32) | f.dwLowDateTime for f in ft]
            return v[0], v[1] + v[2]  # kernel laikas jau apima idle
        try:
            with open("/proc/stat") as fh:
                parts = [float(x) for x in fh.readline().split()[1:]]
            idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
            return idle, sum(parts)
        except (OSError, ValueError, IndexError):
            return None

    # ---- RAM ----
    @staticmethod
    def ram():
        """(naudojama GB, viso GB, %)"""
        if IS_WIN:
            class MS(ctypes.Structure):
                _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            ms = MS()
            ms.dwLength = ctypes.sizeof(MS)
            if not _k32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                return None
            tot = ms.ullTotalPhys / 2 ** 30
            used = (ms.ullTotalPhys - ms.ullAvailPhys) / 2 ** 30
            return used, tot, used / tot * 100 if tot else 0.0
        try:
            info = {}
            with open("/proc/meminfo") as fh:
                for line in fh:
                    k, v = line.split(":", 1)
                    info[k] = float(v.split()[0]) / 2 ** 20
            tot, avail = info["MemTotal"], info.get("MemAvailable", info.get("MemFree", 0))
            return tot - avail, tot, (tot - avail) / tot * 100 if tot else 0.0
        except (OSError, ValueError, KeyError):
            return None

    # ---- GPU (PDH) ----
    def gpu(self):
        """(3D apkrova %, naudojama VRAM GB) arba None."""
        if not IS_WIN or self._pdh_failed:
            return None
        try:
            if self._pdh is None:
                self._pdh_open()
            pdh, q, c_util, c_mem = self._pdh
            if pdh.PdhCollectQueryData(q) != 0:
                return None
            util = self._sum(pdh, c_util)
            mem = self._sum(pdh, c_mem, large=True) if c_mem else None
            if util is None:
                return None
            return min(100.0, util), (mem / 2 ** 30 if mem is not None else None)
        except (OSError, AttributeError, ValueError):
            self._pdh_failed = True
            return None

    def _pdh_open(self):
        pdh = ctypes.windll.pdh
        q = ctypes.c_void_p()
        if pdh.PdhOpenQueryW(None, None, ctypes.byref(q)) != 0:
            raise OSError("PdhOpenQuery")
        c_util = ctypes.c_void_p()
        if pdh.PdhAddEnglishCounterW(q, "\\GPU Engine(*engtype_3D)\\Utilization Percentage", None,
                                     ctypes.byref(c_util)) != 0:
            raise OSError("no GPU counters")
        c_mem = ctypes.c_void_p()
        if pdh.PdhAddEnglishCounterW(q, "\\GPU Adapter Memory(*)\\Dedicated Usage", None, ctypes.byref(c_mem)) != 0:
            c_mem = None
        pdh.PdhCollectQueryData(q)  # pirmas matavimas - bazė
        self._pdh = (pdh, q, c_util, c_mem)

    @staticmethod
    def _sum(pdh, counter, large=False):
        PDH_FMT_DOUBLE, PDH_FMT_LARGE, PDH_MORE_DATA = 0x200, 0x400, 0x800007D2

        class VAL(ctypes.Structure):
            _fields_ = [("CStatus", wintypes.DWORD), ("pad", wintypes.DWORD), ("value", ctypes.c_double)]

        class VAL_L(ctypes.Structure):
            _fields_ = [("CStatus", wintypes.DWORD), ("pad", wintypes.DWORD), ("value", ctypes.c_longlong)]

        class ITEM(ctypes.Structure):
            _fields_ = [("szName", ctypes.c_wchar_p), ("FmtValue", VAL_L if large else VAL)]

        size = wintypes.DWORD(0)
        count = wintypes.DWORD(0)
        fmt = PDH_FMT_LARGE if large else PDH_FMT_DOUBLE
        r = pdh.PdhGetFormattedCounterArrayW(counter, fmt, ctypes.byref(size), ctypes.byref(count), None)
        if (r & 0xFFFFFFFF) != PDH_MORE_DATA or size.value == 0:
            return None
        buf = (ctypes.c_byte * size.value)()
        r = pdh.PdhGetFormattedCounterArrayW(counter, fmt, ctypes.byref(size), ctypes.byref(count), buf)
        if r != 0:
            return None
        items = ctypes.cast(buf, ctypes.POINTER(ITEM))
        per = {}  # vaizdo plokštė (luid) -> suma; kelios plokštės (integruota + atskira) nesumuojamos
        for i in range(count.value):
            it = items[i]
            if it.FmtValue.CStatus in (0, 1):  # PDH_CSTATUS_VALID_DATA / NEW_DATA
                key = adapter_key(it.szName or "")
                per[key] = per.get(key, 0.0) + float(it.FmtValue.value)
        return max(per.values()) if per else 0.0


def adapter_key(instance: str) -> str:
    """„pid_1234_luid_0x00000000_0x0000D1F2_phys_0_eng_0_engtype_3D“ -> „0x00000000_0x0000D1F2“."""
    import re
    m = re.search(r"luid_(0x[0-9A-Fa-f]+_0x[0-9A-Fa-f]+)", instance)
    return m.group(1) if m else instance


def raise_reader_thread() -> bool:
    """Telemetrijos skaitymo gija: programos prioritetas žemas, bet ši gija (vos keli % vieno branduolio) turi
    pabusti laiku, kitaip, kai žaidimas apkrauna procesorių, praleidžiami kadrai ir Inputs kreivė trūkčioja."""
    if not IS_WIN:
        return False
    try:
        return bool(_kx.SetThreadPriority(_kx.GetCurrentThread(), 2))  # THREAD_PRIORITY_HIGHEST
    except OSError:
        return False


def set_low_priority(on: bool) -> bool:
    """Programos prioritetas Windows'e: Below normal (rekomenduojama) arba Normal.
    iRacing visada gauna procesorių pirmas - mūsų trumpi darbo šuoliai jam netrukdo. Admin teisių nereikia."""
    if not IS_WIN:
        return False
    BELOW_NORMAL, NORMAL = 0x00004000, 0x00000020
    try:
        return bool(_kx.SetPriorityClass(_kx.GetCurrentProcess(), BELOW_NORMAL if on else NORMAL))
    except OSError:
        return False


# ---- apsauga (guard.py): kiek resursų naudojam, atminties riba, tikras išėjimas ----
def _private_mb(handle) -> float:
    pmc = _PMC()
    pmc.cb = ctypes.sizeof(_PMC)
    return pmc.PrivateUsage / 1048576 if _kx.K32GetProcessMemoryInfo(handle, ctypes.byref(pmc), pmc.cb) else 0.0


def resources() -> dict:
    """Šio proceso resursai: mem_mb, gdi, user, handles. Ko nepavyko sužinoti - 0 (riba tada nesuveikia)."""
    out = {"mem_mb": 0.0, "gdi": 0, "user": 0, "handles": 0}
    try:
        if not IS_WIN:
            out["mem_mb"] = ProcStats._rss_mb()
            return out
        me = _kx.GetCurrentProcess()
        out["mem_mb"] = _private_mb(me)
        out["gdi"], out["user"] = int(_ux.GetGuiResources(me, 0)), int(_ux.GetGuiResources(me, 1))
        n = wintypes.DWORD(0)
        if _kx.GetProcessHandleCount(me, ctypes.byref(n)):
            out["handles"] = int(n.value)
    except (AttributeError, OSError, ValueError):
        pass
    return out


def children_mb(exe: str) -> float:
    """Mūsų paleistų exe procesų (ir jų vaikų) atmintis, MB. WebEngine pagalbininkai - atskiri procesai."""
    if not IS_WIN:
        return 0.0
    snap = None
    try:
        snap = _kx.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
        if not snap or snap == wintypes.HANDLE(-1).value:
            snap = None
            return 0.0
        procs, e = {}, _PE32()
        e.dwSize = ctypes.sizeof(_PE32)
        ok = _kx.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            procs[int(e.pid)] = (int(e.parent), e.exe.lower())
            ok = _kx.Process32NextW(snap, ctypes.byref(e))
        total, me = 0.0, os.getpid()
        for pid, (parent, name) in procs.items():
            if name != exe.lower() or not (parent == me or procs.get(parent, (0, ""))[0] == me):
                continue
            h = _kx.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if h:
                total += _private_mb(h)
                _kx.CloseHandle(h)
        return total
    except (AttributeError, OSError, ValueError):
        return 0.0
    finally:
        if snap:
            _kx.CloseHandle(snap)


def commit_free_mb() -> float | None:
    """Kiek atminties (RAM + puslapiavimo failas) Windows dar gali duoti visoms programoms. None - nežinoma."""
    if not IS_WIN:
        return None

    class MS(ctypes.Structure):
        _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD)] + [
            (n, ctypes.c_ulonglong) for n in ("TotalPhys", "AvailPhys", "TotalPageFile", "AvailPageFile",
                                              "TotalVirtual", "AvailVirtual", "AvailExtendedVirtual")]
    try:
        ms = MS()
        ms.dwLength = ctypes.sizeof(MS)
        return ms.AvailPageFile / 1048576 if _kx.GlobalMemoryStatusEx(ctypes.byref(ms)) else None
    except (AttributeError, OSError):
        return None


_job = None  # rankena laikoma iki proceso pabaigos


def limit_own_memory(mb: int) -> bool:
    """Atsarginė riba: Windows neduos šiam procesui daugiau nei mb atminties (nepavyks malloc mums, ne žaidimui).
    Vaikai (OBS, atnaujinta programa, WebEngine) į ribą nepatenka - SILENT_BREAKAWAY_OK. Veikia ir jei procesas jau
    yra kitame job'e (Windows 8+). Nepavyko - tiesiog lieka be ribos."""
    global _job
    if not IS_WIN or _job is not None:
        return _job is not None
    PROCESS_MEMORY, SILENT_BREAKAWAY_OK, EXTENDED_LIMIT = 0x100, 0x1000, 9
    job = None
    try:
        job = _kx.CreateJobObjectW(None, None)
        if not job:
            return False
        lim = _JobLimits()
        lim.LimitFlags = PROCESS_MEMORY | SILENT_BREAKAWAY_OK
        lim.ProcessMemoryLimit = int(mb) * 1048576
        if (_kx.SetInformationJobObject(job, EXTENDED_LIMIT, ctypes.byref(lim), ctypes.sizeof(lim))
                and _kx.AssignProcessToJobObject(job, _kx.GetCurrentProcess())):
            _job = job
            return True
    except (AttributeError, OSError, ValueError):
        pass
    if job:
        _kx.CloseHandle(job)
    return False


def boot_id() -> int:
    """Kada įsijungė kompiuteris (Unix laikas, s). Skirtinga reikšmė (> 60 s) - nuo tada buvo perkrautas."""
    import time
    try:
        if IS_WIN:
            return int(time.time() - _kx.GetTickCount64() / 1000)
        with open("/proc/uptime") as fh:
            return int(time.time() - float(fh.read().split()[0]))
    except (AttributeError, OSError, ValueError, IndexError):
        return 0


def kill_self(code: int = 0):
    """Procesas baigiasi čia pat: be Python / Qt / DLL pabaigos kodo, kuris galėtų užstrigti."""
    if IS_WIN:
        try:
            _kx.TerminateProcess(_kx.GetCurrentProcess(), code & 0xFFFFFFFF)
        except (AttributeError, OSError):
            pass
    os._exit(code)
