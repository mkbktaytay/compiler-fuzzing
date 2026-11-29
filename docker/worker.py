"""In-container bounded process execution. Never launch this against untrusted host input."""
import json
import os
import resource
import signal
import subprocess
import sys
import tempfile
import time

def invoke(spec):
    start = time.monotonic()
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    limit = int(spec.get('output_limit', 1048576))
    def limits():
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        file_limit = min(int(spec.get('file_limit', 64 * 1024**2)), 512 * 1024**2)
        resource.setrlimit(resource.RLIMIT_FSIZE, (file_limit, file_limit))
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        p = subprocess.Popen(spec['argv'], cwd=spec.get('cwd', '/work'),
                             stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                             env={'PATH': '/usr/bin:/bin', 'HOME': '/tmp', 'LANG': 'C',
                                  'UBSAN_OPTIONS': 'halt_on_error=1:print_stacktrace=1'},
                             start_new_session=True, preexec_fn=limits)
        timeout = False
        try:
            p.wait(timeout=spec['timeout'])
        except subprocess.TimeoutExpired:
            timeout = True
        finally:
            # Clean descendants even if a parent exits early.
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            p.wait()
        out.seek(0); err.seek(0)
        stdout, stderr = out.read(limit + 1), err.read(limit + 1)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    return {'argv': spec['argv'], 'exit_code': p.returncode, 'timeout': timeout,
            'seconds': time.monotonic() - start,
            'cpu_seconds': after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime,
            'stdout': stdout[:limit].decode('utf-8', errors='replace'),
            'stderr': stderr[:limit].decode('utf-8', errors='replace'),
            'output_limited': len(stdout) > limit or len(stderr) > limit,
            'resource_limited': p.returncode == -signal.SIGXFSZ or b'File size limit exceeded' in stderr}

if __name__ == '__main__':
    try:
        print(json.dumps(invoke(json.load(sys.stdin))))
    except Exception as exc:
        print(json.dumps({'infrastructure_error': type(exc).__name__ + ': ' + str(exc)}))
        sys.exit(1)
