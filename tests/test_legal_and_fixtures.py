"""Legal and fixture policy checks (OP-05)."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BANNED_EXTENSIONS = {".wad", ".bin", ".exe", ".dll"}


def _fixture_files(directory: Path):
    if not directory.exists():
        return []
    return [p for p in directory.rglob("*") if p.is_file()]


def test_affiliation_notice_in_readme_and_index():
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    index = (REPO_ROOT / "lol-knowledge" / "INDEX.md").read_text(encoding="utf-8")
    marker = "isn't endorsed by Riot Games"
    assert marker in readme
    assert marker in index


def test_no_banned_binaries_in_fixtures():
    for directory in (REPO_ROOT / "tests" / "fixtures", REPO_ROOT / "research" / "fixtures"):
        for path in _fixture_files(directory):
            assert path.suffix.lower() not in BANNED_EXTENSIONS, (
                f"Banned binary found in fixtures: {path}"
            )
