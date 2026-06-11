"""One-off: inject date/updated into blog MDX frontmatter from git history.

date    = author date of the first commit touching the file (publication)
updated = author date of the last commit touching the file
Skips files that already have a date: line in frontmatter.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BLOG = ROOT / "content" / "blog"


def git_dates(path: Path) -> tuple[str, str] | None:
    rel = path.relative_to(ROOT).as_posix()
    out = subprocess.run(
        ["git", "log", "--follow", "--format=%aI", "--", rel],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout.split()
    if not out:
        return None
    # git log is newest-first
    first, last = out[-1][:10], out[0][:10]
    return first, last


def main() -> None:
    changed = 0
    for path in sorted(BLOG.glob("*.mdx")):
        raw = path.read_bytes().decode("utf-8-sig")
        lines = raw.splitlines(keepends=True)
        if not lines or lines[0].strip() != "---":
            print(f"SKIP (no frontmatter): {path.name}")
            continue
        close = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
        if close is None:
            print(f"SKIP (unterminated frontmatter): {path.name}")
            continue
        fm = "".join(lines[1:close])
        if "\ndate:" in "\n" + fm:
            print(f"SKIP (date exists): {path.name}")
            continue
        dates = git_dates(path)
        if dates is None:
            print(f"SKIP (no git history): {path.name}")
            continue
        pub, mod = dates
        nl = "\r\n" if lines[close].endswith("\r\n") else "\n"
        lines.insert(close, f"date: {pub}{nl}updated: {mod}{nl}")
        path.write_bytes("".join(lines).encode("utf-8"))
        print(f"OK {path.name}: date={pub} updated={mod}")
        changed += 1
    print(f"done, {changed} files updated")


if __name__ == "__main__":
    sys.exit(main())
