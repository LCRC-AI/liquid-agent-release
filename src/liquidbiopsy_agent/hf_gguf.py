"""Model-card-screened installer menu and retained verified-download utility."""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

import httpx

def catalog() -> list[dict]:
    # The previous Qwen3 GGUF entries were text-only. Retired from installation;
    # retain the checksum download helper for reviewed future multimodal bundles.
    return []


def retired_reason(model: str) -> str | None:
    """Only previously offered text-only Qwen3 models, not Qwen3.5/3.8 VLMs."""
    size = r"(?:0\.6|1\.7|4|8|14|32)b"
    if re.fullmatch(rf"(?:(?:hf\.co/)?Qwen/Qwen3-{size}(?:-GGUF)?(?::[^/]+)?|qwen3:{size}(?:-[^/]+)?)", model, re.I):
        return "Retired from supported local models: this Qwen3 checkpoint is text-only and cannot accept multiple images. Choose a reviewed multimodal model."
    return None


def choose(*, input_fn=None, output=print) -> dict:
    input_fn = input_fn or input
    from .local_model_catalog import connection_presets
    from .local_setup import RECOMMENDATIONS, MUSE_SPEC, model_spec
    # Preserve the original four installer choices at their historical numbers.
    rows = [model_spec(row) for row in [*RECOMMENDATIONS, MUSE_SPEC, *connection_presets()]]
    output('Local model selection (multiple images, conversation, tools and long tasks required)')
    for i, row in enumerate(rows, 1):
        output(f"  {i}. {row['model']} — download {row['weights_gib']:.1f} GiB, estimated working memory {row['working_gib'] * max(1, row['context_tokens'] / row.get('estimate_context_tokens', 32768)):.1f} GiB, context {row['context_tokens']}")
    output('Screened using official model cards. Real multi-image, tool and long-task testing is pending on the target device.')
    output('Reviewed vision models use Ollama. RAM/GPU and disk checks follow your choice; real task quality needs target-device testing.')
    while True:
        selected = input_fn('Enter a model number, or q to cancel: ').strip()
        if selected.lower() == 'q':
            raise ValueError('Local installation cancelled; no model downloaded.')
        if selected.isdecimal() and 1 <= int(selected) <= len(rows):
            return rows[int(selected) - 1]
        output('Please enter one of the displayed numbers.')


def download(row: dict, directory: Path, *, progress=print) -> Path:
    root = directory / 'huggingface' / row['hf_repo'].replace('/', '--') / row['revision']
    root.mkdir(parents=True, exist_ok=True)
    target = root / row['hf_file']
    def digest(path):
        with path.open('rb') as stream:
            return hashlib.file_digest(stream, 'sha256').hexdigest()
    if target.is_file() and target.stat().st_size == row['download_bytes'] and digest(target) == row['sha256']:
        return target
    temporary = target.with_suffix('.gguf.partial')
    url = f"https://huggingface.co/{row['hf_repo']}/resolve/{row['revision']}/{row['hf_file']}"
    progress(f"Downloading {row['hf_repo']} at revision {row['revision']} (Apache-2.0).")
    hasher, size = hashlib.sha256(), 0
    try:
        with httpx.Client(timeout=120, follow_redirects=True) as client, client.stream('GET', url) as response:
            response.raise_for_status()
            with temporary.open('wb') as stream:
                for chunk in response.iter_bytes(1024 * 1024):
                    stream.write(chunk)
                    hasher.update(chunk)
                    size += len(chunk)
                    if size > row['download_bytes']:
                        raise ValueError('HF model download exceeds its reviewed size.')
        if size != row['download_bytes'] or hasher.hexdigest() != row['sha256']:
            raise ValueError('HF model checksum/size mismatch; the model was not imported.')
        os.replace(temporary, target)
        return target
    finally:
        temporary.unlink(missing_ok=True)
