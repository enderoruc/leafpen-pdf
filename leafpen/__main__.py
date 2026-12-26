import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()  # batch processing starts a worker process
    from leafpen.ui.app import main  # imported after, so the worker never loads the UI

    sys.exit(main())
