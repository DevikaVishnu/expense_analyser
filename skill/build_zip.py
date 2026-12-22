"""Validate the skill folder against Agensi's packaging rules and build the upload ZIP.

    python3 skill/build_zip.py

Writes dist/expense-analyser-skill-<version>.zip containing one top-level
expense-analyser/ folder. Fails with a message if a check doesn't pass.
"""

import re
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILL_DIR = REPO / "skill" / "expense-analyser"
DIST = REPO / "dist"

# From https://www.agensi.io/docs/packaging
DISALLOWED = {".exe", ".dll", ".so", ".dylib", ".bin", ".app", ".dmg", ".msi", ".deb", ".rpm", ".wasm", ".class", ".jar", ".war"}
MAX_FILES = 100  # "upload from agent" limit, the stricter of the two
MAX_BYTES = 5 * 1024 * 1024
# Claude Code's skill limits; Codex reads the same two fields.
NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MAX_NAME, MAX_DESCRIPTION = 64, 1024


def version() -> str:
    text = (REPO / "expense_analyser" / "__init__.py").read_text()
    return re.search(r'__version__ = "([^"]+)"', text).group(1)


def frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
    if not match:
        raise SystemExit(f"{path}: must start with YAML frontmatter")
    fields = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


def check() -> list[Path]:
    files = sorted(p for p in SKILL_DIR.rglob("*") if p.is_file() and not p.name.startswith("."))
    problems = []

    meta = frontmatter(SKILL_DIR / "SKILL.md")
    name, description = meta.get("name", ""), meta.get("description", "")
    if set(meta) != {"name", "description"}:
        problems.append(f"SKILL.md frontmatter should have exactly name and description, has {sorted(meta)}")
    if not NAME.match(name) or len(name) > MAX_NAME:
        problems.append(f"name {name!r} must be lowercase words joined by hyphens, at most {MAX_NAME} characters")
    if not description or len(description) > MAX_DESCRIPTION:
        problems.append(f"description must be 1-{MAX_DESCRIPTION} characters, is {len(description)}")
    for skill_md in SKILL_DIR.rglob("SKILL.md"):
        if not frontmatter(skill_md).get("description"):
            problems.append(f"{skill_md.relative_to(SKILL_DIR)} has no description")

    skill_text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    v = version()
    for expected in (f"/v{v}.tar.gz", f"expense-analyser {v}"):
        if expected not in skill_text:
            problems.append(f"SKILL.md should mention {expected!r} to match the package version {v}")

    for path in files:
        rel = path.relative_to(SKILL_DIR)
        if path.suffix.lower() in DISALLOWED:
            problems.append(f"{rel}: file type not allowed")
        try:
            path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append(f"{rel}: not text; agents receive text files only")
        for link in re.findall(r"\]\(([^)#]+)\)", path.read_text(encoding="utf-8", errors="ignore")):
            if not link.startswith("http") and not (path.parent / link).is_file():
                problems.append(f"{rel}: broken link to {link}")
    if len(files) > MAX_FILES:
        problems.append(f"{len(files)} files; the limit is {MAX_FILES}")
    if sum(p.stat().st_size for p in files) > MAX_BYTES:
        problems.append("larger than 5 MB")

    if problems:
        raise SystemExit("Skill check failed:\n  " + "\n  ".join(problems))
    return files


def build(files: list[Path]) -> Path:
    DIST.mkdir(exist_ok=True)
    out = DIST / f"expense-analyser-skill-{version()}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            info = zipfile.ZipInfo(f"expense-analyser/{path.relative_to(SKILL_DIR).as_posix()}", date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, path.read_bytes())  # fixed timestamps: same input, same ZIP
    return out


if __name__ == "__main__":
    files = check()
    out = build(files)
    print(f"Skill check passed ({len(files)} files). Wrote {out.relative_to(REPO)}")
    sys.exit(0)
