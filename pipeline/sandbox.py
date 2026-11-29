import json
import subprocess
import uuid
from pathlib import Path
from .common import ROOT

class InfrastructureError(RuntimeError):
    pass

class ContainerOOM(InfrastructureError):
    """Per-case resource exhaustion; safe to record and skip."""
    pass

class Sandbox:
    def __init__(self, cfg, source=None):
        self.cfg = cfg
        self.name = 'compiler-study-' + uuid.uuid4().hex
        spec = cfg['sandbox']
        self.source_path = '/src'
        cmd = ['docker', 'create', '--name', self.name, '--network', 'none',
               '--cpus', str(spec['cpus']), '--memory', spec['memory'], '--memory-swap', spec['memory'],
               '--pids-limit', str(spec['pids_limit']), '--security-opt', 'no-new-privileges',
               '--cap-drop', 'ALL', '--read-only', '--user', '65534:65534',
               '--tmpfs', f"/work:rw,nosuid,nodev,exec,size={spec['tmpfs_mb']}m,mode=1777",
               '--tmpfs', '/tmp:rw,nosuid,nodev,exec,size=128m,mode=1777']
        if spec.get('init',False):
            cmd += ['--init']
        if source:
            cmd += ['--mount', 'type=bind,src=' + str(Path(source).resolve()) + ',dst=/src,readonly']
        for option, target in (('_lego_native_dir','/lego-native'),('_lego_database_dir','/lego-db'),
                               ('_whitefox_native_dir','/whitefox-native'),('_feature_native_dir','/native')):
            if cfg.get(option):
                cmd += ['--mount', 'type=bind,src=' + str(Path(cfg[option]).resolve()) + ',dst=' + target + ',readonly']
        profile_state = cfg.get('_measurement_profile_state')
        if profile_state:
            cmd += ['--mount', 'type=bind,src=' + str(Path(profile_state).resolve()) + ',dst=/metric-state,readonly']
        coverage_dir = cfg.get('measurement', {}).get('coverage', {}).get('toolchain_dir')
        if coverage_dir and Path(coverage_dir).is_dir():
            cmd += ['--mount', 'type=bind,src=' + str(Path(coverage_dir).resolve()) + ',dst=/coverage-tools,readonly']
        cmd += ['--mount', 'type=bind,src=' + str(ROOT / 'third_party') + ',dst=/tools,readonly',
                spec['image'], 'sleep', 'infinity']
        self._call(cmd)
        try:
            self._call(['docker', 'start', self.name])
        except BaseException:
            self.close()
            raise

    @staticmethod
    def _call(argv, **kwargs):
        p = subprocess.run(argv, capture_output=True, text=True, timeout=kwargs.pop('timeout', 60), **kwargs)
        if p.returncode:
            raise InfrastructureError(p.stderr.strip() or p.stdout.strip())
        return p.stdout

    def run(self, argv, timeout, cwd='/work'):
        spec = {'argv': argv, 'timeout': timeout, 'cwd': cwd,
                'output_limit': self.cfg['sandbox']['output_limit_bytes'],
                'file_limit': self.cfg['sandbox'].get('file_limit_bytes', 64 * 1024**2)}
        result = None
        error = None
        try:
            raw = self._call(['docker', 'exec', '-i', self.name, 'python3', '/opt/worker.py'],
                             input=json.dumps(spec), timeout=timeout + 20)
            result = json.loads(raw)
        except (InfrastructureError, subprocess.TimeoutExpired, ValueError) as exc:
            error = exc
        # Inspect even when docker exec failed: OOM can kill the worker before JSON output.
        state = json.loads(self._call(['docker', 'inspect', '--format', '{{json .State}}', self.name]))
        if state.get('OOMKilled'):
            raise ContainerOOM('Container OOM: resource exhaustion, not a compiler bug') from error
        if error is not None:
            raise InfrastructureError('Container worker failed: ' + str(error)) from error
        if result.get('infrastructure_error'):
            raise InfrastructureError(result['infrastructure_error'])
        return result

    def copy_out(self, source, destination):
        # docker cp reads the container layer, not tmpfs; read files through exec.
        import base64
        target = Path(destination).resolve()
        target.mkdir(parents=True, exist_ok=True)
        code = "import pathlib,json,base64,sys; p=pathlib.Path(sys.argv[1]); print(json.dumps({str(f.relative_to(p)):base64.b64encode(f.read_bytes()).decode() for f in p.rglob('*') if f.is_file() and not f.is_symlink()}))"
        raw = self._call(['docker', 'exec', self.name, 'python3', '-c', code, source])
        for name, content in json.loads(raw).items():
            path = (target / name).resolve()
            if not path.is_relative_to(target):
                raise InfrastructureError('Unsafe archive path')
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(base64.b64decode(content))

    def close(self):
        subprocess.run(['docker', 'rm', '-f', self.name], capture_output=True, timeout=30)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

class InContainerSandbox:
    """Only for C-Reduce interestingness inside the already isolated container."""
    def __init__(self, cfg, source):
        import os, sys
        if os.environ.get('COMPILER_STUDY_ORACLE') != '1':
            raise InfrastructureError('Direct execution is restricted to the reduction container')
        sys.path.insert(0, '/opt')
        from worker import invoke
        self.invoke = invoke
        self.cfg, self.source_path = cfg, str(Path(source).resolve())

    def run(self, argv, timeout, cwd='/work'):
        return self.invoke({'argv': argv, 'timeout': timeout, 'cwd': cwd,
                            'output_limit': self.cfg['sandbox']['output_limit_bytes']})
