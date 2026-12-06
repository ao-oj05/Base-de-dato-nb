#!/usr/bin/env python3
"""Wrapper para ejecutar analysis/report_generator.py desde la raíz del repositorio."""
import runpy
from pathlib import Path

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).parent / "analysis" / "report_generator.py"), run_name="__main__")
