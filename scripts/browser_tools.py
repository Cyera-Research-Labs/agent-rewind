"""Portable browser helpers for development tools. No profile auto-discovery."""
from pathlib import Path
import subprocess
import webbrowser


def launch_options(chrome=None):
    if chrome is None:
        return {}
    executable = Path(chrome).expanduser().resolve()
    if not executable.is_file():
        raise ValueError("Browser executable not found; check --chrome")
    return {"executable_path": str(executable)}


def open_preview(path, chrome=None, profile=None):
    if profile and not chrome:
        raise ValueError("--profile requires --chrome")
    if chrome:
        command = [launch_options(chrome)["executable_path"]]
        if profile:
            command.append(f"--profile-directory={profile}")
        subprocess.Popen(command + [path.resolve().as_uri()],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    else:
        webbrowser.open(path.resolve().as_uri())
