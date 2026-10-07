"""Preserve the pandas assertion API needed by production statsmodels.

Nuitka 4.2.2's anti-bloat hook replaces pandas.testing with None. Restore
that one public module import without enabling pandas.tests or pytest.
"""
import ast
import hashlib
from pathlib import Path

from nuitka.plugins.PluginBase import NuitkaPluginBase


class RestorePandasTesting(NuitkaPluginBase):
    plugin_name = "release-restore-pandas-testing"
    plugin_desc = "Keep the real pandas testing assertion API required by statsmodels."

    def onModuleSourceCode(self, module_name, source_filename, source_code):
        if str(module_name) != "pandas":
            return source_code
        tree = ast.parse(source_code, filename=source_filename)
        matches = [
            node for node in tree.body
            if isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "testing"
            and isinstance(node.value, ast.Constant)
            and node.value.value is None
        ]
        if len(matches) != 1:
            self.sysexit("Expected exactly one pandas testing = None anti-bloat assignment; got %d." % len(matches))
        node = matches[0]
        lines = source_code.splitlines(keepends=True)
        if node.lineno != node.end_lineno or lines[node.lineno - 1].strip() != "testing = None":
            self.sysexit("Unexpected pandas testing assignment shape; refusing source change.")
        ending = "\r\n" if lines[node.lineno - 1].endswith("\r\n") else "\n"
        lines[node.lineno - 1] = "from . import testing" + ending
        updated = "".join(lines)
        ast.parse(updated, filename=source_filename)
        return updated

    def getCacheContributionValues(self, module_name):
        if str(module_name) == "pandas":
            return (self.plugin_name, hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
        return ()
