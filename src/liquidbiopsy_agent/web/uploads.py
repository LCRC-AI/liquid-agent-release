"""Bounded local attachment ingestion; validate the entire batch before writing."""
import base64
import mimetypes
import re
from pathlib import Path
from uuid import uuid4
from liquidbiopsy_agent.agent.conversations import ConversationStore
from liquidbiopsy_agent.agent.image_inputs import normalized_image


def store_uploads(thread_id,files):
    if not isinstance(files,list) or not 1<=len(files)<=16:raise ValueError('Select between 1 and 16 files.')
    validated=[];total=0;images=0
    for item in files:
        if not isinstance(item,dict):raise ValueError('Each file must be an object.')
        name=Path(str(item.get('name') or 'attachment').replace('\\','/')).name
        name=re.sub(r'[^\w. -]','_',name)[:180] or 'attachment'
        raw=str(item.get('content_base64') or '')
        if len(raw)>70_000_000:raise ValueError('File exceeds the 50 MB upload limit.')
        try:content=base64.b64decode(raw.split(',',1)[-1],validate=True)
        except Exception as exc:raise ValueError('Could not decode attachment.') from exc
        total+=len(content)
        if len(content)>50*1024*1024 or total>100*1024*1024:raise ValueError('Upload exceeds the file or batch size limit.')
        mime=str(item.get('type') or mimetypes.guess_type(name)[0] or 'application/octet-stream')
        if mime.startswith('image/') or Path(name).suffix.lower() in {'.png','.jpg','.jpeg','.webp','.gif','.svg','.heic','.bmp','.tiff'}:
            content=normalized_image(content);mime='image/png';images+=1
        validated.append((name,mime,content))
    if images>4:raise ValueError('Attach at most four images per message.')
    store=ConversationStore()
    owned=Path(store.ensure(thread_id)['output_root'])
    if owned.resolve()!=owned or any(p.is_symlink() for p in (owned,*owned.parents)):
        raise ValueError('The upload output directory cannot be an alias.')
    root=store.output_root(thread_id)/'uploads'
    if root.is_symlink():raise ValueError('The upload directory cannot be an alias.')
    root.mkdir(parents=True,exist_ok=True)
    written=[];result=[]
    try:
        for name,mime,content in validated:
            target=root/(uuid4().hex+'-'+name)
            if mime=='image/png':target=target.with_suffix('.png')
            with target.open('xb') as f:f.write(content)
            written.append(target)
            from liquidbiopsy_agent.agent.uploaded_attachment_review import write_upload_receipt
            attachment_id, receipt_path = write_upload_receipt(thread_id, target,
                name=name, mime=mime, content=content)
            written.append(receipt_path)
            result.append({'attachment_id':attachment_id,'name':name,'path':str(target),'size_bytes':len(content),'mime':mime})
        return result
    except BaseException:
        for p in written:p.unlink(missing_ok=True)
        raise
