import {useEffect,useLayoutEffect,useRef,useState,type RefObject} from 'react';
import {t} from './i18n';
export type RegionAttachment={conversation_id:string;name:string;path:string;size_bytes:number;mime:string;selection:{selection_id:string;mapping_status:string;selected_marks:number;unit:string|null}};
export type RegionActions={prepare:(bounds:number[])=>Promise<RegionAttachment>;submit:(attachment:RegionAttachment,question:string)=>Promise<void>;disabled?:boolean};

/** Pointer coordinates are converted against the displayed image, after zoom/pan. */
export function FigureRegion({image,actions,close}:{image:RefObject<HTMLImageElement>;actions:RegionActions;close:()=>void}) {
  const popover=useRef<HTMLDivElement>(null);
  const [popoverHeight,setPopoverHeight]=useState(112);
  const host=useRef<HTMLDivElement>(null), start=useRef<number[]|null>(null), generation=useRef(0), input=useRef<HTMLInputElement>(null);
  const [box,setBox]=useState<number[]|null>(null),[prepared,setPrepared]=useState<RegionAttachment|null>(null),[question,setQuestion]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false);
  const [drawing,setDrawing]=useState(false);
  useEffect(()=>{host.current?.focus({preventScroll:true});},[]);
  useEffect(()=>()=>{generation.current++;},[]);
  useEffect(()=>{if(prepared)input.current?.focus();},[prepared]);
  const point=(x:number,y:number)=>{
    const r=image.current!.getBoundingClientRect(),im=image.current!;
    return [Math.max(0,Math.min(im.naturalWidth,(x-r.left)/r.width*im.naturalWidth)),Math.max(0,Math.min(im.naturalHeight,(y-r.top)/r.height*im.naturalHeight))];
  };
  const rect=()=>{
    if(!box||!image.current||!host.current)return null;
    const r=image.current.getBoundingClientRect(),h=host.current.getBoundingClientRect(),sx=r.width/image.current.naturalWidth,sy=r.height/image.current.naturalHeight;
    return {left:r.left-h.left+box[0]*sx,top:r.top-h.top+box[1]*sy,width:(box[2]-box[0])*sx,height:(box[3]-box[1])*sy};
  };
  const submit=async()=>{
    if(!prepared||busy||actions.disabled)return;
    setBusy(true);setError('');
    try{await actions.submit(prepared,question.trim());close();}catch(e){setError(e instanceof Error?e.message:String(e));setBusy(false);}
  };
  useLayoutEffect(()=>{const el=popover.current;if(!el)return;const observer=new ResizeObserver(()=>setPopoverHeight(el.offsetHeight));observer.observe(el);return ()=>observer.disconnect();},[box,prepared,error]);
  const r=rect(),height=host.current?.clientHeight||300,width=host.current?.clientWidth||300;
  return <div ref={host} className="figure-region-overlay" tabIndex={0} role="group" aria-label={t('Select figure region')}
    onKeyDown={e=>{if(e.key==='Escape'&&!busy){e.preventDefault();e.stopPropagation();close();}}}
    onPointerDown={e=>{
      if(e.button!==0||busy||prepared||!image.current)return;
      const im=image.current.getBoundingClientRect();if(e.clientX<im.left||e.clientX>im.right||e.clientY<im.top||e.clientY>im.bottom)return;
      e.preventDefault();start.current=point(e.clientX,e.clientY);setDrawing(true);setBox([...start.current,...start.current]);setError('');e.currentTarget.setPointerCapture(e.pointerId);
    }}
    onPointerMove={e=>{if(!start.current)return;const p=point(e.clientX,e.clientY),a=start.current;setBox([Math.min(a[0],p[0]),Math.min(a[1],p[1]),Math.max(a[0],p[0]),Math.max(a[1],p[1])]);}}
    onPointerCancel={()=>{start.current=null;setDrawing(false);setBox(null);}}
    onPointerUp={async e=>{
      if(!start.current)return;const a=start.current,p=point(e.clientX,e.clientY);start.current=null;setDrawing(false);
      const b=[Math.min(a[0],p[0]),Math.min(a[1],p[1]),Math.max(a[0],p[0]),Math.max(a[1],p[1])];setBox(b);
      if(b[2]-b[0]<4||b[3]-b[1]<4){setError(t('Drag a larger region.'));return;}
      setBusy(true);const token=++generation.current;
      try{const result=await actions.prepare(b);if(token===generation.current)setPrepared(result);}catch(err){if(token===generation.current)setError(err instanceof Error?err.message:String(err));}
      finally{if(token===generation.current)setBusy(false);}
    }}>
    {!box&&<span className="figure-region-hint">{t('Drag over the figure · Esc to cancel')}</span>}
    {r&&<div className="figure-region-box" style={r}/>}
    {!drawing&&(box||error)&&<div ref={popover} className="figure-region-popover" style={{left:Math.max(4,Math.min(width-284,r?.left||4)),top:Math.max(4,Math.min(height-popoverHeight-4,(r?.top||0)+(r?.height||0)+6))}} onPointerDown={e=>e.stopPropagation()} onPointerMove={e=>e.stopPropagation()} onPointerUp={e=>e.stopPropagation()}>
      <span role="status">{busy?t('Preparing region…'):prepared?(prepared.selection.mapping_status==='exact'?t('{0} mapped marks · exact data',{0:String(prepared.selection.selected_marks)}):t('Image only · no mapped data marks')):t('Select a region')}</span>
      <div className="figure-region-input"><input ref={input} aria-label={t('Ask about this region')} placeholder={t('Ask about this region…')} value={question} disabled={!prepared||busy} maxLength={3000} onChange={e=>setQuestion(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.nativeEvent.isComposing){e.preventDefault();void submit();}}}/><button type="button" aria-label={t(question.trim()?'Send region question':'Add region to message')} title={t(question.trim()?'Send region question':'Add region to message')} disabled={!prepared||busy||actions.disabled} onClick={()=>void submit()}>{question.trim()?'↑':'+'}</button></div>
      <div className="figure-region-footer"><span>{t('Empty text adds to your message')}</span><button type="button" disabled={busy} onClick={close}>{t('Cancel')}</button></div>
      {error&&<span role="alert">{error}</span>}
    </div>}
  </div>;
}
