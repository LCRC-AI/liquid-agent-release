"""Private per-user storage, independent of installation and task input disks."""
from __future__ import annotations

import json
import os
from pathlib import Path
import platform
import subprocess
import shutil
from .resources import application_root, is_packaged


def config_root() -> Path:
    if os.getenv('LIQUID_AGENT_USER_DATA_DIR'):
        selected = Path(os.environ['LIQUID_AGENT_USER_DATA_DIR']).expanduser()
        if not selected.is_absolute():
            raise ValueError('The selected user data directory must be absolute.')
        if selected.parts[:2] == ('/', 'Volumes') and (
                len(selected.parts) < 3 or not Path(*selected.parts[:3]).is_mount()):
            raise FileNotFoundError('The selected user data volume is unavailable. Reconnect it before starting Liquid Agent.')
        root = selected.resolve()
        if os.getenv('LIQUID_AGENT_INSTALLED_USER_DATA') == '1':
            marker = root / '.liquid-agent-user-data.json'
            if not root.is_dir() or marker.is_symlink() or not marker.is_file():
                raise FileNotFoundError('The selected user data directory is unavailable or incomplete. Reconnect it before starting Liquid Agent.')
            try:
                owner = json.loads(marker.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                owner = None
            if owner != {'schema_version': 1, 'path': str(root)}:
                raise ValueError('The selected user data directory has a conflicting ownership marker.')
        return root
    if os.getenv('LIQUIDBIOPSY_CONFIG_DIR'):
        return Path(os.environ['LIQUIDBIOPSY_CONFIG_DIR']).expanduser().resolve()
    if platform.system() == 'Darwin':
        return Path.home() / 'Library/Application Support/liquidbiopsy_agent'
    if platform.system() == 'Windows':
        local = Path(os.getenv('LOCALAPPDATA') or Path.home() / 'AppData/Local') / 'liquidbiopsy_agent'
        legacy = Path(os.getenv('APPDATA') or Path.home() / 'AppData/Roaming') / 'liquidbiopsy_agent'
        # Keep existing settings reachable during upgrades. New installations
        # use LocalAppData and do not opt users into Windows roaming storage.
        if not local.exists() and legacy.is_dir():
            return legacy
        return local
    return Path(os.getenv('XDG_CONFIG_HOME') or Path.home() / '.config') / 'liquidbiopsy_agent'


def private_directory(path: Path) -> Path:
    if path.is_symlink():
        raise ValueError('Private application storage must not be a symbolic link.')
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name == 'nt':
        # Replace the DACL, including any pre-existing explicit broad grants.
        # Native account SIDs avoid ambiguous/localized user and group names.
        # The path is data in the environment, never interpolated into code.
        script = """
$ErrorActionPreference = 'Stop'
$path = $env:LIQUID_AGENT_PRIVATE_DIRECTORY
# Edit only the DACL. Replacing owner or audit sections requires
# privileges an ordinary user should not need for their own folder.
$acl = [System.IO.Directory]::GetAccessControl(
    $path, [System.Security.AccessControl.AccessControlSections]::Access)
$acl.SetAccessRuleProtection($true, $false)
foreach ($rule in @($acl.Access)) {
    [void]$acl.RemoveAccessRuleSpecific($rule)
}
$ownerSid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
$systemSid = [System.Security.Principal.SecurityIdentifier]::new('S-1-5-18')
foreach ($sid in @($ownerSid, $systemSid)) {
    $rule = [System.Security.AccessControl.FileSystemAccessRule]::new(
        $sid, 'FullControl', 'ContainerInherit, ObjectInherit', 'None', 'Allow')
    $acl.AddAccessRule($rule)
}
[System.IO.Directory]::SetAccessControl($path, $acl)
"""
        subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script],
                       env={**os.environ, 'LIQUID_AGENT_PRIVATE_DIRECTORY': str(path)},
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    else:
        path.chmod(0o700)
    return path


def initialize() -> dict:
    from .agent.task_memory import user_memory_root
    from .agent.skills import get_user_skill_root
    root = private_directory(config_root())
    selected = bool(os.getenv('LIQUID_AGENT_USER_DATA_DIR'))
    paths = {'configuration': root, 'credentials': root / 'credentials',
             'memory': user_memory_root(), 'skills': get_user_skill_root(),
             'behavior_learning': root / 'behavior-learning',
             'tasks': root / 'tasks' if selected else Path(os.getenv('LIQUID_BIOPSY_TASK_STATE_ROOT') or root / 'tasks'),
             'outputs': root / 'tasks/conversations' if selected else
                        Path(os.getenv('LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT') or
                             Path(os.getenv('LIQUID_BIOPSY_TASK_STATE_ROOT') or root / 'tasks') / 'conversations')}
    if selected:
        paths['models'] = root / 'models'
    # Preserve accepted personal data from older editable installations. Copy
    # only when the new destination is empty; never overwrite or remove history.
    repository = application_root()
    legacy = [(repository / '.liquid-agent-memory', paths['memory'], 'LIQUID_AGENT_USER_MEMORY_ROOT'),
              (repository / 'skills/user', paths['skills'], 'LIQUID_BIOPSY_SKILLS_ROOT')]
    for source, destination, override in legacy:
        if not is_packaged() and not os.getenv(override) and source.is_dir() and not destination.exists():
            shutil.copytree(source, destination)
    for path in paths.values():
        private_directory(path)
    # No dataset discovery, credential lookup, network call or key migration here.
    return {key: str(value) for key, value in paths.items()}


def reject_private_source(path: Path) -> None:
    """Do not let a dataset scan ingest credentials, global memory or overlays."""
    from .agent.task_memory import user_memory_root
    from .agent.skills import get_user_skill_root
    resolved = path.expanduser().resolve()
    root = config_root().resolve()
    protected = [root / 'credentials', root / 'behavior-learning',
                 user_memory_root().resolve(), get_user_skill_root().resolve()]
    selected = bool(os.getenv('LIQUID_AGENT_USER_DATA_DIR'))
    if (resolved == root or (selected and resolved.is_relative_to(root))
            or any(resolved.is_relative_to(p) or p.is_relative_to(resolved) for p in protected)):
        raise ValueError('Choose a task dataset folder. Private application configuration, credentials and user memory cannot be attached as research data.')
    if resolved.parent == root and resolved.suffix == '.json':
        raise ValueError('Private application settings cannot be attached as research data.')


if __name__ == '__main__':
    print(json.dumps(initialize(), indent=2))
