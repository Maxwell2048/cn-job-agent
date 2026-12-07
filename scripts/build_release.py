"""Assemble the Windows release zip: tracked source, the built web UI and the vendored RAG core.

    python scripts/build_release.py --core <path to a job-application-assistant checkout> [--out dist]

Needs `npm run build` first (frontend/dist). Writes dist/cn-job-agent-<version>.zip and a
.sha256 file next to it, and prints the zip path. Private files never enter the zip: only
paths git tracks are copied, and .env, state/, outputs/ and profile.local.yaml are not tracked.
"""
import argparse
import hashlib
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Tracked paths a user's copy does not need.
SKIP_PREFIXES = (".github/", "tests/", "docs/images/", "demo/snapshot/")
# From job-application-assistant: the retrieval, JD parsing, evidence judgment and model adapters
# (every top-level module, since they import each other), its license and the experience template.
CORE_EXTRA = ("LICENSE", "config.local.example.json", "project_template.md")
NEVER = (".env", "profile.local.yaml")


def version() -> str:
    match = re.search(r'^version\s*=\s*"([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M)
    if not match:
        sys.exit("pyproject.toml has no version")
    return match.group(1)


def tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True).stdout
    return [p for p in out.decode("utf-8").split("\0") if p]


def build(core: Path, out_dir: Path) -> Path:
    if not (core / "search_experience.py").is_file():
        sys.exit(f"{core} is not a job-application-assistant checkout (no search_experience.py)")
    dist = ROOT / "frontend" / "dist"
    if not (dist / "index.html").is_file():
        sys.exit("frontend/dist is missing: run npm run build in frontend/ first")

    name = f"cn-job-agent-{version()}"
    staging = out_dir / name
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)

    for rel in tracked_files():
        if rel.startswith(SKIP_PREFIXES) or Path(rel).name in NEVER:
            continue
        source = ROOT / rel
        if source.is_file():
            target = staging / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)

    shutil.copytree(dist, staging / "frontend" / "dist")

    vendor = staging / "vendor" / "job_rag"
    vendor.mkdir(parents=True)
    for module in sorted(core.glob("*.py")):
        shutil.copy2(module, vendor / module.name)
    for extra in CORE_EXTRA:
        if (core / extra).is_file():
            shutil.copy2(core / extra, vendor / extra)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=core, capture_output=True, text=True).stdout.strip()
    (vendor / "SOURCE.txt").write_text(
        "RAG core vendored from https://github.com/Maxwell2048/job-application-assistant"
        + (f" at {commit}" if commit else "") + " (MIT License, see LICENSE in this folder).\n", encoding="utf-8")

    zip_path = out_dir / f"{name}.zip"
    zip_path.unlink(missing_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(staging.rglob("*")):
            if path.is_file():
                archive.write(path, Path(name) / path.relative_to(staging))
    digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    (out_dir / f"{name}.zip.sha256").write_text(f"{digest}  {zip_path.name}\n", encoding="ascii")
    return zip_path


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--core", type=Path, required=True, help="job-application-assistant checkout")
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    print(build(args.core.resolve(), args.out.resolve()))


if __name__ == "__main__":
    main()
