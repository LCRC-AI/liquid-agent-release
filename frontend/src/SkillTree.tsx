import { useLayoutEffect, useRef, useState, type ReactNode, type CSSProperties } from "react";
import { t } from "./i18n";

export type SkillCatalogItem = {
  key: string;
  title: string;
  description: string;
  parent: string | null;
  tier: string;
  source: string;
  formats: string;
  coverage: string;
};

function SkillLabel({ title }: { title: string }) {
  const viewport = useRef<HTMLSpanElement>(null);
  const text = useRef<HTMLSpanElement>(null);
  const [overflow, setOverflow] = useState(0);
  useLayoutEffect(() => {
    const measure = () => setOverflow(Math.max(0, (text.current?.scrollWidth || 0) - (viewport.current?.clientWidth || 0)));
    const observer = new ResizeObserver(measure);
    if (viewport.current) observer.observe(viewport.current);
    if (text.current) observer.observe(text.current);
    measure();
    return () => observer.disconnect();
  }, [title]);
  return <span ref={viewport} className="skill-label" data-overflow={overflow > 1}
    style={{ "--skill-overflow": `${-overflow}px`, "--skill-scroll-time": `${Math.max(2, overflow / 35)}s` } as CSSProperties}>
    <span ref={text}>{title}</span>
  </span>;
}

export function SkillTree({ items, selected, onSelect, reviewActions, pendingKeys=[] }: {
  items: SkillCatalogItem[];
  selected: string | null;
  onSelect: (key: string) => void;
  reviewActions?: (key: string) => ReactNode;
  pendingKeys?: string[];
}) {
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const containsPending = (key: string, seen: string[] = []): boolean =>
    !seen.includes(key) && (pendingKeys.includes(key) ||
      items.some(child => child.parent === key && containsPending(child.key, [...seen, key])));
  const render = (item: SkillCatalogItem, ancestors: string[]) => {
    if (ancestors.includes(item.key)) return null;
    const children = items.filter(child => child.parent === item.key);
    const title = item.source === "user" ? item.title : t(item.title);
    const open = expanded[item.key] ?? (item.tier === "orchestrator" || containsPending(item.key));
    return <li key={item.key} className="skill-node">
      <div className="skill-tree-row" data-pending-review={pendingKeys.includes(item.key) || undefined}>
        {children.length ? <button type="button" className="skill-group-toggle" aria-expanded={open}
          aria-label={t(open ? "Collapse skill group {0}" : "Expand skill group {0}", { 0: title })}
          onClick={() => setExpanded(current => ({ ...current, [item.key]: !open }))}>
          <svg viewBox="0 0 20 20" aria-hidden="true"><path d="m7 4 6 6-6 6" /></svg>
        </button> : <span className="skill-leaf-dot" aria-hidden="true" />}
        <button type="button" className="skill-select" title={title} aria-pressed={selected === item.key} onClick={() => onSelect(item.key)}>
          <SkillLabel title={title} />
        </button>
        {children.length > 0 && <small className="skill-child-count">{children.length}</small>}
        {reviewActions?.(item.key)}
      </div>
      {children.length > 0 && open && <ul>{children.map(child => render(child, [...ancestors, item.key]))}</ul>}
    </li>;
  };
  return <section className="professional-skill-tree" aria-label={t("Professional skill tree")}>
    <ul>{items.filter(item => !item.parent || !items.some(parent => parent.key === item.parent)).map(item => render(item, []))}</ul>
  </section>;
}
