from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
from functools import lru_cache


def _powershell_value(script: str) -> str:
    if os.name != "nt":
        return ""
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            check=True,
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip().splitlines()[0].strip() if result.stdout.strip() else ""


@lru_cache(maxsize=1)
def get_hwid() -> str:
    values = {
        "platform": platform.system(),
        "machine": platform.machine(),
        "board": _powershell_value(
            "(Get-CimInstance Win32_BaseBoard | Select-Object -First 1 -ExpandProperty Product)"
        ),
        "bios": _powershell_value(
            "(Get-CimInstance Win32_BIOS | Select-Object -First 1 -ExpandProperty SerialNumber)"
        ),
        "disk": _powershell_value(
            "(Get-CimInstance Win32_DiskDrive | Where-Object {$_.SerialNumber} | "
            "Select-Object -First 1 -ExpandProperty SerialNumber)"
        ),
        "cpu": _powershell_value(
            "(Get-CimInstance Win32_Processor | Select-Object -First 1 -ExpandProperty ProcessorId)"
        ),
    }
    stable_values = {
        key: value.strip().casefold()
        for key, value in values.items()
        if value and value.strip() and value.strip().casefold() not in {"none", "default string", "to be filled by o.e.m."}
    }
    if not stable_values:
        raise RuntimeError("Unable to read a hardware identifier on this device.")
    canonical = json.dumps(stable_values, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(b"aio-tikauto-hwid:v1:" + canonical).hexdigest()
