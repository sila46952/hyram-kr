"""Lossless, disk-backed material histories. No response resampling or laws."""
from pathlib import Path
import json
import hashlib
import pickle
import numpy as np
import mmap
import shutil
import errno


def _commit_manifest(directory, state):
    temporary = directory/'batches.json.tmp'
    temporary.write_text(json.dumps(state), encoding='utf-8')
    temporary.replace(directory/'batches.json')


def _prepare_storage(directory, signature, nt, nz, nf, progress=None):
    """Commit allocation intent first; only replace our uncommitted temp files.

    Completed arrays/batches are never overwritten. Legacy checkpoints remain
    readable, but an unowned directory is deliberately not repaired in place.
    """
    manifest = directory/'batches.json'
    state = {'signature': signature, 'completed': [], 'phase': 'allocating'}
    if manifest.exists():
        state = json.loads(manifest.read_text(encoding='utf-8'))
        if state['signature'] != signature:
            raise ValueError('material history checkpoint input mismatch')
    elif any(directory.iterdir()):
        raise ValueError('Uncommitted legacy history: preserve it and choose a new storage directory')
    specs = [(f'history_{i}.npy', (nt, nz) if i <= 2 else (nt, nz, nf),
              np.dtype('bool' if i >= 6 else 'float64')) for i in range(1, 9)]
    specs.append(('rate_missing.npy', (nt, nz, nf), np.dtype('bool')))
    missing = []
    for name, shape, dtype in specs:
        path = directory/name
        if path.exists():
            data = np.load(path, mmap_mode='r')
            if data.shape != shape or data.dtype != dtype:
                raise ValueError('material history checkpoint array mismatch')
            del data
        else:
            if manifest.exists() and (state.get('phase') != 'allocating' or state['completed']):
                raise ValueError('material history checkpoint array missing')
            missing.append((name, shape, dtype))
    # Conservative header allowance and room for manifests/other small outputs.
    needed = sum(int(np.prod(shape))*dtype.itemsize + 4096
                 for _, shape, dtype in missing)
    reserve = max(64*1024**2, needed//20)
    free = shutil.disk_usage(directory).free
    if progress:
        progress(f'Material history storage: additional {needed/1024**3:.3f} GiB, '
                 f'free {free/1024**3:.3f} GiB, reserve {reserve/1024**3:.3f} GiB')
    if free < needed + reserve:
        raise OSError(errno.ENOSPC,
                      f'Material history storage needs {needed + reserve} free bytes '
                      f'(including reserve), available {free}. Free space or choose another output directory.')
    _commit_manifest(directory, state)
    for name, shape, dtype in missing:
        # A failed allocation only leaves this checkpoint-owned temporary file.
        temporary = directory/(name+'.allocating')
        data = np.lib.format.open_memmap(temporary, mode='w+', dtype=dtype, shape=shape)
        try:
            data.flush()
        finally:
            data._mmap.close()
        temporary.replace(directory/name)
    state['phase'] = 'ready'
    _commit_manifest(directory, state)
    return state


class DiskHistory:
    """A time × z × fiber sequence; pickle stores paths, not the full array."""
    def __init__(self, path):
        self.path = str(Path(path).resolve())
        self._data = None

    def array(self):
        if self._data is None:
            self._data = np.load(self.path, mmap_mode='r')
        return self._data

    def __len__(self):
        return len(self.array())

    def __getitem__(self, key):
        return self.array()[key]

    def __iter__(self):
        return iter(self.array())

    def __array__(self, dtype=None, copy=None):
        data = np.asarray(self.array(), dtype=dtype)
        return data.copy() if copy else data

    def __getstate__(self):
        return {'path': self.path}

    def __setstate__(self, state):
        self.path = state['path']
        self._data = None

    def __deepcopy__(self, memo):
        return type(self)(self.path)


def all_finite(history, batch_size=16):
    return all(np.isfinite(np.asarray(history[i:i+batch_size])).all()
               for i in range(0, len(history), batch_size))


class ChunkHistory:
    """Lossless compressed batches, loaded one batch at a time (no object pickle)."""
    def __init__(self, directory, index, count, batch_size):
        self.directory = str(Path(directory).resolve())
        self.index, self.count, self.batch_size = index, count, batch_size
        self._cache_start, self._cache = None, None

    def __getstate__(self):
        return dict(directory=self.directory, index=self.index, count=self.count,
                    batch_size=self.batch_size, _cache_start=None, _cache=None)

    def __len__(self):
        return self.count

    def __getitem__(self, key):
        if isinstance(key, slice):
            return np.asarray([self[i] for i in range(*key.indices(self.count))])
        if key < 0:
            key += self.count
        if not 0 <= key < self.count:
            raise IndexError(key)
        start = key // self.batch_size * self.batch_size
        if self._cache_start != start:
            with np.load(Path(self.directory)/f'chunk_{start}.npz', allow_pickle=False) as data:
                self._cache = data[f'h{self.index}']
            self._cache_start = start
        row = self._cache[key-start]
        if self.index == 5 and np.isnan(row).any():
            row = row.astype(object)
            row[np.isnan(np.asarray(row, dtype=float))] = None
        return row

    def __iter__(self):
        return (self[i] for i in range(self.count))

    def __array__(self, dtype=None, copy=None):
        return np.asarray(list(self), dtype=dtype)


def _write_compressed_batch(task):
    from .m6 import _section_histories
    from .compiled_history import section_histories
    start, displacement = task
    backbone, provider, height, segments, axial, directory = _worker_args
    data = section_histories(backbone, provider, displacement, height, segments, axial)
    if data is None:
        data = _section_histories(backbone, provider, displacement, height, segments, axial)
    arrays = {f'h{i}': np.asarray(data[i], dtype=bool if i >= 6 else float)
              for i in range(1, 9)}
    needed = sum(a.nbytes for a in arrays.values()) + 64*1024**2
    if shutil.disk_usage(directory).free < needed:
        raise OSError(errno.ENOSPC, 'Insufficient space for next material-history batch; completed batches retained')
    temporary = Path(directory)/f'chunk_{start}.npz.tmp'
    with temporary.open('wb') as stream:
        np.savez_compressed(stream, **arrays)
    temporary.replace(Path(directory)/f'chunk_{start}.npz')
    return start, start+len(displacement), tuple(data[i] for i in (0, 9, 10, 11, 12, 13))


def _store_compressed(result, backbone, provider, segments, axial, workers,
                      directory, batch_size, progress, probe, signature):
    from concurrent.futures import ProcessPoolExecutor
    manifest = directory/'batches.json'
    state = {'signature': signature, 'completed': [], 'format': 'npz-batches-v1'}
    if manifest.exists():
        state = json.loads(manifest.read_text(encoding='utf-8'))
        if state['signature'] != signature or state.get('format') != 'npz-batches-v1':
            raise ValueError('material history checkpoint input mismatch')
        for start in state['completed']:
            with np.load(directory/f'chunk_{start}.npz', allow_pickle=False) as data:
                for i in range(1, 9):
                    data[f'h{i}']  # Verify ZIP CRC before trusting a committed batch.
    elif any(directory.iterdir()):
        raise ValueError('Uncommitted legacy history: choose a new storage directory')
    nt, nz, nf = len(result.time_s), len(probe[0]), len(probe[9])
    per_step = 16*nz + 27*nz*nf
    reserve = 64*1024**2
    working_space = min(nt, batch_size*workers)*per_step + reserve
    free = shutil.disk_usage(directory).free
    if progress:
        progress(f'Material history lossless compression: raw estimate {nt*per_step/1024**3:.3f} GiB, '
                 f'free {free/1024**3:.3f} GiB; final compressed size depends on data')
    if free < working_space:
        raise OSError(errno.ENOSPC, 'Insufficient space for compressed history working batches and reserve')
    _commit_manifest(directory, state)
    metadata = tuple(probe[i] for i in (0, 9, 10, 11, 12, 13))
    completed = set(state['completed'])
    tasks = iter((i, result.displacement_m[i:i+batch_size])
                 for i in range(0, len(result.time_s), batch_size) if i not in completed)
    args = (backbone, provider, result.wall_height_m, segments, axial, str(directory))
    with ProcessPoolExecutor(max_workers=workers, initializer=_initialize_worker, initargs=args) as pool:
        # Bounded submission also works on Python versions without map(buffersize).
        from collections import deque
        pending = deque()
        for _ in range(workers):
            task = next(tasks, None)
            if task is not None:
                pending.append(pool.submit(_write_compressed_batch, task))
        while pending:
            start, stop, returned = pending.popleft().result()
            if returned != metadata:
                raise ValueError('parallel material history metadata mismatch')
            state['completed'].append(start)
            _commit_manifest(directory, state)
            if progress:
                progress(f'Material history: {stop}/{len(result.time_s)} time steps stored (lossless compressed)')
            task = next(tasks, None)
            if task is not None:
                pending.append(pool.submit(_write_compressed_batch, task))
    histories = [ChunkHistory(directory, i, len(result.time_s), batch_size) for i in range(1, 9)]
    return (probe[0], *histories, *probe[9:])


_worker_args = None
_worker_maps = {}


def _initialize_worker(backbone, provider, height, segments, axial, directory):
    global _worker_args, _worker_maps
    _worker_args = (backbone, provider, height, segments, axial, directory)
    _worker_maps = {}


def _mapped_output(directory, name):
    path = str(Path(directory)/name)
    if path not in _worker_maps:
        _worker_maps[path] = np.load(path, mmap_mode='r+')
    return _worker_maps[path]


def _flush_rows(target, start, stop):
    """Commit only modified rows, before publishing the batch manifest.

    Whole-file flushes repeatedly traverse multi-GB histories. Keep exact
    float64 data and durability ordering, but flush the page-aligned range.
    """
    row_bytes = target[0].nbytes
    begin = target.offset + start * row_bytes
    end = target.offset + stop * row_bytes
    aligned = begin - begin % mmap.ALLOCATIONGRANULARITY
    target._mmap.flush(aligned, end - aligned)


def _write_batch(task):
    from .m6 import _section_histories
    start, displacement = task
    backbone, provider, height, segments, axial, directory = _worker_args
    from .compiled_history import section_histories
    data = section_histories(backbone, provider, displacement, height, segments, axial)
    if data is None:
        data = _section_histories(backbone, provider, displacement, height, segments, axial)
    stop = start + len(displacement)
    for i in range(1, 9):
        # Baseline provider supplies finite rates. Missing rates are preserved
        # separately, rather than fabricated as zero.
        values = np.asarray(data[i])
        if i == 5:
            mask = _mapped_output(directory, 'rate_missing.npy')
            if values.dtype.kind in 'fiu':
                # Numeric arrays cannot contain None. Avoid object comparison
                # and two full temporary arrays for every fixed-rate batch.
                mask[start:stop] = False
                values = np.asarray(values, dtype=float)
            else:
                missing = np.equal(values, None)
                mask[start:stop] = missing
                values = np.asarray(np.where(missing, np.nan, values), dtype=float)
            _flush_rows(mask, start, stop)
        target = _mapped_output(directory, f'history_{i}.npy')
        target[start:stop] = values
        _flush_rows(target, start, stop)
    return start, stop, tuple(data[i] for i in (0, 9, 10, 11, 12, 13))


class NullableDiskHistory(DiskHistory):
    """Preserve optional strain-rate entries as None, including after pickle."""
    def __getitem__(self, key):
        values = super().__getitem__(key)
        if np.isnan(values).any():
            values = np.asarray(values, dtype=object)
            values[np.isnan(np.asarray(super().__getitem__(key)))] = None
        return values

    def __iter__(self):
        return (self[i] for i in range(len(self)))


def store_material_histories(result, backbone, provider, segments, axial,
                             workers, directory, batch_size=16, progress=None, compact=False):
    """Evaluate unchanged section queries in bounded batches to float64 files."""
    from concurrent.futures import ProcessPoolExecutor
    from .m6 import _section_histories
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    probe = _section_histories(backbone, provider, result.displacement_m[:1],
                              result.wall_height_m, segments, axial)
    metadata = tuple(probe[i] for i in (0, 9, 10, 11, 12, 13))
    nt, nz, nf = len(result.time_s), len(probe[0]), len(probe[9])
    signature = hashlib.sha256(pickle.dumps((result.time_s, result.displacement_m,
        backbone, provider, result.wall_height_m, segments, axial, batch_size))).hexdigest()
    manifest = directory/'batches.json'
    existing = json.loads(manifest.read_text(encoding='utf-8')) if manifest.exists() else {}
    if existing.get('format') == 'npz-batches-v1' or (compact and not manifest.exists()):
        return _store_compressed(result, backbone, provider, segments, axial, workers,
                                 directory, batch_size, progress, probe, signature)
    state = _prepare_storage(directory, signature, nt, nz, nf, progress)
    def commit():
        _commit_manifest(directory, state)
    commit()
    args = (backbone, provider, result.wall_height_m, segments, axial, str(directory))
    completed = set(state['completed'])
    tasks = ((i, result.displacement_m[i:i+batch_size]) for i in range(0, nt, batch_size)
             if i not in completed)
    with ProcessPoolExecutor(max_workers=workers, initializer=_initialize_worker,
                             initargs=args) as pool:
        # ``Executor.map(buffersize=...)`` is only available on Python 3.14+.
        # Submit at most one task per worker so older qualified runtimes retain
        # the same bounded memory/backpressure behavior and ordered commits.
        from collections import deque
        pending = deque()
        for _ in range(workers):
            task = next(tasks, None)
            if task is not None:
                pending.append(pool.submit(_write_batch, task))
        while pending:
            start, stop, returned_metadata = pending.popleft().result()
            if metadata != returned_metadata:
                raise ValueError('parallel material history metadata mismatch')
            state['completed'].append(start)
            commit()
            if progress and (start == 0 or stop == nt or start % (batch_size*32) == 0):
                progress(f'Material history: {stop}/{nt} time steps stored')
            task = next(tasks, None)
            if task is not None:
                pending.append(pool.submit(_write_batch, task))
    (directory/'complete.json').write_text(json.dumps(
        {'shape': [nt, nz, nf], 'axes': ['time', 'section_z', 'fiber'],
         'dtype': 'float64', 'status': 'COMPLETE', 'resampling': False}), encoding='utf-8')
    histories = [DiskHistory(directory/f'history_{i}.npy') for i in range(1, 9)]
    histories[4] = NullableDiskHistory(directory/'history_5.npy')
    return (probe[0], *histories, *probe[9:])
