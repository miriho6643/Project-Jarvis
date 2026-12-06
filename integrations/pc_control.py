import os
import shutil
import subprocess
import sys


def get_system_status():
    return {
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "cwd": os.getcwd(),
        "powershell_available": shutil.which("powershell") is not None,
        "disk": shutil.disk_usage(os.getcwd())._asdict(),
    }


def open_application(application):
    application = str(application).strip()
    if not application:
        return {"status": "error", "error": "application is required"}
    if sys.platform.startswith("win"):
        result = subprocess.run(["cmd.exe", "/d", "/s", "/c", "start", "", application], check=False)
    else:
        result = subprocess.run([application], check=False)
    return {"status": "success" if result.returncode == 0 else "error", "returncode": result.returncode}
