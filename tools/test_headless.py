"""Run Qt offscreen and report native Tk window checks as skipped."""
import os
from pathlib import Path
import sys
import tkinter as tk
import unittest
from unittest.mock import patch


def main():
    os.environ['QT_QPA_PLATFORM'] = 'offscreen'
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    os.chdir(root)
    with patch.object(tk.Tk, '__init__', side_effect=unittest.SkipTest(
            'Native Tk window requires an interactive test session')):
        suite = unittest.defaultTestLoader.discover('tests')
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(main())
