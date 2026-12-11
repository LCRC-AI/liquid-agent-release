import pytest
from PIL import Image
from liquidbiopsy_agent.agent.image_inputs import attach_cli,inputs,image_bytes

@pytest.fixture
def image(tmp_path,monkeypatch):
    monkeypatch.setenv('LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT',str(tmp_path/'outputs'))
    monkeypatch.setenv('LIQUID_BIOPSY_TASK_STATE_ROOT',str(tmp_path/'state'))
    p=tmp_path/'figure.png';Image.new('RGB',(80,50),'blue').save(p);return p

def test_explicit_owned_image_input(image):
    path=attach_cli('a',image)
    payload=inputs('a',[path])
    assert payload[0]['type']=='image' and payload[0]['url'].startswith('data:image/png;base64,')
    with pytest.raises(ValueError):inputs('b',[path])
    with pytest.raises(ValueError):inputs('a',[str(image)])
    with pytest.raises(ValueError):inputs('a',[path]*5)

def test_invalid_and_animated_images_rejected(image):
    image.write_text('not an image')
    with pytest.raises(ValueError):image_bytes(image)
    Image.new('RGB',(30,30),'red').save(image,format='GIF',save_all=True,append_images=[Image.new('RGB',(30,30),'blue')])
    with pytest.raises(ValueError):image_bytes(image)

def test_transparent_images_keep_legible_background_and_strip_metadata(image):
    import io
    from PIL.PngImagePlugin import PngInfo
    im=Image.new('RGBA',(40,40),(0,0,0,0));metadata=PngInfo();metadata.add_text('private','do not disclose')
    im.save(image,pnginfo=metadata)
    result=Image.open(io.BytesIO(image_bytes(image)))
    assert result.getpixel((0,0))==(255,255,255) and not result.info

def test_upload_batch_is_atomic_and_mime_is_verified(image):
    import base64
    from liquidbiopsy_agent.web.uploads import store_uploads
    from liquidbiopsy_agent.agent.conversations import ConversationStore
    good={'name':'figure.png','type':'image/png','content_base64':base64.b64encode(image.read_bytes()).decode()}
    bad={'name':'bad.png','type':'image/png','content_base64':base64.b64encode(b'not an image').decode()}
    with pytest.raises(ValueError):store_uploads('test',[good,bad])
    assert not list((ConversationStore().output_root('test')/'uploads').glob('*'))
    result=store_uploads('test',[good]);assert result[0]['mime']=='image/png'

def test_image_endpoint_survives_session_restart_and_respects_ownership(image,monkeypatch):
    from fastapi.testclient import TestClient
    from liquidbiopsy_agent.web.app import create_app
    from liquidbiopsy_agent.agent.conversations import ConversationStore
    path=attach_cli('owner',image);ConversationStore().ensure('owner')
    with TestClient(create_app()) as client:
        result=client.get('/api/agent/threads/owner/image',params={'path':path})
        assert result.status_code==200 and result.headers['content-type']=='image/png'
        assert client.get('/api/agent/threads/other/image',params={'path':path}).status_code==404
        assert client.get('/api/agent/threads/owner/image',params={'path':str(image)}).status_code==400
