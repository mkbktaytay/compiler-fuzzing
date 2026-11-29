"""Cross-process limits shared by accelerated measurement commands."""
from contextlib import contextmanager
import fcntl
from pathlib import Path
import time
from .common import ROOT

GLOBAL_WORKERS=3

def available_memory():
    for line in Path('/proc/meminfo').read_text().splitlines():
        if line.startswith('MemAvailable:'):return int(line.split()[1])*1024
    return 0

class ResourceSlots:
    def __init__(self,root=None,memory_floor=2304*1024**2):
        self.root=Path(root or ROOT/'logs/measurement-resource-slots')
        self.root.mkdir(parents=True,exist_ok=True)
        self.memory_floor=memory_floor

    @contextmanager
    def lease(self,stop,export=False):
        held=[]
        try:
            # Serialize exporters before acquiring all worker slots. This avoids
            # two exporters each holding part of the capacity and deadlocking.
            if export:
                gate=(self.root/'export.lock').open('a')
                while True:
                    if stop.is_set():gate.close();raise InterruptedError('Stopped while waiting for export slot')
                    try:fcntl.flock(gate,fcntl.LOCK_EX|fcntl.LOCK_NB);break
                    except BlockingIOError:stop.wait(.2)
                held.append(gate)
            targets=range(GLOBAL_WORKERS) if export else None
            while True:
                if stop.is_set():raise InterruptedError('Stopped while waiting for measurement slot')
                if not export and available_memory()<self.memory_floor:
                    stop.wait(.5);continue
                for index in targets if export else range(GLOBAL_WORKERS):
                    stream=(self.root/f'worker-{index}.lock').open('a')
                    try:fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    except BlockingIOError:stream.close();continue
                    held.append(stream)
                    if not export:
                        yield index
                        return
                    # Export acquires slots progressively; worker leases hold
                    # just one slot and cannot form a circular wait.
                    targets=[i for i in targets if i!=index]
                    break
                if export and not targets:
                    yield 'export'
                    return
                stop.wait(.2)
        finally:
            for stream in reversed(held):
                fcntl.flock(stream,fcntl.LOCK_UN);stream.close()
