import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { FigureRegion, type RegionActions } from "./FigureRegion";
import { t } from "./i18n";
import "./image-viewer.css";

type Size = { width: number; height: number };
type Fit = "height" | "width";
const inset = 16;

/** A scrollable, local figure viewer shared by reports and individual artifacts. */
export function ImageViewer({ src, alt, region }: { src: string; alt: string; region?: RegionActions }) {
  const [selecting,setSelecting] = useState(false);
  const viewport = useRef<HTMLDivElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const picture = useRef<HTMLImageElement>(null);
  const animation = useRef(0);
  const scaleRef = useRef(1);
  const fitRef = useRef<Fit>("height");
  const zoomRef = useRef(1);
  const drag = useRef<{ id: number; x: number; y: number; left: number; top: number } | null>(null);
  const [natural, setNatural] = useState<Size | null>(null);
  const [bounds, setBounds] = useState<Size>({ width: 0, height: 0 });
  const [scale, setScale] = useState(1);
  const [fit, setFit] = useState<Fit>("height");
  const [failed, setFailed] = useState(false);
  const [dragging, setDragging] = useState(false);

  useLayoutEffect(() => {
    const element = viewport.current;
    if (!element) return;
    const measure = () => setBounds({ width: element.clientWidth, height: element.clientHeight });
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    measure();
    return () => observer.disconnect();
  }, []);

  useEffect(() => () => cancelAnimationFrame(animation.current), []);
  useLayoutEffect(() => {
    cancelAnimationFrame(animation.current);
    setNatural(null);
    setSelecting(false);
    setFailed(false);
    setFit("height");
    fitRef.current = "height";
    zoomRef.current = 1;
  }, [src]);

  const fitScale = (mode: Fit) => !natural ? 1 : mode === "width"
    ? Math.max(1, bounds.width - inset * 2) / natural.width
    : Math.max(1, bounds.height - inset * 2) / natural.height;

  const paint = (next: number, left: number, top: number) => {
    if (!natural || !stage.current || !picture.current || !viewport.current) return;
    stage.current.style.width = `${Math.max(bounds.width, natural.width * next + inset * 2)}px`;
    stage.current.style.height = `${Math.max(bounds.height, natural.height * next + inset * 2)}px`;
    picture.current.style.width = `${natural.width * next}px`;
    picture.current.style.height = `${natural.height * next}px`;
    viewport.current.scrollLeft = left;
    viewport.current.scrollTop = top;
    scaleRef.current = next;
    setScale(next);
  };

  const changeScale = (next: number, center = false, smooth = true) => {
    const element = viewport.current;
    if (!element || !natural) return;
    cancelAnimationFrame(animation.current);
    const from = scaleRef.current;
    const left = element.scrollLeft;
    const top = element.scrollTop;
    const previousWidth = Math.max(bounds.width, natural.width * from + inset * 2);
    const previousHeight = Math.max(bounds.height, natural.height * from + inset * 2);
    // Keep the point at the centre of the viewport in view while zooming.
    const imageX = (left + bounds.width / 2 - (previousWidth - natural.width * from) / 2) / from;
    const imageY = (top + bounds.height / 2 - (previousHeight - natural.height * from) / 2) / from;
    const width = Math.max(bounds.width, natural.width * next + inset * 2);
    const height = Math.max(bounds.height, natural.height * next + inset * 2);
    const targetLeft = Math.max(0, Math.min(width - bounds.width, center ? (width - bounds.width) / 2 : imageX * next + (width - natural.width * next) / 2 - bounds.width / 2));
    const targetTop = Math.max(0, Math.min(height - bounds.height, center ? 0 : imageY * next + (height - natural.height * next) / 2 - bounds.height / 2));
    if (!smooth || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      paint(next, targetLeft, targetTop);
      return;
    }
    const started = performance.now();
    const tick = (now: number) => {
      const progress = Math.min(1, (now - started) / 300);
      const eased = 1 - Math.pow(1 - progress, 3);
      paint(from + (next - from) * eased, left + (targetLeft - left) * eased, top + (targetTop - top) * eased);
      if (progress < 1) animation.current = requestAnimationFrame(tick);
    };
    animation.current = requestAnimationFrame(tick);
  };

  useLayoutEffect(() => {
    setSelecting(false);
    if (natural && bounds.width && bounds.height) changeScale(fitScale(fitRef.current) * zoomRef.current, true, false);
    // Refit after image load or panel resize; the user's relative zoom is retained.
  }, [natural, bounds.width, bounds.height]);

  const minScale = Math.min(fitScale("height"), fitScale("width")) / 4;
  const maxScale = Math.max(8, fitScale("height"), fitScale("width"));
  const zoom = (factor: number) => {
    setSelecting(false);
    const next = Math.max(minScale, Math.min(maxScale, scaleRef.current * factor));
    zoomRef.current = next / fitScale(fitRef.current);
    changeScale(next);
  };
  const reset = () => {
    setSelecting(false);
    zoomRef.current = 1;
    changeScale(fitScale(fitRef.current), true);
  };
  const toggleFit = () => {
    setSelecting(false);
    const next = fitRef.current === "height" ? "width" : "height";
    fitRef.current = next;
    zoomRef.current = 1;
    setFit(next);
    changeScale(fitScale(next), true);
  };
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (!natural || failed || event.target !== event.currentTarget) return;
    if (event.key === "+" || event.key === "=") zoom(1.25);
    else if (event.key === "-") zoom(0.8);
    else if (event.key === "0") reset();
    else if (event.key.toLowerCase() === "f") toggleFit();
    else return;
    event.preventDefault();
  };
  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0 || event.pointerType === "touch" || !natural) return;
    const element = event.currentTarget;
    if (element.scrollWidth <= element.clientWidth && element.scrollHeight <= element.clientHeight) return;
    cancelAnimationFrame(animation.current);
    element.focus({ preventScroll: true });
    drag.current = { id: event.pointerId, x: event.clientX, y: event.clientY, left: element.scrollLeft, top: element.scrollTop };
    element.setPointerCapture(event.pointerId);
    setDragging(true);
    event.preventDefault();
  };
  const endDrag = () => { drag.current = null; setDragging(false); };
  const ready = Boolean(natural) && !failed;

  return <div className="figure-viewer" data-fit={fit} data-ready={ready}>
    <div className="figure-viewer-toolbar" role="group" aria-label={t("Image controls")}>
      {region&&<button type="button" aria-label={t("Select region to ask")} title={t("Select region to ask")} aria-pressed={selecting} disabled={!ready||region.disabled} onClick={()=>{cancelAnimationFrame(animation.current);setSelecting(v=>!v);}}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 3H3v5M16 3h5v5M3 16v5h5M21 16v5h-5M8 8h8v8H8z"/></svg></button>}

      <button type="button" onClick={() => zoom(0.8)} disabled={!ready || scale <= minScale + 0.001} aria-label={t("Zoom out")} title={t("Zoom out")}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10" cy="10" r="6.5" /><path d="m15 15 5 5M7 10h6" /></svg>
      </button>
      <button type="button" className="figure-viewer-scale" onClick={reset} disabled={!ready} aria-label={t("Reset image zoom")} title={t("Reset image zoom")}>{ready ? `${Math.round(scale * 100)}%` : "—"}</button>
      <button type="button" onClick={() => zoom(1.25)} disabled={!ready || scale >= maxScale - 0.001} aria-label={t("Zoom in")} title={t("Zoom in")}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10" cy="10" r="6.5" /><path d="m15 15 5 5M7 10h6M10 7v6" /></svg>
      </button>
      <span className="figure-viewer-divider" aria-hidden="true" />
      <button type="button" className="figure-viewer-fit" onClick={toggleFit} disabled={!ready} aria-label={t(fit === "height" ? "Fit to width" : "Fit to height")} title={t(fit === "height" ? "Fit to width" : "Fit to height")}>
        <svg viewBox="0 0 24 24" aria-hidden="true" style={{ transform: fit === "height" ? "rotate(0deg)" : "rotate(90deg)" }}><path d="M3 4v16M21 4v16M6 12h12M9 9l-3 3 3 3M15 9l3 3-3 3" /></svg>
      </button>
    </div>
    <div className="figure-region-host">
    <div ref={viewport} className={`figure-viewer-viewport${dragging ? " is-dragging" : ""}`} tabIndex={ready ? 0 : -1} role="region" aria-label={t("Image viewer: {0}", { 0: alt })}
      onKeyDown={onKeyDown} onPointerDown={onPointerDown} onPointerUp={endDrag} onPointerCancel={endDrag} onLostPointerCapture={endDrag}
      onPointerMove={(event) => {
        const current = drag.current;
        if (!current || current.id !== event.pointerId) return;
        event.currentTarget.scrollLeft = current.left - (event.clientX - current.x);
        event.currentTarget.scrollTop = current.top - (event.clientY - current.y);
      }}>
      {failed && <div className="figure-viewer-message" role="status">{t("Image could not be loaded.")}</div>}
      {!natural && !failed && <div className="figure-viewer-message" role="status">{t("Loading image...")}</div>}
      <div ref={stage} className="figure-viewer-stage" style={{ visibility: ready ? "visible" : "hidden" }}>
        <img key={src} ref={picture} src={src} alt={alt} draggable={false} onDragStart={(event) => event.preventDefault()}
          onLoad={(event) => { setFailed(false); setNatural({ width: event.currentTarget.naturalWidth, height: event.currentTarget.naturalHeight }); }}
          onError={() => setFailed(true)} />
      </div>
    </div>
    {selecting&&region&&<FigureRegion image={picture} actions={region} close={()=>setSelecting(false)}/>}
    </div>
  </div>;
}
