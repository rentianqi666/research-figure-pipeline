"""Research figure pipeline: data profiling, chart selection, rendering and checks.

The package is import-safe: importing it does not touch matplotlib, Pillow or the
network, so a caller can inspect the rule tables on a bare Python install.
"""

__version__ = "1.0.0"
