"""Read-only process health; absence is distinct from slow progress."""
import os
import re
import time
from pathlib import Path


def progress_note(log_path):
    if not log_path:
        return ''
    try:
        path = Path(log_path)
        age = max(0, time.time() - path.stat().st_mtime)
        with path.open('rb') as stream:
            stream.seek(max(0, path.stat().st_size - 4096))
            tail = stream.read().decode('utf-8', errors='replace')
        batches = re.findall(r'Material history: (\d+)/(\d+) time steps stored', tail)
        detail = f' · 재료 시간이력 {batches[-1][0]}/{batches[-1][1]}' if batches else ''
        if age > 180:
            detail += f' · 최근 진행 기록 갱신 {int(age)}초 전(지연 여부 확인 필요)'
        return detail
    except OSError:
        return ''


def worker_alive(pid):
    if not pid:
        return None
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        api = ctypes.WinDLL('kernel32', use_last_error=True)
        api.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        api.OpenProcess.restype = wintypes.HANDLE
        api.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        api.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = api.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return False if ctypes.get_last_error() == 87 else None
        try:
            code = wintypes.DWORD()
            return code.value == 259 if api.GetExitCodeProcess(handle, ctypes.byref(code)) else None
        finally:
            api.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return None
