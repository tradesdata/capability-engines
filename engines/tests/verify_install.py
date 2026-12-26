"""Prove local installation from only a built wheel and the independent test file."""

import json
import os
import re
import shutil
import subprocess
import venv
import zipfile
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

MODULES = {
    "__init__",
    "business",
    "browser_cdp",
    "credits",
    "scheduler",
    "vault",
    "velocity",
    "cli",
    "ensemble",
    "harness",
    "memory",
    "research",
    "trials",
    "optimize",
    "shadow",
    "flow",
    "watch",
    "control",
    "desk",
    "onboard",
    "exercises",
    "receipts",
}


def validate_package(path):
    # No fixtures, source captures, config, binaries or state may enter the wheel.
    match = re.fullmatch(
        r"capability_engines-([0-9]+[.][0-9]+[.][0-9]+)-py3-none-any[.]whl", path.name
    )
    if not match:
        raise ValueError("invalid wheel name")
    dist = "capability_engines-" + match[1] + ".dist-info/"
    metadata = {dist + f for f in ("METADATA", "WHEEL", "entry_points.txt", "RECORD")}
    names = set()
    seen = set()
    with zipfile.ZipFile(path) as z:
        for entry in z.infolist():
            if (
                entry.filename in seen
                or (entry.external_attr >> 16) & 0o170000 == 0o120000
            ):
                raise ValueError("duplicate or linked archive member")
            seen.add(entry.filename)
            if entry.file_size > 1_000_000:
                raise ValueError("oversized release member")
            if entry.is_dir():
                if (
                    entry.filename not in (dist, "capability_engines/")
                    or entry.file_size
                ):
                    raise ValueError("unexpected directory")
                continue
            filename = entry.filename
            module = re.fullmatch(r"capability_engines/(\w+)\.py", filename)
            if module:
                names.add(module[1])
            elif filename not in metadata:
                raise ValueError("unexpected packaged file")
            data = z.read(entry).decode()
            if (
                filename == dist + "entry_points.txt"
                and data.strip()
                != "[console_scripts]\ncapability-engines = capability_engines.cli:main"
            ):
                raise ValueError("unreviewed executable")
            if filename == dist + "METADATA" and not {
                "Name: capability-engines",
                "Version: " + match[1],
            } <= set(data.split("\n\n", 1)[0].splitlines()):
                raise ValueError("wrong package metadata")
            if re.search(
                r"(?i)/Users/|/home/\w|[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}|"
                r"-----BEGIN .+ KEY-----|postgres(ql)?://|ghp_[a-z0-9]+|sk-[A-Za-z0-9_-]{14,}",
                data,
            ):
                raise ValueError("nonportable metadata in " + filename)
    if names != MODULES or not metadata <= seen:
        raise ValueError("wheel source set differs from reviewed module list")
    return sha256(path.read_bytes()).hexdigest()


def prove(wheel):
    checksum = validate_package(wheel)
    with TemporaryDirectory(prefix="independent-project-") as td:
        root = Path(td).resolve()
        repo = Path(__file__).resolve().parents[1]
        if root.is_relative_to(repo) or repo.is_relative_to(root):
            raise ValueError("select a temporary location outside the source project")
        project = root / "workspace"
        home = root / "home"
        project.mkdir(mode=0o700)
        home.mkdir(mode=0o700)
        local = root / wheel.name
        shutil.copyfile(wheel, local)
        if sha256(local.read_bytes()).hexdigest() != checksum:
            raise ValueError("changed wheel after inspection")
        source = Path(__file__).with_name("test_portable.py")
        shutil.copyfile(source, root / source.name)
        for name in ("test_flow.py", "test_primitives.py"):
            shutil.copyfile(source.with_name(name), root / name)
        shutil.copyfile(
            source.parent.parent / "examples" / "baseline.py", root / "baseline.py"
        )
        shutil.copyfile(
            source.parent.parent / "examples" / "trial.py", root / "trial.py"
        )
        venv.EnvBuilder(with_pip=True, symlinks=True).create(root / "python")
        py = root / "python" / "bin" / "python"
        env = dict(
            HOME=str(home),
            TMPDIR=str(root),
            PATH=str(py.parent) + ":/usr/bin:/bin",
            LANG="C",
            PIP_CONFIG_FILE=os.devnull,
        )

        def run(*command, payload=None):
            return subprocess.run(
                command,
                input=payload,
                cwd=project,
                env=env,
                check=True,
                text=True,
                stdout=subprocess.PIPE,
                timeout=180,
            ).stdout

        run(
            py,
            "-IB",
            "-m",
            "pip",
            "install",
            "--no-index",
            "--no-deps",
            "--disable-pip-version-check",
            str(local),
        )
        executable = py.with_name("capability-engines")
        tools = json.loads(run(executable, "discover"))
        if wheel.name != f"capability_engines-{tools['version']}-py3-none-any.whl":
            raise RuntimeError("installed protocol does not match build version")
        if (
            not {
                "harness",
                "research",
                "memory",
                "business",
                "craft",
                "flow",
                "onboard",
            }
            <= tools["tools"].keys()
        ):
            raise RuntimeError("incomplete installation")
        run(py, "-IB", str(root / source.name), "-v")
        run(py, "-IB", str(root / "test_flow.py"), "-v")
        run(py, "-IB", str(root / "test_primitives.py"), "-v")
        run(py, "-IB", str(root / "trial.py"))
        if list(project.iterdir()):
            raise RuntimeError("unrequested write in caller working directory")
        print(
            "Verified offline install, discovery, MCP and paired trials for", wheel.name
        )
        print("SHA256", checksum)


def bundle(wheel, destination):
    """Hand off only inspected portable files. Rebuilding the same release is idempotent."""
    checksum = validate_package(wheel)
    root = Path(__file__).resolve().parents[1]
    assets = {wheel.name: wheel.read_bytes()}
    if sha256(assets[wheel.name]).hexdigest() != checksum:
        raise ValueError("wheel changed")
    for name in (
        "README.md",
        "examples/baseline.py",
        "examples/trial.py",
        "tests/verify_install.py",
        "tests/test_portable.py",
        "tests/test_flow.py",
        "tests/verify_corpus.py",
        "tests/test_primitives.py",
        "tests/test_browser_cdp.py",
        "PRIMITIVES.md",
        "BROWSER.md",
    ):
        path = root / name
        if not path.is_file() or path.resolve() != path:
            raise ValueError("missing or linked release asset")
        blob = path.read_bytes()
        if len(blob) > 1_000_000 or re.search(
            rb"(?i)/Users/\w|/home/\w|/private/tmp/\w|[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}|"
            rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|postgres(ql)?://|ghp_[a-z0-9]+|sk-[A-Za-z0-9_-]{14,}",
            blob,
        ):
            raise ValueError("nonportable release asset " + name)
        assets[name] = blob
    assets["SHA256SUMS"] = "".join(
        sha256(b).hexdigest() + "  " + name + "\n" for name, b in assets.items()
    ).encode()
    destination.mkdir(mode=0o700, parents=True, exist_ok=True)
    if destination.is_symlink():
        raise ValueError("untrusted destination")
    output = destination / ("capability-engines-" + wheel.name.split("-")[1] + ".zip")
    with TemporaryDirectory(dir=destination) as work:
        staged = Path(work) / output.name
        with zipfile.ZipFile(staged, "w") as archive:
            for name, data in assets.items():
                info = zipfile.ZipInfo(name)
                info.external_attr = 0o100644 << 16
                archive.writestr(
                    info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9
                )
        staged.chmod(0o600)
        with zipfile.ZipFile(staged) as archive:
            if archive.namelist() != list(assets) or any(
                archive.read(n) != b for n, b in assets.items()
            ):
                raise ValueError("reopen failed")
        try:
            os.link(staged, output)
        except FileExistsError:
            if output.is_symlink() or output.read_bytes() != staged.read_bytes():
                raise ValueError("refusing to replace a different release")
    print(output.name, sha256(output.read_bytes()).hexdigest())


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("wheel", type=Path)
    cli.add_argument(
        "--bundle",
        type=Path,
        help="Write an offline kit after the clean installation test",
    )
    args = cli.parse_args()
    checked = args.wheel.resolve(strict=True)
    prove(checked)
    if args.bundle:
        bundle(checked, args.bundle)
