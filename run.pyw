"""Entry point for PyInstaller and for double-click launching without a console."""
import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()  # batch processing starts this program again as its worker
    from leafpen.ui.app import main  # imported after, so the worker never loads the UI

    sys.exit(main())
