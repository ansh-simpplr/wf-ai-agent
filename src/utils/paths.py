"""Path utilities for the project."""

from pathlib import Path

# BASE_DIR points to the project root (where master_config.yaml lives)
# In the flat structure: src/ is the Python path, and the project root is one level up
BASE_DIR = Path(__file__).resolve().parent.parent.parent
