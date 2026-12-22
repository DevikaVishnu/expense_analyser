"""`python -m expense_analyser` runs the same command line as `expense-analyser`."""

import sys

from expense_analyser.cli import main

sys.exit(main())
