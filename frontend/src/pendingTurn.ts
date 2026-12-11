// Local recovery receipt only; never resubmit a scientific request on refresh.
const key=(id:string)=>`liquidbiopsy.web.pending-turn.${id}`;
export type PendingTurn={jobId:string;sessionId:string;message:string};
export function readPendingTurn(id:string):PendingTurn|null {
  try {const p=JSON.parse(localStorage.getItem(key(id))||'null');return p&&[p.jobId,p.sessionId,p.message].every(v=>typeof v==='string')?p:null;} catch{return null;}
}
export function savePendingTurn(id:string,turn:PendingTurn|null) {
  try {if(turn)localStorage.setItem(key(id),JSON.stringify(turn));else localStorage.removeItem(key(id));} catch{/* Storage-disabled browsing still supports the current turn. */}
}
