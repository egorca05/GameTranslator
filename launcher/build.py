"""Build the self-contained Windows x64 launcher with GCC and GNU binutils."""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import re
import subprocess
import shutil
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent

IMPORTS = {
    "kernel32.dll": [
        "GetTempPathW", "GetTempFileNameW", "CreateFileW", "WriteFile", "CloseHandle",
        "DeleteFileW", "GetModuleFileNameW", "GetSystemDirectoryW", "SetEnvironmentVariableW",
        "CreateProcessW", "WaitForSingleObject", "GetExitCodeProcess", "ExitProcess",
    ],
    "user32.dll": ["MessageBoxW"],
}


def app_zip() -> bytes:
    files = {p.name: p for p in (
        PROJECT / "main.py", PROJECT / "setup_models.py", PROJECT / "requirements.txt",
        PROJECT / "requirements-capture.txt", PROJECT / "LICENSE", PROJECT / "THIRD_PARTY.md",
        PROJECT / "README_RU.md",
    )}
    files["setup_probe.py"] = HERE / "probe.py"
    for name in ("icon.ico", "spin-up.png", "spin-down.png"):
        files[f"assets/{name}"] = PROJECT / "assets" / name
    files.update({p.relative_to(PROJECT).as_posix(): p for p in (PROJECT / "translator").glob("*.py")})
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, path in sorted(files.items()):
            entry = zipfile.ZipInfo(name)
            archive.writestr(entry, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    return output.getvalue()


def import_table() -> str:
    """Generate ordinary PE descriptors and writable IAT slots for the host."""
    lines = [".idata BLOCK(__section_alignment__) : {"]
    for i, dll in enumerate(IMPORTS):
        lines.append(f"LONG(lookup_{i} - __image_base__) LONG(0) LONG(0) "
                     f"LONG(dll_{i} - __image_base__) LONG(iat_{i} - __image_base__)")
    lines.append("LONG(0) LONG(0) LONG(0) LONG(0) LONG(0)")
    lines.append(". = ALIGN(8);")
    for i, (dll, names) in enumerate(IMPORTS.items()):
        lines.append(f"lookup_{i} = .;")
        lines.extend(f"QUAD(hint_{name} - __image_base__)" for name in names)
        lines.append("QUAD(0)")
    lines.append("__IAT_start__ = .;")
    for i, (dll, names) in enumerate(IMPORTS.items()):
        lines.append(f"iat_{i} = .;")
        lines.extend(f"{name} = .; QUAD(hint_{name} - __image_base__)" for name in names)
        lines.append("QUAD(0)")
    lines.append("__IAT_end__ = .;")
    for i, (dll, names) in enumerate(IMPORTS.items()):
        for name in names:
            lines.append(f". = ALIGN(2); hint_{name} = .; SHORT(0)")
            lines.append(" ".join(f"BYTE({c})" for c in name.encode() + b"\0"))
        lines.append(f"dll_{i} = .;")
        lines.append(" ".join(f"BYTE({c})" for c in dll.encode() + b"\0"))
    lines.append("}")
    return "\n".join(lines)


def build(destination: Path):
    payload = app_zip()
    version = re.search(r'(?m)^__version__ = "([0-9.]+)"$', (PROJECT / "translator" / "__init__.py").read_text()).group(1)
    build_id = f"v{version}-" + hashlib.sha256(payload).hexdigest()[:16]
    wizard = (HERE / "wizard.ps1").read_text(encoding="utf-8")
    wizard = wizard.replace("@APP_BUILD@", build_id).replace("@APP_PAYLOAD@", base64.b64encode(payload).decode())
    with tempfile.TemporaryDirectory(prefix="gt-launcher-") as tmp:
        stage = Path(tmp)
        shutil.copyfile(PROJECT / "assets" / "icon.ico", stage / "icon.ico")
        (stage / "icon.rc").write_text('1 ICON "icon.ico"\n', encoding="ascii")
        subprocess.run([
            "x86_64-w64-mingw32-windres", "--preprocessor=gcc", "--preprocessor-arg=-E", "--preprocessor-arg=-xc", "-O", "coff", "-i", "icon.rc", "-o", "icon.o",
        ], check=True, cwd=stage)
        (stage / "wizard.ps1").write_text(wizard, encoding="utf-8-sig")
        default_script = subprocess.check_output(["ld", "-mi386pep", "--verbose"], text=True)
        default_script = default_script.split("=" * 50)[1]
        linker_script, replacements = re.subn(
            r"(?ms)^  \.idata BLOCK.*?^  \}", lambda _: import_table(), default_script,
        )
        if replacements != 1:
            raise ValueError("Could not locate the PE import section in the linker script")
        (stage / "imports.ld").write_text(linker_script, encoding="ascii")
        (stage / "payload.s").write_text(
            ".section .rdata,\"a\"\n.global wizard_start, wizard_end\n"
            "wizard_start:\n.incbin \"wizard.ps1\"\nwizard_end:\n"
            ".section .reloc,\"a\"\n.long 0x1000, 12\n.short 0, 0\n",
            encoding="ascii",
        )
        subprocess.run([
            "gcc", "-c", "-Os", "-m64", "-mno-red-zone", "-fshort-wchar", "-ffreestanding",
            "-fno-asynchronous-unwind-tables", "-fno-unwind-tables", "-fno-stack-protector",
            "-fno-ident", "-fPIE", "-Wall", "-Wextra", "-Werror",
            str(HERE / "launcher.c"), "-o", "launcher.o",
        ], check=True, cwd=stage)
        subprocess.run(["as", "--64", "-o", "payload.o", "payload.s"], check=True, cwd=stage)
        subprocess.run([
            "ld", "-mi386pep", "-T", "imports.ld", "--subsystem", "windows",
            "--no-insert-timestamp", "--dynamicbase", "--nxcompat",
            "-e", "launcher_entry", "-s", "-o", str(destination), "launcher.o", "payload.o", "icon.o",
        ], check=True, cwd=stage)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("destination", type=Path)
    build(parser.parse_args().destination.resolve())
