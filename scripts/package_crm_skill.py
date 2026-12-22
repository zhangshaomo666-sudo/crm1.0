"""Build and validate the standalone upload bundle using only the standard library.

Run from any directory: python <project>/scripts/package_crm_skill.py [--check]
"""

import argparse
import ast
import json
from pathlib import Path, PurePosixPath
import re
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_DIR = PROJECT_ROOT / "dist" / "crm-skill"
ARCHIVE = PROJECT_ROOT / "dist" / "crm-skill.zip"
MEMBERS = ("SKILL.md", "scripts/crm_query.py", "config.example.json")
LOCAL_CONFIGS = {"config.json", "scripts/config.json"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_sources():
    require(PACKAGE_DIR.is_dir(), "dist/crm-skill does not exist")
    paths = list(PACKAGE_DIR.rglob("*"))
    require(not any(path.is_symlink() for path in paths), "Symlinks are not allowed in the upload package")
    files = {path.relative_to(PACKAGE_DIR).as_posix() for path in paths if path.is_file()}
    require(files - LOCAL_CONFIGS == set(MEMBERS), f"Expected only {MEMBERS} and optional local config; found {sorted(files)}")
    skill_files = [name for name in files if PurePosixPath(name).name.casefold() == "skill.md"]
    require(skill_files == ["SKILL.md"], "Exactly one root SKILL.md is required")
    skill = (PACKAGE_DIR / "SKILL.md").read_text(encoding="utf-8")
    require(skill.startswith("---\n"), "SKILL.md must begin with YAML frontmatter (no BOM)")
    sections = skill.split("---", 2)
    require(len(sections) == 3, "Missing frontmatter closing delimiter")
    fields = {}
    for line in sections[1].splitlines():
        if line.strip():
            key, sep, value = line.partition(":")
            require(bool(sep), "Frontmatter entries must be scalar key: value lines")
            require(key not in fields, f"Duplicate frontmatter field: {key}")
            fields[key] = value.strip()
    require(bool(fields.get("description")), "description is required")
    require(re.fullmatch(r"[a-z0-9-]{1,64}", fields.get("name", "")), "Invalid or missing name")
    script = (PACKAGE_DIR / "scripts" / "crm_query.py").read_text(encoding="utf-8")
    tree = ast.parse(script)
    dependencies = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            dependencies.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            require(node.level == 0, "Script cannot import relative project modules")
            dependencies.add((node.module or "").split(".")[0])
    require(dependencies <= sys.stdlib_module_names, f"Non-standard imports: {dependencies - sys.stdlib_module_names}")
    return {name: (PACKAGE_DIR / name).read_bytes() for name in MEMBERS}


def validate_archive(expected):
    with ZipFile(ARCHIVE) as archive:
        names = archive.namelist()
        require(names == list(MEMBERS), f"ZIP root structure is incorrect: {names}")
        require(archive.testzip() is None, "ZIP CRC validation failed")
        for entry in archive.infolist():
            path = PurePosixPath(entry.filename)
            require(not path.is_absolute() and ".." not in path.parts, "Unsafe archive path")
            require(archive.read(entry) == expected[entry.filename], f"Stale ZIP member: {entry.filename}")
        # Actually extract, then compare every file, not just the central directory.
        with TemporaryDirectory(prefix="crm-skill-verify-") as directory:
            root = Path(directory)
            archive.extractall(root)
            extracted = {path.relative_to(root).as_posix(): path.read_bytes()
                         for path in root.rglob("*") if path.is_file()}
            require(extracted == expected, "Extracted files differ from the standalone directory")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Validate the existing ZIP without rebuilding")
    args = parser.parse_args()
    try:
        expected = validate_sources()
        if not args.check:
            temp_archive = ARCHIVE.with_suffix(".zip.tmp")
            with ZipFile(temp_archive, "w", compression=ZIP_DEFLATED) as archive:
                for name, content in expected.items():
                    entry = ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                    entry.compress_type = ZIP_DEFLATED
                    entry.external_attr = 0o100644 << 16
                    archive.writestr(entry, content)
            temp_archive.replace(ARCHIVE)
        validate_archive(expected)
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps({
        "ok": True, "archive": str(ARCHIVE), "members": list(MEMBERS),
        "skill_md_count": 1, "extraction_verified": True,
        "source_matches": True, "stdlib_script": True,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
