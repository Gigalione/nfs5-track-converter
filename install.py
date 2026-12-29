#!/usr/bin/env python3
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'unleashed_stakes'))

if __name__ == '__main__':
    try:
        import gui
    except ImportError as e:
        sys.exit('The window needs tkinter, which some Python installs leave out (%s).\n'
                 'Use cli.py instead, or install python3-tk / re-run the Python installer with "tcl/tk" ticked.' % e)
    gui.main()
