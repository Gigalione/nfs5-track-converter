#!/usr/bin/env python3
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'unleashed_stakes'))

import app

if __name__ == '__main__':
    sys.exit(app.main())
