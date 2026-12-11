export type ReviewMessage = {role: string; body: string};
export type ReviewAnchor = {index: number; kind: 'turn' | 'message'};
export type AnchoredProposal = {id: string; evidence: string};

// A saved turn anchor stays put when later turns repeat the same instruction.
export function anchorProposal(p: AnchoredProposal, messages: ReviewMessage[], saved?: ReviewAnchor): ReviewAnchor {
  if (saved && Number.isInteger(saved.index) && saved.index >= 0 && saved.index < messages.length &&
      (saved.kind === 'message' || (saved.kind === 'turn' && messages[saved.index].role === 'user' &&
        messages[saved.index].body.includes(p.evidence)))) return saved;
  for (let i = messages.length - 1; i >= 0; i--) {
    if (messages[i].role === 'user' && p.evidence.trim() && messages[i].body.includes(p.evidence)) {
      return {index: i, kind: 'turn'};
    }
  }
  // Older histories may not retain the quoted instruction. Anchor once instead
  // of continually appending the card to the latest reply.
  return {index: Math.max(0, messages.length - 1), kind: 'message'};
}

export function reviewMessageIndex(anchor: ReviewAnchor, messages: ReviewMessage[]): number {
  let end = Math.min(anchor.index, messages.length - 1);
  if (anchor.kind === 'turn') {
    while (end + 1 < messages.length && messages[end + 1].role !== 'user') end++;
  }
  return end;
}
