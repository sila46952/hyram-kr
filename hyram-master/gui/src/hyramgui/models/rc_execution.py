"""Process-owned admission lock and cancellation for RC workers.

Only workers launched with this protocol are managed. No PID-based killing of
old/unrelated analyses; Windows Job Objects contain the worker's descendants.
"""
import json
import os
import threading
from pathlib import Path


def lock_path():
    return Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'HyRAM-KR' / 'rc-worker.lock'


class WorkerLock:
    def __init__(self, path=None):
        self.path = Path(path) if path else lock_path()
        self.stream = None

    def acquire(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.stream = self.path.open('a+b')
        if self.path.stat().st_size == 0:
            self.stream.write(b'0')
            self.stream.flush()
        self.stream.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.stream.close()
            self.stream = None
            return False
        return True

    def close(self):
        if self.stream:
            self.stream.close()  # OS releases lock even after forced termination.
            self.stream = None


def request_cancel(directory):
    directory = Path(directory)
    if not directory.is_dir() or (directory / 'structural_summary.json').exists():
        return False
    (directory / 'cancel.requested').touch()
    return True


def publish(directory, result):
    temporary = Path(directory) / 'structural_summary.json.tmp'
    temporary.write_text(json.dumps(result, indent=2, default=lambda v: v.item()),
                         encoding='utf-8')
    temporary.replace(Path(directory) / 'structural_summary.json')


def terminal(status, code):
    return dict(status=status, error_code=code, visualization_files=[])


class ProcessTree:
    """Must be created inside a dedicated RC worker, before it spawns children."""
    def __init__(self):
        self.handle = None
        if os.name == 'nt':
            import ctypes
            from ctypes import wintypes
            self.api = ctypes.WinDLL('kernel32', use_last_error=True)
            self.api.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
            self.api.CreateJobObjectW.restype = wintypes.HANDLE
            self.api.GetCurrentProcess.restype = wintypes.HANDLE
            self.api.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
            self.api.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
            self.api.CloseHandle.argtypes = (wintypes.HANDLE,)
            self.handle = self.api.CreateJobObjectW(None, None)
            if not self.handle:
                raise ctypes.WinError(ctypes.get_last_error())
            if not self.api.AssignProcessToJobObject(self.handle, self.api.GetCurrentProcess()):
                error = ctypes.WinError(ctypes.get_last_error())
                self.close()
                raise error
        else:
            # Bridge starts the dedicated worker in its own session.
            if os.getpgrp() != os.getpid():
                raise RuntimeError('RC worker requires a private process group')

    def terminate(self):
        if os.name == 'nt':
            if not self.api.TerminateJobObject(self.handle, 1):
                import ctypes
                raise ctypes.WinError(ctypes.get_last_error())
        else:
            import signal
            os.killpg(os.getpgrp(), signal.SIGKILL)

    def close(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None


def run_managed(directory, calculate, *, admission=None, tree_factory=ProcessTree):
    """Serialize heavy work; completion and cancellation cannot overwrite each other."""
    directory = Path(directory)
    admission = admission or WorkerLock()
    cancel = directory / 'cancel.requested'
    if cancel.exists():
        publish(directory, terminal('CANCELED', 'USER_CANCELED'))
        return
    if not admission.acquire():
        publish(directory, terminal('BUSY', 'STRUCTURAL_WORKER_ALREADY_RUNNING'))
        return
    stop = threading.Event()
    guard = threading.Lock()
    tree = None
    watcher = None
    try:
        tree = tree_factory()

        def watch():
            while not stop.wait(0.2):
                if cancel.exists():
                    with guard:
                        if stop.is_set():
                            return
                        try:
                            publish(directory, terminal('CANCELED', 'USER_CANCELED'))
                        finally:
                            # Even a full/unavailable output disk must not defeat cancellation.
                            tree.terminate()  # Contains material-history pool children too.
                    return

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        if cancel.exists():
            result = terminal('CANCELED', 'USER_CANCELED')
        else:
            result = calculate()
        with guard:
            if cancel.exists():
                result = terminal('CANCELED', 'USER_CANCELED')
            publish(directory, result)
            stop.set()
    except Exception as exc:
        import traceback
        traceback.print_exc()
        with guard:
            result = terminal('CANCELED', 'USER_CANCELED') if cancel.exists() else dict(
                terminal('FAIL', 'STRUCTURAL_WORKER_FAILURE'), warnings=[str(exc)])
            publish(directory, result)
            stop.set()
    finally:
        stop.set()
        if watcher:
            watcher.join()
        if tree:
            tree.close()
        admission.close()
