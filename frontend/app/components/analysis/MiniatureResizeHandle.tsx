"use client";

import {useRef, type PointerEvent, type KeyboardEvent} from "react";

export type MiniatureAxis = "width" | "height";
type Props = {
  axis: MiniatureAxis;
  value: number;
  onResize: (axis: MiniatureAxis, value: number) => void;
  onDragActive: (active: boolean) => void;
};

export function MiniatureResizeHandle({axis,value,onResize,onDragActive}: Props) {
  const dragRef = useRef<{start:number;value:number;extent:number}|null>(null);
  const min = axis === "width" ? 25 : 24;
  const max = 65;
  const point = (event: PointerEvent<HTMLDivElement>) => axis === "width" ? event.clientX : event.clientY;
  const begin = (event: PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    const viewport = event.currentTarget.closest(".viewport");
    if (!viewport) return;
    const extent = axis === "width" ? viewport.clientWidth : window.innerHeight;
    if (extent <= 0) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    dragRef.current = {start:point(event),value,extent};
    onDragActive(true);
  };
  const move = (event: PointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (!drag || !event.currentTarget.hasPointerCapture(event.pointerId)) return;
    onResize(axis,drag.value+(point(event)-drag.start)*100/drag.extent);
  };
  const finish = () => {
    dragRef.current = null;
    onDragActive(false);
  };
  const key = (event: KeyboardEvent<HTMLDivElement>) => {
    const direction = (axis==="width"?event.key==="ArrowRight":event.key==="ArrowDown") ? 1 :
      (axis==="width"?event.key==="ArrowLeft":event.key==="ArrowUp") ? -1 : 0;
    if (!direction && event.key!=="Home" && event.key!=="End") return;
    event.preventDefault();
    onResize(axis,event.key==="Home"?min:event.key==="End"?max:value+direction*5);
  };
  return <div className={`miniature-resize miniature-resize-${axis}`} role="separator" aria-label={`Resize miniature ${axis}`} aria-orientation={axis==="width"?"vertical":"horizontal"} aria-valuemin={min} aria-valuemax={max} aria-valuenow={Math.round(value)} tabIndex={0} onPointerDown={begin} onPointerMove={move} onLostPointerCapture={finish} onKeyDown={key}/>;
}
