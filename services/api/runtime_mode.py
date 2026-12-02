"""Persistent local information-only mode; never loads a model."""
import os
from pathlib import Path

def information_only(root):
    return os.environ.get('STUDIO_INFORMATION_ONLY')=='1' or (Path(root)/'.information-only').is_file()
