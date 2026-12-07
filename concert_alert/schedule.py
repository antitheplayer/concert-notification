"""Windows scheduled task via schtasks.exe + task XML.

Uses schtasks.exe instead of PowerShell's ScheduledTasks module because that module
needs a working CIM/WMI service, which is broken on some machines
("Cannot connect to CIM server"). The XML lets us set what schtasks' flags can't:
working directory, start-when-available (catch up after sleep), battery behaviour.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

TASK_NAME = "ConcertNotification"


def windowless_python() -> str:
    """pythonw.exe next to the running interpreter (no console window), else python itself."""
    exe = Path(sys.executable)
    for name in ("pythonw.exe", "pyw.exe"):
        cand = exe.with_name(name)
        if cand.exists():
            return str(cand)
    return str(exe)


def task_xml(python: str, workdir: str, config_path: str, every_hours: int = 6,
             start: datetime | None = None) -> str:
    start = (start or datetime.now() + timedelta(minutes=2)).replace(microsecond=0)
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Concert alerts from Spotify taste (github.com/antitheplayer/concert-notification)</Description>
  </RegistrationInfo>
  <Triggers>
    <TimeTrigger>
      <Repetition>
        <Interval>PT{every_hours}H</Interval>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>
      <StartBoundary>{start.isoformat()}</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable>
    <ExecutionTimeLimit>PT1H</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(python)}</Command>
      <Arguments>-m concert_alert -c "{escape(config_path)}" run</Arguments>
      <WorkingDirectory>{escape(workdir)}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def _schtasks(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["schtasks", *args], capture_output=True, text=True)


def install(config_path: Path, every_hours: int = 6) -> None:
    if sys.platform != "win32":
        raise SystemExit("install-schedule is for Windows; on Linux/macOS use cron (see README).")
    workdir = str(Path(__file__).resolve().parent.parent)  # the repo folder (contains concert_alert/)
    xml = task_xml(windowless_python(), workdir, str(config_path.resolve()), every_hours)
    with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False, encoding="utf-16") as f:
        f.write(xml)
    res = _schtasks("/Create", "/TN", TASK_NAME, "/XML", f.name, "/F")
    Path(f.name).unlink(missing_ok=True)
    if res.returncode != 0:
        raise SystemExit(f"schtasks failed:\n{res.stdout}{res.stderr}")
    print(f"Scheduled '{TASK_NAME}': every {every_hours} h, first run in ~2 minutes.")
    print(f"  python:  {windowless_python()}\n  folder:  {workdir}")
    print("Output goes to run.log in that folder. Check status with:  py -m concert_alert schedule-status")


def status() -> None:
    res = _schtasks("/Query", "/TN", TASK_NAME, "/V", "/FO", "LIST")
    if res.returncode != 0:
        print(f"No scheduled task '{TASK_NAME}' found.")
        return
    keep = ("Status", "Next Run Time", "Last Run Time", "Last Result")
    for line in res.stdout.splitlines():
        if line.split(":", 1)[0].strip() in keep:
            print(line)
    print("(Last Result 0 = success, 267009 = still running, 267011 = has not run yet)")


def uninstall() -> None:
    res = _schtasks("/Delete", "/TN", TASK_NAME, "/F")
    print(res.stdout or res.stderr)
