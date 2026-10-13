"""Authenticated local encryption; master key lives in the OS credential store.

No plaintext fallback or network client. Headless deployments can inject a
Fernet key from their secret manager via LIQUID_AGENT_VAULT_KEY.
"""
from __future__ import annotations

import copy
import hashlib
import os
import threading

from cryptography.fernet import Fernet, InvalidToken
from filelock import FileLock

_LOCK = threading.RLock()


def _fernet(*, create: bool) -> Fernet:
    from liquidbiopsy_agent.user_storage import config_root, private_directory
    override = os.getenv('LIQUID_AGENT_VAULT_KEY')
    if override:
        try:
            return Fernet(override.encode('ascii'))
        except (ValueError, UnicodeError):
            raise ValueError('LIQUID_AGENT_VAULT_KEY must be a valid Fernet key from your secret manager.') from None
    try:
        # Select native encrypted stores explicitly; never load a plaintext/plugin backend.
        import platform
        if platform.system() == 'Darwin':
            from keyring.backends.macOS import Keyring
        elif platform.system() == 'Windows':
            from keyring.backends.Windows import WinVaultKeyring as Keyring
        else:
            from keyring.backends.SecretService import Keyring
        backend = Keyring()
        if platform.system() == 'Windows':
            # keyring defaults to enterprise persistence, which permits roaming.
            backend.persist = 'local machine'
        service = 'liquidbiopsy-agent-vault-' + hashlib.sha256(str(config_root()).encode()).hexdigest()[:24]
        lock_path = private_directory(config_root() / 'credentials') / 'vault.lock'
        # CLI and Web can initialize together; only one process may create the
        # master key, otherwise one process can strand the other's ciphertext.
        with _LOCK, FileLock(str(lock_path), timeout=30, mode=0o600):
            key = backend.get_password(service, 'local-master-key')
            if not key and create:
                key = Fernet.generate_key().decode('ascii')
                backend.set_password(service, 'local-master-key', key)
                key = backend.get_password(service, 'local-master-key')
            if not key:
                raise ValueError('missing key')
        return Fernet(key.encode('ascii'))
    except Exception:
        raise ValueError('Secure credential storage is unavailable or locked. Unlock the OS keychain (Linux: Secret Service), or supply LIQUID_AGENT_VAULT_KEY from a secret manager. No plaintext key was saved.') from None


def seal(data: dict) -> dict:
    result = copy.deepcopy(data)
    cipher = None
    def visit(value):
        nonlocal cipher
        if isinstance(value, dict):
            if value.get('api_key'):
                if cipher is None:
                    cipher = _fernet(create=True)
                value['api_key_encrypted'] = cipher.encrypt(str(value.pop('api_key')).encode()).decode('ascii')
            else:
                value.pop('api_key', None)
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)
    visit(result)
    return result


def unseal(data: dict) -> dict:
    result = copy.deepcopy(data)
    cipher = None
    def visit(value):
        nonlocal cipher
        if isinstance(value, dict):
            if 'api_key_encrypted' in value:
                try:
                    if cipher is None:
                        cipher = _fernet(create=False)
                    value['api_key'] = cipher.decrypt(value.pop('api_key_encrypted').encode()).decode()
                except (InvalidToken, AttributeError, UnicodeError):
                    raise ValueError('Stored credentials cannot be decrypted. Restore the original OS keychain or vault key; the encrypted file was preserved.') from None
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)
    visit(result)
    return result
