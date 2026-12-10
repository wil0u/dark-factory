"""Process supervisor used by source and frozen builds; stdout belongs exclusively to the child."""

from __future__ import annotations

import base64
import json
import os
import signal
import subprocess
import sys
import threading
import time


def windows_job():
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [
            ("process_time", ctypes.c_int64),
            ("job_time", ctypes.c_int64),
            ("flags", wintypes.DWORD),
            ("min_working_set", ctypes.c_size_t),
            ("max_working_set", ctypes.c_size_t),
            ("active_processes", wintypes.DWORD),
            ("affinity", ctypes.c_size_t),
            ("priority", wintypes.DWORD),
            ("scheduling", wintypes.DWORD),
        ]

    class IO(ctypes.Structure):
        _fields_ = [
            (name, ctypes.c_uint64)
            for name in ("read_ops", "write_ops", "other_ops", "read_bytes", "write_bytes", "other_bytes")
        ]

    class Extended(ctypes.Structure):
        _fields_ = [
            ("basic", Basic),
            ("io", IO),
            ("process_memory", ctypes.c_size_t),
            ("job_memory", ctypes.c_size_t),
            ("peak_process", ctypes.c_size_t),
            ("peak_job", ctypes.c_size_t),
        ]

    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    api.CreateJobObjectW.restype = wintypes.HANDLE
    api.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    api.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    api.GetCurrentProcess.restype = wintypes.HANDLE
    job = api.CreateJobObjectW(None, None)
    info = Extended()
    info.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not job or not api.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        raise OSError("Cannot create local process job")
    if not api.AssignProcessToJobObject(job, api.GetCurrentProcess()):
        raise OSError("Cannot assign local process job")
    # Keep the handle open until process exit. Windows then kills all descendants.
    return api, job


def main(payload):
    options = json.loads(base64.b64decode(payload))
    command, parent = options["command"], options["owner_pid"]
    job = windows_job() if os.name == "nt" else None
    parent_handle = None
    if job:
        from ctypes import wintypes

        api = job[0]
        api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        api.OpenProcess.restype = wintypes.HANDLE
        api.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        parent_handle = api.OpenProcess(0x00100000, False, parent)  # SYNCHRONIZE
        if not parent_handle:
            raise OSError("Cannot monitor local process owner")

    def monitor():
        if job:
            job[0].WaitForSingleObject(parent_handle, 0xFFFFFFFF)
            os._exit(137)
        while os.getppid() == parent:
            time.sleep(0.25)
        os.killpg(os.getpgrp(), signal.SIGKILL)

    threading.Thread(target=monitor, daemon=True).start()
    try:
        result = subprocess.run(
            command,
            stdin=sys.stdin.buffer,
            stdout=sys.stdout.buffer,
            stderr=sys.stderr.buffer,
            creationflags=subprocess.CREATE_NO_WINDOW if job else 0,
        )
        return result.returncode
    finally:
        if not job:
            # Also remove background descendants after an ordinary command exits.
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            os.killpg(os.getpgrp(), signal.SIGTERM)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
