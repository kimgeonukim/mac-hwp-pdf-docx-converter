"""DocConv 앱 진입점 (PyInstaller가 이 파일을 시작점으로 묶는다)."""
import multiprocessing
import sys

from docconv.app.__main__ import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
