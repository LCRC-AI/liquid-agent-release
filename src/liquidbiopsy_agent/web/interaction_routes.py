"""Local user review and explicit attachment routes, never model tools."""
from pathlib import Path
import re
from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, Response
from liquidbiopsy_agent.agent import skill_reviews
from liquidbiopsy_agent.agent.image_inputs import owned_image, image_bytes


def install(app,sessions):
    @app.get('/api/learning/exports/{export_id}')
    def learning_export(export_id: str, request: Request):
        # This endpoint accepts an opaque owned package identifier, never paths.
        if request.query_params or not re.fullmatch(r'[a-f0-9]{32}', export_id):
            raise HTTPException(404, 'Learning package unavailable.')
        from liquidbiopsy_agent.agent.behavior_learning import resolve_export
        try:
            path = resolve_export(export_id)
        except ValueError as exc:
            raise HTTPException(404, 'Learning package unavailable.') from exc
        if path is None:
            raise HTTPException(404, 'Learning package unavailable.')
        return FileResponse(path, media_type='application/zip', filename=path.name,
                            headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})

    @app.get('/api/agent/threads/{thread_id}/skill-proposals')
    def list_proposals(thread_id:str):
        return {'proposals':skill_reviews.proposals(thread_id)}

    @app.post('/api/agent/threads/{thread_id}/skill-proposals/{proposal_id}/review')
    def review(thread_id:str,proposal_id:str,body:dict):
        try:
            return skill_reviews.review(thread_id,proposal_id,body.get('decision'),body.get('hunk_id'))
        except ValueError as exc:
            raise HTTPException(409,str(exc)) from exc

    @app.get('/api/agent/threads/{thread_id}/image')
    def thread_image(thread_id:str,path:str):
        from liquidbiopsy_agent.agent.conversations import ConversationStore
        record=ConversationStore().read(thread_id)
        if not record or record.get('status')!='active':raise HTTPException(404,'Conversation unavailable.')
        try:
            content=image_bytes(owned_image(thread_id,path))
            return Response(content,media_type='image/png',headers={'Cache-Control':'private, no-store'})
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc

    @app.get('/api/session/{session_id}/image')
    def image(session_id:str,path:str):
        sess=sessions.get(session_id)
        if sess is None:raise HTTPException(404,'Session not found.')
        try:
            content=image_bytes(owned_image(sess.conversation_id or session_id,path))
            return Response(content,media_type='image/png',headers={'Cache-Control':'private, no-store'})
        except ValueError as exc:
            raise HTTPException(400,str(exc)) from exc

    @app.post('/api/agent/threads/{thread_id}/figure-selection')
    def persistent_figure_selection(thread_id:str,body:dict):
        from liquidbiopsy_agent.agent.conversations import ConversationStore
        from liquidbiopsy_agent.agent.figure_selections import crop
        record=ConversationStore().read(thread_id)
        if not record or record.get('status')!='active':
            raise HTTPException(409,'Open an active conversation before selecting a figure.')
        try:
            # crop resolves every image/map/table against this conversation's
            # owned root; knowing another task's path grants no access.
            return crop(thread_id,Path(str(body.get('path',''))),body.get('bounds',[]))
        except (ValueError,PermissionError,OSError) as exc:
            raise HTTPException(400,str(exc)) from exc

    @app.post('/api/session/{session_id}/figure-selection')
    def figure_selection(session_id:str,body:dict):
        from .app import _require_session_artifact
        from liquidbiopsy_agent.agent.conversations import ConversationStore
        from liquidbiopsy_agent.agent.figure_selections import crop
        sess=sessions.get(session_id)
        if sess is None:raise HTTPException(404,'Session not found.')
        thread=sess.conversation_id or session_id
        record=ConversationStore().read(thread)
        if not record or record.get('status')!='active':raise HTTPException(409,'Open an active conversation before selecting a figure.')
        try:
            path=_require_session_artifact(sess,str(body.get('path','')),path_kind='figure selection')
            return crop(thread,path,body.get('bounds',[]))
        except (ValueError,PermissionError,OSError) as exc:
            raise HTTPException(400,str(exc)) from exc
