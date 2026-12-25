import multiprocessing
import sys

from desktop_pet.app import main

if __name__ == '__main__':
    # External plugins in a frozen build must not write caches beside the EXE.
    if getattr(sys, 'frozen', False):
        sys.dont_write_bytecode = True
    multiprocessing.freeze_support()
    main()
