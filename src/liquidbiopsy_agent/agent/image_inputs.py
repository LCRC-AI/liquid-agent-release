"""Explicit user image attachments; dataset/result files are never auto-disclosed."""
from __future__ import annotations
import base64
import io
from pathlib import Path
from uuid import uuid4
from PIL import Image, ImageOps
from .conversations import ConversationStore

MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_IMAGE_PIXELS = 32_000_000


def image_bytes(path):
    path=Path(path)
    if not path.is_file() or path.stat().st_size > MAX_IMAGE_BYTES:
        raise ValueError('Images must be existing files no larger than 20 MB.')
    return normalized_image(path.read_bytes())


def normalized_image(content):
    if len(content)>MAX_IMAGE_BYTES:raise ValueError("Images must be no larger than 20 MB.")
    try:
        with Image.open(io.BytesIO(content)) as im:
            if im.format not in {'PNG','JPEG','WEBP','GIF'} or getattr(im,'n_frames',1)!=1:
                raise ValueError('Use PNG, JPEG, WebP or a non-animated GIF.')
            if im.width * im.height > MAX_IMAGE_PIXELS:
                raise ValueError('Image exceeds the 32 megapixel limit.')
            im.load()
            normalized=ImageOps.exif_transpose(im).convert('RGBA')
            clean=Image.new('RGB', normalized.size, 'white')
            clean.paste(normalized, mask=normalized.getchannel('A'))
            out=io.BytesIO();clean.save(out,format='PNG')
            if out.tell()>MAX_IMAGE_BYTES:raise ValueError('Decoded image exceeds 20 MB; export a smaller image.')
            return out.getvalue()
    except (OSError,Image.DecompressionBombError) as exc:
        raise ValueError('The attachment is not a supported, readable image.') from exc


def owned_image(thread_id,path):
    root=(ConversationStore().output_root(thread_id)/'uploads').resolve()
    p=Path(path).resolve()
    if not p.is_relative_to(root) or p.is_symlink():
        raise ValueError('Images must be uploaded into this conversation.')
    return p


def inputs(thread_id,paths):
    if len(paths)>4:raise ValueError('Attach at most four images per message.')
    return [{'type':'image','url':'data:image/png;base64,'+base64.b64encode(image_bytes(owned_image(thread_id,p))).decode()}
            for p in paths]


def attach_cli(thread_id,path):
    content=image_bytes(Path(path).expanduser())
    folder=ConversationStore().output_root(thread_id)/'uploads';folder.mkdir(parents=True,exist_ok=True)
    target=folder/(uuid4().hex+'.png');target.write_bytes(content)
    return str(target)
