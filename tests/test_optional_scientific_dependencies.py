"""The normal controller must start without optional model/extraction engines."""
import subprocess
import sys


def test_base_tool_schemas_load_without_optional_deep_learning_engines():
    code = '''
import importlib.abc, sys
class MissingOptional(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'torch', 'pytorch_lightning', 'h5py', 'mofapy2', 'asari', 'lmfit'}:
            raise ImportError('Optional engine deliberately unavailable for base-startup acceptance.')
sys.meta_path.insert(0, MissingOptional())
from liquidbiopsy_agent.agent.scientific_tools import ScientificTools, TOOL_MODELS
from liquidbiopsy_agent.cli import parse_args
assert 'configure_fragment_length_tf' in TOOL_MODELS
assert 'configure_cna_monitoring' in TOOL_MODELS
assert 'configure_read_error_model' in TOOL_MODELS
assert 'configure_exai_representation' in TOOL_MODELS
assert 'configure_genellm_representation' in TOOL_MODELS
from liquidbiopsy_agent.analysis.fragment_length_tumor_fraction import FragleResearchNetwork
try:
    FragleResearchNetwork(4)
except ImportError as error:
    assert 'fragment-length-tf' in str(error)
else:
    raise AssertionError('No substitute or random network may run without its optional engine.')
'''
    result = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
