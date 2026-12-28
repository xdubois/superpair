"""AI Workspace host application."""
from pathlib import Path

# The checkout and the Debian package share the same resource layout.
ROOT = Path(__file__).resolve().parents[2]
