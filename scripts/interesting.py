#!/usr/bin/env python3
"""C-Reduce oracle; executed only inside an isolated experiment container."""
import os
import sys
from pathlib import Path
sys.path.insert(0, '/opt/framework')
from pipeline.common import load
from pipeline.differential import evaluate
from pipeline.sandbox import InContainerSandbox

def main():
    if os.getenv('COMPILER_STUDY_ORACLE') != '1':
        return 1
    spec = load('/work/reduction-spec.json')
    source = Path.cwd()
    try:
        result = evaluate(spec['config'], spec['generation'], InContainerSandbox(spec['config'], source))
        return 0 if any(f['signature'] == spec['failure']['signature'] and f['eligible'] for f in result['failures']) else 1
    except Exception:
        return 1

if __name__ == '__main__':
    sys.exit(main())
