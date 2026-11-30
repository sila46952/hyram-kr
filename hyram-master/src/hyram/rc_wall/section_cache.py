"""Exact-input, source-versioned cache for converged built-in M5 results."""
import hashlib
import os
import pickle
from pathlib import Path
from uuid import uuid4


def cache_key(autoconfig, controls):
    from .m4 import MaterialModel, StrainRateIndependentDIFProvider
    from .ufc_fixed_dif import UFCFarBendingDIF
    from .autoconfig import ZeroFiberStrainRateProvider
    from .m5 import M5_RESULT_VERSION
    v = autoconfig.values
    model = v.get('material_model')
    if (type(model) is not MaterialModel or
        type(model.dif_provider) not in (StrainRateIndependentDIFProvider, UFCFarBendingDIF) or
        type(v.get('strain_rate_provider')) is not ZeroFiberStrainRateProvider):
        return None
    names = ('design', 'steel_layer_coordinates_m', 'steel_area_each_face_m2',
             'concrete_parameters', 'steel_parameters', 'localization_length_m',
             'concrete_ultimate_strain', 'm5_config')
    if any(k not in v for k in names):
        return None
    inputs = ({k:v[k] for k in names}, vars(model.dif_provider),
              type(model.dif_provider).__name__, vars(v['strain_rate_provider']),
              controls, M5_RESULT_VERSION)
    digest = hashlib.sha256(pickle.dumps(inputs, protocol=5))
    for path in sorted(Path(__file__).parent.glob('*.py')):
        digest.update(path.name.encode()); digest.update(path.read_bytes())
    return digest.hexdigest()


def cached_section(autoconfig, controls, calculate, directory=None):
    from .m5 import M5_RESULT_VERSION
    key = cache_key(autoconfig, controls)
    if key is None:
        return calculate(), False
    root = Path(directory) if directory is not None else Path(
        os.environ.get('LOCALAPPDATA', str(Path.home())))/'HyRAM-KR'/'m5_cache'
    path = root/(key+'.pkl')
    try:
        with path.open('rb') as stream:
            saved_key, result = pickle.load(stream)
        if (saved_key == key and result[0].status == 'OK'
                and result[1].status == 'PASS'
                and getattr(result[0], 'result_version', None) == M5_RESULT_VERSION
                and getattr(result[0], 'ultimate_status', None) == 'ESTABLISHED'):
            return result, True
    except (OSError, ValueError, EOFError, pickle.UnpicklingError, AttributeError, TypeError):
        pass
    result = calculate()
    if (result[0] is not None and result[0].status == 'OK'
            and result[1].status == 'PASS'
            and getattr(result[0], 'result_version', None) == M5_RESULT_VERSION
            and getattr(result[0], 'ultimate_status', None) == 'ESTABLISHED'):
        try:
            root.mkdir(parents=True, exist_ok=True)
            temporary = root/(key+'.'+uuid4().hex+'.tmp')
            with temporary.open('wb') as stream:
                pickle.dump((key, result), stream, protocol=5)
            temporary.replace(path)
        except OSError:
            pass  # Storage failure must not invalidate a calculated response.
    return result, False
