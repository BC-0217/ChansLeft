"""Single-file entry: keep the bootloader's original stdio handles open."""
import os
import sys

from chansleft import main

if __name__ == "__main__":
    original = sys.stdin, sys.stdout
    try:
        sys.stdin = os.fdopen(os.dup(original[0].fileno()), "r", encoding="utf-8")
        sys.stdout = os.fdopen(os.dup(original[1].fileno()), "w", encoding="utf-8")
        main()
    finally:
        sys.stdin, sys.stdout = original
