"""Stage source assets for Vercel's static file serving."""

from pathlib import Path
from shutil import copytree


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    copytree(root / "frontend" / "assets", root / "public" / "assets", dirs_exist_ok=True)
