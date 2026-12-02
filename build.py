"""Build SamuraiAgent as a standalone, windowed Windows executable."""
import subprocess
import sys
import os
import shutil


def _copy_worker_files(base_dir: str, filenames: list[str]) -> None:
    """Copy the Python 3.12 worker's modules beside the exe.

    They must not be loaded from PyInstaller's _MEIPASS directory: it contains
    Python 3.13 extension modules, and a 3.12 interpreter that sees them fails
    with "Module use of python313.dll conflicts with this version of Python".
    """
    dist_dir = os.path.join(base_dir, "dist")
    os.makedirs(dist_dir, exist_ok=True)
    copied = 0
    for filename in filenames:
        source = os.path.join(base_dir, filename)
        if not os.path.isfile(source):
            continue
        shutil.copy2(source, os.path.join(dist_dir, filename))
        copied += 1
    print(f"[INFO] Copied {copied} worker files beside the executable.")


def _link_harness_runtime(base_dir: str) -> None:
    """Expose the local 3.12 Open Interpreter venv beside the built exe."""
    source = os.path.join(base_dir, ".venv-oi")
    if not os.path.isdir(source):
        print("\n[INFO] No .venv-oi runtime found; the exe will use the native fallback.")
        return
    target = os.path.join(base_dir, "dist", "runtime", "open_interpreter")
    if os.path.exists(target):
        print(f"\n[INFO] Harness runtime already present: {target}")
        return
    os.makedirs(os.path.dirname(target), exist_ok=True)
    print(f"\nLinking Open Interpreter runtime: {target} -> {source}")
    try:
        if os.name == "nt":
            result = subprocess.run(
                ["cmd", "/c", "mklink", "/J", target, source],
                capture_output=True,
                text=True,
            )
            if result.returncode != 0:
                raise OSError((result.stderr or result.stdout).strip())
        else:
            os.symlink(source, target, target_is_directory=True)
        print("[INFO] Open Interpreter harness is available to the exe.")
    except Exception as exc:
        print(f"[WARN] Could not link the harness runtime: {exc}")
        print("       Set SAMURAI_OI_PYTHON to the venv's python.exe instead.")


def build():
    print("Building SamuraiAgent standalone executable...")
    base_dir = os.path.dirname(os.path.abspath(__file__))
    assets_dir = os.path.join(base_dir, "assets")
    spec_dir = os.path.join(base_dir, "build")
    os.makedirs(spec_dir, exist_ok=True)

    # Open Interpreter's worker runs in a separate Python 3.12 process, so it
    # needs these modules as plain files rather than compiled into the exe.
    harness_files = [
        "harness_worker.py",
        "samurai_tools.py",
        "agent.py",
        "tasks.py",
        "config.py",
        "i18n.py",
    ]

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--clean", "--noconfirm", "--onefile", "--windowed",
        "--name", "SamuraiAgent",
        "--specpath", spec_dir,
        "--add-data", f"{assets_dir}{os.pathsep}assets",
        "--collect-all", "speech_recognition",
        "--collect-all", "pyttsx3",
        "--collect-all", "pyaudio",
        "--collect-all", "edge_tts",
        "--collect-all", "mss",
        "--hidden-import", "PyQt6.QtMultimedia",
        "--hidden-import", "PyQt6.QtMultimediaWidgets",
        "--hidden-import", "pygame.mixer",
        "--hidden-import", "pyaudio",
        "--hidden-import", "pyaudio._portaudio",
        "--hidden-import", "pyttsx3.drivers.sapi5",
        "--hidden-import", "comtypes.client",
        "--hidden-import", "comtypes.stream",
        "--hidden-import", "pynput.keyboard._win32",
        "--hidden-import", "pynput.mouse._win32",
        "main.py",
    ]
    result = subprocess.run(cmd, cwd=base_dir)
    if result.returncode == 0:
        print("\n[SUCCESS] Build complete! Executable is located in the 'dist' directory.")
        _copy_worker_files(base_dir, harness_files)
        _link_harness_runtime(base_dir)
        print("PyInstaller command:")
        print(" ".join(f'"{item}"' if " " in item else item for item in cmd))
    else:
        print(f"\n[ERROR] Build failed with exit code {result.returncode}.")
        sys.exit(result.returncode)


if __name__ == "__main__":
    build()
