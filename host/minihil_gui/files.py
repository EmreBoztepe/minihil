"""Where the application finds the configuration files."""

from pathlib import Path


def repository_folder(name: str) -> Path:
    """profiles/ or testcases/ of the repository, found from the working directory or an editable install."""
    for root in (Path.cwd(), *Path.cwd().parents, *Path(__file__).resolve().parents):
        if (root / name).is_dir() and (root / "hardware").is_dir():
            return root / name
    return Path.cwd() / name
