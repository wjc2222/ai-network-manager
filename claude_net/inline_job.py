"""Each embedded site owns a private Windows job, including its browser children."""
import os
import re
import secrets
import time


JOB_ENV = "AINET_INLINE_JOB"
OWNER_ENV = "AINET_INLINE_OWNER"


def owner_key(owner):
    pid, created = owner
    return f"{pid}:{created!r}"


def _prefix(pid):
    return f"Local\\AINetInline-{pid}-"


def join_job(name, parent_pid):
    import win32api, win32job

    if not re.fullmatch(re.escape(_prefix(parent_pid)) + "[0-9a-f]{32}", name):
        raise ValueError("内嵌网页进程标识无效。")
    handle = win32job.OpenJobObject(win32job.JOB_OBJECT_ASSIGN_PROCESS, False, name)
    try:
        win32job.AssignProcessToJobObject(handle, win32api.GetCurrentProcess())
    finally:
        handle.Close()


class InlineJob:
    def __init__(self):
        import ctypes
        from ctypes import wintypes
        import pywintypes, win32job

        self.name = _prefix(os.getpid()) + secrets.token_hex(16)
        create = ctypes.WinDLL("kernel32", use_last_error=True).CreateJobObjectW
        create.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
        create.restype = wintypes.HANDLE
        ctypes.set_last_error(0)
        handle = create(None, self.name)
        error = ctypes.get_last_error()
        if not handle:
            raise ctypes.WinError(error)
        handle = pywintypes.HANDLE(handle)
        try:
            # CreateJobObjectW can return a pre-existing job. Never configure
            # or terminate it, even in the event of a name collision.
            if error == 183:  # ERROR_ALREADY_EXISTS
                raise FileExistsError("内嵌网页进程标识已在使用。")
            kind = win32job.JobObjectExtendedLimitInformation
            limits = win32job.QueryInformationJobObject(handle, kind)
            limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            win32job.SetInformationJobObject(handle, kind, limits)
        except Exception:
            handle.Close()
            raise
        self.handle = handle

    def active(self):
        import win32job
        return win32job.QueryInformationJobObject(
            self.handle, win32job.JobObjectBasicAccountingInformation)["ActiveProcesses"]

    def finish(self):
        """Called only after the launcher has exited. Keep the handle on failure."""
        import win32job
        if self.handle is None:
            return True
        if self.active():
            win32job.TerminateJobObject(self.handle, 1)
            deadline = time.monotonic() + 1.2
            while self.active():
                if time.monotonic() >= deadline:
                    return False
                time.sleep(0.02)
        self.handle.Close()
        self.handle = None
        return True
