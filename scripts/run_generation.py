#!/usr/bin/env python3
import sys
from run_experiment import main
if __name__ == '__main__':
    sys.argv.append('--generation-only')
    main()
