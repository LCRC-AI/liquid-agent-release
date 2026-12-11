import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import './skill-reviews.css';
import { t } from './i18n';
import {anchorProposal,reviewMessageIndex,type ReviewAnchor,type ReviewMessage} from './skillReviewTimeline';
type Hunk = {id:string;start:number;end:number;before:string;after:string;status:string};
export type Proposal = {id:string;key:string;title:string;reason:string;evidence:string;base:string;hunks:Hunk[]};
export function useSkillReviews(threadId: string | null, refresh: boolean, messages: ReviewMessage[]) {
  const [state,setState]=useState<{threadId:string|null;items:Proposal[];anchors:Record<string,ReviewAnchor>}>({threadId:null,items:[],anchors:{}});
  const [selected,setSelected]=useState<string|null>(null);
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const messagesRef=useRef(messages);messagesRef.current=messages;
  const generation=useRef(0);
  const revision=useRef(0);
  const reviewing=useRef(false);
  useEffect(()=>{
    const run=++generation.current;
    setSelected(null);setError('');setBusy(false);reviewing.current=false;
    if (!threadId) return;
    const storageKey=`liquidbiopsy.skill-review-anchors.${threadId}`;
    let anchors:Record<string,ReviewAnchor>={};
    try {anchors=JSON.parse(localStorage.getItem(storageKey)||'{}')||{};} catch { /* Storage is optional. */ }
    const controller=new AbortController();
    const load=async()=>{
      if(reviewing.current)return;
      const version=revision.current;
      try {const r=await fetch(`/api/agent/threads/${threadId}/skill-proposals`,{signal:controller.signal});
        if(!r.ok)throw Error('Could not load skill reviews.');const d=await r.json();
        if(!Array.isArray(d.proposals))throw Error('Could not load skill reviews. Retry when the local service is available.');
        if(generation.current!==run || reviewing.current || revision.current!==version)return;
        if(messagesRef.current.length) for(const p of d.proposals) anchors[p.id]=anchorProposal(p,messagesRef.current,anchors[p.id]);
        try {localStorage.setItem(storageKey,JSON.stringify(anchors));} catch { /* Keep in-memory anchors. */ }
        setState({threadId,items:d.proposals,anchors:{...anchors}});setError('');
      } catch(e){if(generation.current===run&&!controller.signal.aborted)setError(String(e));}
    };
    void load();const timer=setInterval(load,4000);
    return()=>{++generation.current;controller.abort();clearInterval(timer);};
  },[threadId,refresh]);
  useEffect(()=>{const close=(e:KeyboardEvent)=>{if(e.key==='Escape')setSelected(null);};window.addEventListener('keydown',close);return()=>window.removeEventListener('keydown',close);},[]);
  const decide=async(p:Proposal,decision:string,hunk?:string)=>{
    if(reviewing.current)return;
    const run=generation.current;
    reviewing.current=true;revision.current++;setBusy(true);setError('');
    try {const r=await fetch(`/api/agent/threads/${threadId}/skill-proposals/${p.id}/review`,{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({decision,hunk_id:hunk})});
      if(!r.ok)throw Error(await r.text());const d=await r.json();
      if(generation.current===run)setState(current=>({...current,items:current.items.map(x=>x.id===d.id?d:x)}));
    }catch(e){if(generation.current===run)setError(String(e));}
    finally{if(generation.current===run){revision.current++;reviewing.current=false;setBusy(false);}}
  };
  const items=state.threadId===threadId?state.items:[];
  return {items,selected,setSelected,error,busy,decide,
    atMessage:(index:number)=>items.filter(p=>reviewMessageIndex(state.anchors[p.id]||anchorProposal(p,messages),messages)===index)};
}

type ReviewController = ReturnType<typeof useSkillReviews>;
export function SkillReviewActions({review,proposal:p}:{review:ReviewController;proposal:Proposal}) {
  return <span className="skill-review-actions">
    <button type="button" className="accept" title={`Accept all changes to ${p.title}`} aria-label={`Accept all changes to ${p.title}`} disabled={review.busy||!p.hunks.some(h=>h.status==='pending')} onClick={()=>void review.decide(p,'accept')}><ReviewIcon accept /></button>
    <button type="button" className="reject" title={`Reject all changes to ${p.title}`} aria-label={`Reject all changes to ${p.title}`} disabled={review.busy||!p.hunks.some(h=>h.status==='pending')} onClick={()=>void review.decide(p,'reject')}><ReviewIcon /></button>
  </span>;
}
function ReviewIcon({accept=false}:{accept?:boolean}) {
  return <svg viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d={accept?'M3 8l3 3 7-7':'M4 4l8 8M12 4l-8 8'} /></svg>;
}
export function SkillReviews({review,items=[],drawer=false}:{review:ReviewController;items?:Proposal[];drawer?:boolean}) {
  const {selected,setSelected,error,busy,decide}=review;
  const actions=(p:Proposal)=><SkillReviewActions review={review} proposal={p} />;
  const p=drawer?review.items.find(x=>x.id===selected):undefined;
  const diff=(p:Proposal)=>{
    const rows=p.base.split(/(?<=\n)/);let cursor=0;const result=[];
    for(const h of p.hunks){result.push(<details key={`context-${h.id}`} className="unchanged-skill"><summary>{t('Unchanged guidance')}</summary><pre>{rows.slice(cursor,h.start).join('')}</pre></details>);
      result.push(<section className={`skill-diff-hunk ${h.status}`} key={h.id} aria-label={`Change ${Number(h.id)+1}`}>
        {h.before&&<pre className="removed">{h.before}</pre>}{h.after&&<pre className="added">{h.after}</pre>}
        <span className="hunk-actions">{h.status==='pending'?<>
          <button className="accept" disabled={busy} aria-label={`Accept change ${Number(h.id)+1}`} onClick={()=>void decide(p,'accept',h.id)}><ReviewIcon accept /> {t('Accept')}</button>
          <button className="reject" disabled={busy} aria-label={`Reject change ${Number(h.id)+1}`} onClick={()=>void decide(p,'reject',h.id)}><ReviewIcon /> {t('Reject')}</button>
        </>:t(h.status)}</span></section>);cursor=h.end;}
    result.push(<pre key="end">{rows.slice(cursor).join('')}</pre>);return result;
  };
  return <>
    {items.length>0&&<section className="skill-review-cards" aria-label="Proposed skill changes">
      <header><strong>{t('Skill changes')}</strong><small>{t('Review before applying · Private to you')}</small></header>
      {items.map(p=><div className="skill-review-row" data-proposal-id={p.id} key={p.id}>
        <button onClick={()=>setSelected(p.id)}><span className="skill-review-title">{p.title}</span><small>{p.hunks.filter(h=>h.status==='pending').length} {t('pending')}</small></button>
        <span className="accept">+{p.hunks.reduce((n,h)=>n+h.after.split('\n').filter(Boolean).length,0)}</span>
        <span className="reject">−{p.hunks.reduce((n,h)=>n+h.before.split('\n').filter(Boolean).length,0)}</span>{actions(p)}
      </div>)}
    </section>}
    {drawer&&error&&<p role="alert">{error}</p>}
    {p&&createPortal(<aside className="skill-review-drawer" role="dialog" aria-modal="false" aria-label="Review skill changes">
      <header><h2>{p.title}</h2>{actions(p)}<button aria-label="Close skill review" onClick={()=>setSelected(null)}>×</button></header>
      <p>{p.reason}</p><blockquote>{p.evidence}</blockquote>
      <p className="review-note">{t('Accepted changes become private guidance for future turns. The maintained skill stays intact.')}</p>
      <div className="skill-diff">{diff(p)}</div>
    </aside>,document.body)}
  </>;
}
