"""Automated Windows commercial build pipeline: Obfuscate Core + PyInstaller (--onedir) + Inno Setup."""
from __future__ import annotations

import argparse
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

PACKAGING_DIR = Path(__file__).resolve().parent
DESKTOP_CLIENT_DIR = PACKAGING_DIR.parent
SRC_DIR = DESKTOP_CLIENT_DIR / "src"
PACKAGE_SRC_DIR = SRC_DIR / "tikauto"
BUILD_DIR = DESKTOP_CLIENT_DIR / "build"
STAGING_DIR = BUILD_DIR / "staging"
DIST_DIR = DESKTOP_CLIENT_DIR / "dist"
INSTALLER_SCRIPT = PACKAGING_DIR / "installer.iss"

APP_NAME = "AIO-TikAuto"
APP_PUBLISHER = "AIO-TikAuto"
DEFAULT_API_URL = "https://api.aio-tikauto.com"
DEFAULT_VERSION = "1.0.0"

HIDDEN_IMPORTS: list[str] = [
    # Keyring & Windows Credential Manager
    "keyring",
    "keyring.backends",
    "keyring.backends.Windows",
    "win32ctypes",
    "win32ctypes.core",
    "win32ctypes.core.ctypes",
    "win32ctypes.pywin32",
    "win32ctypes.pywin32.win32api",
    "win32ctypes.pywin32.win32cred",
    # Cryptography & security
    "cryptography",
    "cryptography.fernet",
    "cryptography.hazmat.backends.openssl",
    "cryptography.hazmat.primitives.kdf.pbkdf2",
    # Networking, HTTP/SOCKS5 proxy, WebSockets CDP
    "httpx",
    "httpcore",
    "socksio",
    "h11",
    "certifi",
    "idna",
    "sniffio",
    "anyio",
    "websockets",
    "websockets.sync",
    "websockets.sync.client",
    "websockets.sync.connection",
    # Settings & storage
    "pydantic",
    "pydantic_settings",
    "dotenv",
    "platformdirs",
    "sqlite3",
    # PyQt6 GUI
    "PyQt6",
    "PyQt6.QtCore",
    "PyQt6.QtGui",
    "PyQt6.QtWidgets",
    "PyQt6.sip",
    # Application core & dynamically registered integration adapters
    "tikauto.config",
    "tikauto.infrastructure.config",
    "tikauto.core.licensing.manager",
    "tikauto.core.browser.cdp",
    "tikauto.core.browser.feed_actions",
    "tikauto.core.browser.manager",
    "tikauto.core.browser.tiktok_login",
    "tikauto.core.workers.engine",
    "tikauto.core.workers.context",
    "tikauto.core.workers.dummy_adapter",
    "tikauto.core.workers.models",
    "tikauto.core.accounts.importer",
    "tikauto.core.accounts.exporter",
    "tikauto.integrations.base",
    "tikauto.integrations.registry",
    "tikauto.integrations.account_health",
    "tikauto.integrations.account_warming",
    "tikauto.integrations.data_crawler",
    "tikauto.integrations.campaign_sender",
    "tikauto.ui.theme",
    "tikauto.ui.icons",
    "tikauto.ui.widgets",
    "tikauto.ui.widgets.metric_tile",
    "tikauto.ui.widgets.command_palette",
    "tikauto.ui.widgets.toast",
]

COLLECT_DATA_PACKAGES: list[str] = [
    "certifi",
]

COLLECT_SUBMODULE_PACKAGES: list[str] = [
    "keyring.backends",
    "cryptography",
    "websockets",
    "tikauto.core",
    "tikauto.integrations",
    "tikauto.ui",
]

REQUIRED_RUNTIME_PACKAGES: tuple[str, ...] = (
    "PyQt6",
    "httpx",
    "socksio",
    "websockets",
    "keyring",
    "cryptography",
    "pydantic",
    "pydantic_settings",
    "dotenv",
    "platformdirs",
    "certifi",
)


def verify_runtime_dependencies() -> None:
    """Fail fast if the active Python environment is missing runtime dependencies."""
    missing = [pkg for pkg in REQUIRED_RUNTIME_PACKAGES if importlib.util.find_spec(pkg) is None]
    if missing:
        raise RuntimeError(
            "Môi trường Python đang dùng để build thiếu các thư viện runtime sau: "
            f"{', '.join(missing)}.\n"
            f"Python hiện tại: {sys.executable}\n"
            f'Hãy chạy: "{sys.executable}" -m pip install -e "{DESKTOP_CLIENT_DIR}"'
        )


def _run_command(cmd: list[str], cwd: Path | None = None, dry_run: bool = False) -> None:
    printable = " ".join(f'"{part}"' if " " in part else part for part in cmd)
    print(f"[CMD] {printable}")
    if dry_run:
        return
    subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        check=True,
    )


def _ignore_staging_artifacts(_directory: str, names: list[str]) -> set[str]:
    ignored: set[str] = set()
    for name in names:
        if name == "__pycache__" or name.endswith((".pyc", ".pyo", ".pyd", ".c")):
            ignored.add(name)
    return ignored


def prepare_staging(
    api_url: str,
    version: str,
    heartbeat_seconds: int,
    clean: bool,
) -> tuple[Path, Path]:
    """Copy tikauto sources into clean staging folder and emit embedded production.env."""
    if clean:
        for folder in (STAGING_DIR, DIST_DIR / APP_NAME, BUILD_DIR / "pyinstaller"):
            if folder.exists():
                shutil.rmtree(folder)

    STAGING_DIR.mkdir(parents=True, exist_ok=True)
    staged_pkg = STAGING_DIR / "tikauto"
    if staged_pkg.exists():
        shutil.rmtree(staged_pkg)

    shutil.copytree(PACKAGE_SRC_DIR, staged_pkg, ignore=_ignore_staging_artifacts)

    env_path = STAGING_DIR / "production.env"
    env_content = (
        f"ENVIRONMENT=production\n"
        f"APP_NAME={APP_NAME}\n"
        f"APP_VERSION={version}\n"
        f"API_BASE_URL={api_url.rstrip('/')}\n"
        f"HEARTBEAT_INTERVAL_SECONDS={heartbeat_seconds}\n"
    )
    env_path.write_text(env_content, encoding="utf-8")

    entrypoint_path = STAGING_DIR / "run_tikauto.py"
    entrypoint_path.write_text(
        '"""PyInstaller frozen application entrypoint."""\n'
        "from tikauto.main import main\n\n"
        'if __name__ == "__main__":\n'
        "    raise SystemExit(main())\n",
        encoding="utf-8",
    )

    return env_path, entrypoint_path


def _parse_version_quad(version: str) -> tuple[int, int, int, int]:
    digits = [int(part) for part in re.findall(r"\d+", version)[:4]]
    while len(digits) < 4:
        digits.append(0)
    return (digits[0], digits[1], digits[2], digits[3])


def write_windows_version_file(version: str) -> Path:
    """Create a VSVersionInfo resource file for Windows executable properties."""
    quad = _parse_version_quad(version)
    version_str = ".".join(str(x) for x in quad)
    version_file = BUILD_DIR / "version_info.txt"
    BUILD_DIR.mkdir(parents=True, exist_ok=True)

    content = f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={quad},
    prodvers={quad},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo(
      [
        StringTable(
          '040904B0',
          [
            StringStruct('CompanyName', '{APP_PUBLISHER}'),
            StringStruct('FileDescription', '{APP_NAME} Desktop Client'),
            StringStruct('FileVersion', '{version_str}'),
            StringStruct('InternalName', '{APP_NAME}'),
            StringStruct('LegalCopyright', 'Copyright (c) {APP_PUBLISHER}'),
            StringStruct('OriginalFilename', '{APP_NAME}.exe'),
            StringStruct('ProductName', '{APP_NAME}'),
            StringStruct('ProductVersion', '{version}')
          ]
        )
      ]
    ),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
    version_file.write_text(content, encoding="utf-8")
    return version_file


def _find_pyarmor_command() -> list[str] | None:
    exe_candidate = Path(sys.executable).resolve().parent / "pyarmor.exe"
    if exe_candidate.is_file():
        return [str(exe_candidate)]
    which_cmd = shutil.which("pyarmor")
    if which_cmd:
        return [which_cmd]
    if importlib.util.find_spec("pyarmor") is not None:
        return [sys.executable, "-m", "pyarmor.cli"]
    return None


def _has_cython() -> bool:
    return importlib.util.find_spec("Cython") is not None and importlib.util.find_spec("setuptools") is not None


def resolve_obfuscator(requested: str) -> str:
    """Determine obfuscation backend: pyarmor -> cython (or raise clear instructions)."""
    if requested == "none":
        return "none"
    if requested == "pyarmor":
        if _find_pyarmor_command() is None:
            raise RuntimeError(
                "PyArmor chưa được cài đặt. Hãy chạy: pip install pyarmor"
            )
        return "pyarmor"
    if requested == "cython":
        if not _has_cython():
            raise RuntimeError(
                "Cython/setuptools chưa được cài đặt. Hãy chạy: pip install cython setuptools"
            )
        return "cython"

    # auto mode
    if _find_pyarmor_command() is not None:
        return "pyarmor"
    if _has_cython():
        return "cython"
    raise RuntimeError(
        "Chưa tìm thấy công cụ mã hóa mã nguồn (PyArmor hoặc Cython).\n"
        "Vui lòng cài đặt một trong hai công cụ trước khi build thương mại:\n"
        "  pip install pyarmor\n"
        "hoặc:\n"
        "  pip install cython setuptools\n"
        "(Nếu chỉ muốn chạy thử đóng gói không mã hóa, hãy truyền thêm cờ: --obfuscator none)"
    )


def obfuscate_with_pyarmor(dry_run: bool) -> list[str]:
    """Obfuscate staging/tikauto/core and staging/tikauto/integrations using PyArmor."""
    pyarmor_cmd = _find_pyarmor_command()
    if pyarmor_cmd is None:
        raise RuntimeError("Không tìm thấy lệnh pyarmor.")

    obf_out = BUILD_DIR / "pyarmor_out"
    if obf_out.exists():
        shutil.rmtree(obf_out)

    core_dir = STAGING_DIR / "tikauto" / "core"
    integrations_dir = STAGING_DIR / "tikauto" / "integrations"

    cmd = [
        *pyarmor_cmd,
        "gen",
        "-O",
        str(obf_out),
        "-r",
        str(core_dir),
        str(integrations_dir),
    ]
    _run_command(cmd, cwd=STAGING_DIR, dry_run=dry_run)
    if dry_run:
        return ["pyarmor_runtime_000000"]

    for subpkg in ("core", "integrations"):
        src_obf = obf_out / subpkg
        dst_stage = STAGING_DIR / "tikauto" / subpkg
        if not src_obf.is_dir():
            raise RuntimeError(f"PyArmor không tạo thư mục đầu ra cho '{subpkg}': {src_obf}")
        shutil.rmtree(dst_stage)
        shutil.copytree(src_obf, dst_stage)

    runtime_modules: list[str] = []
    for item in obf_out.iterdir():
        if item.is_dir() and item.name.startswith("pyarmor_runtime_"):
            target_runtime = STAGING_DIR / item.name
            if target_runtime.exists():
                shutil.rmtree(target_runtime)
            shutil.copytree(item, target_runtime)
            runtime_modules.append(item.name)

    if not runtime_modules:
        raise RuntimeError("Không tìm thấy thư mục pyarmor_runtime_* trong kết quả PyArmor.")

    print(f"[INFO] Đã mã hóa core & integrations bằng PyArmor (runtime: {', '.join(runtime_modules)}).")
    return runtime_modules


def obfuscate_with_cython(dry_run: bool) -> None:
    """Compile staging/tikauto/core and integrations (.py -> .pyd) using Cython."""
    targets: list[tuple[str, str]] = []
    for subpkg in ("core", "integrations"):
        pkg_root = STAGING_DIR / "tikauto" / subpkg
        for py_file in pkg_root.rglob("*.py"):
            if py_file.name == "__init__.py":
                continue
            rel = py_file.relative_to(STAGING_DIR)
            module_name = ".".join(rel.with_suffix("").parts)
            targets.append((module_name, rel.as_posix()))

    if not targets:
        raise RuntimeError("Không có tệp Python nào trong core/ hoặc integrations/ để biên dịch Cython.")

    setup_script = BUILD_DIR / "setup_cython.py"
    extensions_literal = ",\n    ".join(
        f'Extension("{mod}", ["{rel}"])' for mod, rel in targets
    )
    setup_script.write_text(
        "from setuptools import Extension, setup\n"
        "from Cython.Build import cythonize\n\n"
        "extensions = [\n"
        f"    {extensions_literal}\n"
        "]\n\n"
        "setup(\n"
        '    name="tikauto_compiled_core",\n'
        "    ext_modules=cythonize(\n"
        "        extensions,\n"
        '        compiler_directives={"language_level": "3"},\n'
        "        quiet=False,\n"
        "    ),\n"
        ")\n",
        encoding="utf-8",
    )

    _run_command(
        [sys.executable, str(setup_script), "build_ext", "--inplace"],
        cwd=STAGING_DIR,
        dry_run=dry_run,
    )
    if dry_run:
        return

    compiled_count = 0
    for _, rel in targets:
        py_path = STAGING_DIR / rel
        pyd_matches = list(py_path.parent.glob(f"{py_path.stem}*.pyd"))
        if not pyd_matches:
            raise RuntimeError(f"Biên dịch Cython không tạo được file .pyd cho {rel}.")
        py_path.unlink(missing_ok=True)
        c_path = py_path.with_suffix(".c")
        c_path.unlink(missing_ok=True)
        compiled_count += 1

    print(f"[INFO] Đã biên dịch {compiled_count} module core & integrations sang .pyd bằng Cython.")


def build_pyinstaller_bundle(
    env_path: Path,
    entrypoint_path: Path,
    version_file: Path,
    icon_path: Path | None,
    runtime_modules: list[str],
    clean: bool,
    dry_run: bool,
) -> Path:
    """Run PyInstaller (--onedir, --noconsole) to create dist/AIO-TikAuto/."""
    if importlib.util.find_spec("PyInstaller") is None:
        raise RuntimeError("PyInstaller chưa được cài đặt. Hãy chạy: pip install pyinstaller")

    cmd: list[str] = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
    ]
    if clean:
        cmd.append("--clean")

    cmd.extend([
        "--onedir",
        "--noconsole",
        "--name",
        APP_NAME,
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(BUILD_DIR / "pyinstaller"),
        "--specpath",
        str(BUILD_DIR),
        "--paths",
        str(STAGING_DIR),
        "--add-data",
        f"{env_path};.",
        "--version-file",
        str(version_file),
    ])

    if icon_path and icon_path.is_file():
        cmd.extend(["--icon", str(icon_path)])

    hidden = [*HIDDEN_IMPORTS, *runtime_modules]
    for mod in hidden:
        cmd.extend(["--hidden-import", mod])

    for pkg in COLLECT_DATA_PACKAGES:
        cmd.extend(["--collect-data", pkg])

    for pkg in COLLECT_SUBMODULE_PACKAGES:
        cmd.extend(["--collect-submodules", pkg])

    for rt_mod in runtime_modules:
        cmd.extend(["--collect-all", rt_mod])

    cmd.append(str(entrypoint_path))

    _run_command(cmd, cwd=DESKTOP_CLIENT_DIR, dry_run=dry_run)
    return DIST_DIR / APP_NAME


def _find_inno_compiler() -> str | None:
    which_iscc = shutil.which("ISCC") or shutil.which("iscc")
    if which_iscc:
        return which_iscc

    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Inno Setup 6"
        / "ISCC.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Inno Setup 6"
        / "ISCC.exe",
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Programs"
        / "Inno Setup 6"
        / "ISCC.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def build_inno_installer(version: str, dry_run: bool) -> Path:
    """Compile desktop-client/packaging/installer.iss via ISCC.exe."""
    iscc = _find_inno_compiler()
    if iscc is None:
        if dry_run:
            iscc = "ISCC.exe"
        else:
            raise RuntimeError(
                "Không tìm thấy Inno Setup 6 (ISCC.exe). "
                "Vui lòng cài đặt Inno Setup 6 rồi biên dịch file packaging/installer.iss."
            )

    if not INSTALLER_SCRIPT.is_file():
        raise FileNotFoundError(f"Không tìm thấy tệp cấu hình Inno Setup: {INSTALLER_SCRIPT}")

    _run_command(
        [iscc, f"/DMyAppVersion={version}", str(INSTALLER_SCRIPT)],
        cwd=PACKAGING_DIR,
        dry_run=dry_run,
    )
    return DIST_DIR / "installer" / f"Setup_{APP_NAME}_v{version}.exe"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Đóng gói thương mại AIO-TikAuto Desktop (Obfuscate + PyInstaller --onedir + Inno Setup)."
    )
    parser.add_argument(
        "--api-url",
        default=DEFAULT_API_URL,
        help=f"URL API Backend Production nhúng sẵn vào bản build (mặc định: {DEFAULT_API_URL}).",
    )
    parser.add_argument(
        "--version",
        default=DEFAULT_VERSION,
        help=f"Số phiên bản phát hành (mặc định: {DEFAULT_VERSION}).",
    )
    parser.add_argument(
        "--heartbeat-seconds",
        type=int,
        default=300,
        help="Chu kỳ heartbeat bản quyền mặc định (giây).",
    )
    parser.add_argument(
        "--obfuscator",
        choices=("auto", "pyarmor", "cython", "none"),
        default="auto",
        help="Công cụ mã hóa thư mục core/ và integrations/ (mặc định: auto = PyArmor -> Cython).",
    )
    parser.add_argument(
        "--icon",
        default="",
        help="Đường dẫn tới file biểu tượng .ico (tự dùng packaging/app.ico nếu có).",
    )
    parser.add_argument(
        "--no-clean",
        action="store_true",
        help="Giữ lại cache build trước đó thay vì xóa sạch.",
    )
    parser.add_argument(
        "--build-installer",
        action="store_true",
        help="Tự động gọi Inno Setup (ISCC.exe) để tạo file Setup_AIO-TikAuto_vX.Y.Z.exe sau khi build .exe.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Chuẩn bị staging và in ra toàn bộ lệnh build mà không thực thi đóng gói thật.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    clean = not args.no_clean

    icon_path: Path | None = None
    if args.icon:
        icon_path = Path(args.icon).expanduser().resolve()
        if not icon_path.is_file():
            print(f"[ERROR] Không tìm thấy file icon: {icon_path}", file=sys.stderr)
            return 1
    elif (PACKAGING_DIR / "app.ico").is_file():
        icon_path = PACKAGING_DIR / "app.ico"

    print(f"=== AIO-TikAuto Commercial Windows Build v{args.version} ===")
    print(f"API Production URL : {args.api_url}")

    try:
        if not args.dry_run:
            verify_runtime_dependencies()
        obfuscator = resolve_obfuscator(args.obfuscator)
        print(f"Obfuscator         : {obfuscator}")

        env_path, entrypoint_path = prepare_staging(
            api_url=args.api_url,
            version=args.version,
            heartbeat_seconds=args.heartbeat_seconds,
            clean=clean,
        )
        version_file = write_windows_version_file(args.version)

        runtime_modules: list[str] = []
        if obfuscator == "pyarmor":
            runtime_modules = obfuscate_with_pyarmor(dry_run=args.dry_run)
        elif obfuscator == "cython":
            obfuscate_with_cython(dry_run=args.dry_run)
        else:
            print("[WARN] Bỏ qua bước mã hóa theo tham số --obfuscator none.")

        bundle_dir = build_pyinstaller_bundle(
            env_path=env_path,
            entrypoint_path=entrypoint_path,
            version_file=version_file,
            icon_path=icon_path,
            runtime_modules=runtime_modules,
            clean=clean,
            dry_run=args.dry_run,
        )
        print(f"[OK] Đã đóng gói ứng dụng tại: {bundle_dir}")

        if args.build_installer:
            installer_exe = build_inno_installer(version=args.version, dry_run=args.dry_run)
            print(f"[OK] Đã tạo bộ cài đặt Windows tại: {installer_exe}")

    except (RuntimeError, FileNotFoundError, subprocess.CalledProcessError) as exc:
        print(f"[ERROR] Build thất bại: {exc}", file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
