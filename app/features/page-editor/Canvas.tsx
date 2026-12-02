"use client";
import { useRef, useState } from "react";
import {
  Asset,
  Composition,
  Output,
  Selection,
  Rect,
  Point,
  selectedFrame,
  bounded,
  imageMapping,
} from "./pageTypes";

type Props = {
  data: Composition;
  image: string | null;
  selection: Selection;
  select: (s: Selection) => void;
  commit: (d: Composition) => void;
  zoom: number;
  mode: "select" | "region";
  endRegion: () => void;
  assets: Asset[];
  outputs: Output[];
};
type Drag = {
  start: Point;
  original: Composition;
  selection: NonNullable<Selection>;
  resize: boolean;
  tail: boolean;
  region: boolean;
  vertex?: number;
};
export default function Canvas(p: Props) {
  const svg = useRef<SVGSVGElement>(null),
    drag = useRef<Drag | null>(null);
  const [live, setLive] = useState<Composition | null>(null),
    [outline, setOutline] = useState<Rect | null>(null);
  const data = live || p.data,
    H = (1000 * data.paper_height) / data.paper_width;
  const point = (e: React.PointerEvent): Point => {
    const matrix = svg.current?.getScreenCTM();
    if (!matrix) return { x: 0, y: 0 };
    const pt = new DOMPoint(e.clientX, e.clientY).matrixTransform(
      matrix.inverse(),
    );
    return { x: pt.x, y: pt.y };
  };
  const begin = (
    e: React.PointerEvent,
    s: NonNullable<Selection>,
    resize = false,
    tail = false,
  ) => {
    e.stopPropagation();
    p.select(s);
    const f = selectedFrame(p.data, s);
    const item =
      s.kind === "balloon"
        ? p.data.balloons.find((b) => b.id === s.id)
        : s.kind === "breakout"
          ? p.data.breakouts?.find((b) => b.id === s.id)
          : f;
    if (item && "locked" in item && item.locked && p.mode !== "region") return;
    drag.current = {
      start: point(e),
      original: structuredClone(p.data),
      selection: s,
      resize,
      tail,
      region: p.mode === "region" && s.kind === "frame",
    };
    svg.current?.setPointerCapture(e.pointerId);
  };
  const update = (e: React.PointerEvent) => {
    const g = drag.current;
    if (!g) return;
    const at = point(e);
    const next = structuredClone(g.original);
    const f = selectedFrame(next, g.selection);
    if (!f) return;
    const fw = f.rect.w * 1000,
      fh = f.rect.h * H;
    if (g.vertex !== undefined && f.polygon) {
      f.polygon[g.vertex] = {
        x: Math.max(0, Math.min(1, (at.x - f.rect.x * 1000) / fw)),
        y: Math.max(0, Math.min(1, (at.y - f.rect.y * H) / fh)),
      };
      setLive(next);
      return;
    }
    if (g.region) {
      setOutline({
        x: Math.min(g.start.x, at.x),
        y: Math.min(g.start.y, at.y),
        w: Math.abs(at.x - g.start.x),
        h: Math.abs(at.y - g.start.y),
      });
      return;
    }
    const item =
      g.selection.kind === "frame"
        ? f
        : g.selection.kind === "balloon"
          ? next.balloons.find((b) => b.id === g.selection.id)
          : g.selection.kind === "sfx"
            ? next.sfx.find((s) => s.id === g.selection.id)
            : g.selection.kind === "breakout"
              ? next.breakouts?.find((v) => v.id === g.selection.id)
              : f.regions.find((r) => r.id === g.selection.id);
    if (!item) return;
    const pageSpace =
      g.selection.kind === "frame" ||
      g.selection.kind === "breakout" ||
      ("placement" in item && item.placement === "page");
    if (g.tail && "tail" in item)
      item.tail = {
        x: Math.max(
          0,
          Math.min(
            1,
            (at.x - (pageSpace ? 0 : f.rect.x * 1000)) /
              (pageSpace ? 1000 : fw),
          ),
        ),
        y: Math.max(
          0,
          Math.min(
            1,
            (at.y - (pageSpace ? 0 : f.rect.y * H)) / (pageSpace ? H : fh),
          ),
        ),
      };
    else {
      let dx = (at.x - g.start.x) / (pageSpace ? 1000 : fw),
        dy = (at.y - g.start.y) / (pageSpace ? H : fh);
      if (g.selection.kind === "region") {
        const out = p.outputs.find((o) => o.id === f.output_id),
          a = p.assets.find((a) => a.id === out?.asset_id),
          m = imageMapping(f, next, a);
        dx = (at.x - g.start.x) / m.scale / m.iw;
        dy = (at.y - g.start.y) / m.scale / m.ih;
      }
      item.rect = bounded({
        ...item.rect,
        ...(g.resize
          ? { w: item.rect.w + dx, h: item.rect.h + dy }
          : { x: item.rect.x + dx, y: item.rect.y + dy }),
      });
    }
    setLive(next);
  };
  const finish = (e: React.PointerEvent) => {
    const g = drag.current;
    if (!g) return;
    if (g.region) {
      const at = point(e),
        next = structuredClone(g.original),
        f = selectedFrame(next, g.selection)!;
      const out = p.outputs.find((o) => o.id === f.output_id),
        asset = p.assets.find((a) => a.id === out?.asset_id),
        m = imageMapping(f, next, asset);
      const source = (v: Point) => ({
        x: Math.max(
          0,
          Math.min(
            1,
            ((v.x - f.rect.x * 1000 - m.dx) / m.scale + m.crop.x) / m.iw,
          ),
        ),
        y: Math.max(
          0,
          Math.min(
            1,
            ((v.y - f.rect.y * H - m.dy) / m.scale + m.crop.y) / m.ih,
          ),
        ),
      });
      const a = source(g.start),
        b = source(at);
      if (Math.abs(a.x - b.x) > 0.01 && Math.abs(a.y - b.y) > 0.01) {
        const id = crypto.randomUUID();
        f.regions.push({
          id,
          output_id: f.output_id,
          rect: bounded({
            x: Math.min(a.x, b.x),
            y: Math.min(a.y, b.y),
            w: Math.abs(a.x - b.x),
            h: Math.abs(a.y - b.y),
          }),
          kind: "face",
        });
        p.commit(next);
        p.select({ kind: "region", id });
      }
      p.endRegion();
    } else if (live) p.commit(live);
    drag.current = null;
    setLive(null);
    setOutline(null);
  };
  const key = (e: React.KeyboardEvent, s: NonNullable<Selection>) => {
    const moves: Record<string, [number, number]> = {
      ArrowLeft: [-1, 0],
      ArrowRight: [1, 0],
      ArrowUp: [0, -1],
      ArrowDown: [0, 1],
    };
    if (!moves[e.key]) return;
    e.preventDefault();
    const next = structuredClone(p.data),
      f = selectedFrame(next, s)!;
    const item =
      s.kind === "frame"
        ? f
        : s.kind === "balloon"
          ? next.balloons.find((b) => b.id === s.id)
          : s.kind === "sfx"
            ? next.sfx.find((v) => v.id === s.id)
            : s.kind === "breakout"
              ? next.breakouts?.find((v) => v.id === s.id)
              : f.regions.find((r) => r.id === s.id);
    if (!item || ("locked" in item && item.locked)) return;
    const [x, y] = moves[e.key],
      step = e.shiftKey ? 10 : 1;
    item.rect = bounded({
      ...item.rect,
      x:
        item.rect.x +
        (x * step) /
          (s.kind === "frame" ||
          s.kind === "breakout" ||
          ("placement" in item && item.placement === "page")
            ? 1000
            : f.rect.w * 1000),
      y:
        item.rect.y +
        (y * step) /
          (s.kind === "frame" ||
          s.kind === "breakout" ||
          ("placement" in item && item.placement === "page")
            ? H
            : f.rect.h * H),
    });
    p.commit(next);
  };
  const handles = (
    rect: Rect,
    s: NonNullable<Selection>,
    parent?: { x: number; y: number; w: number; h: number },
  ) => {
    const q = parent || { x: 0, y: 0, w: 1000, h: H };
    let x = q.x + rect.x * q.w,
      y = q.y + rect.y * q.h,
      w = rect.w * q.w,
      h = rect.h * q.h;
    const selected = p.selection?.kind === s.kind && p.selection.id === s.id;
    return (
      <g key={s.kind + s.id}>
        <rect
          x={x}
          y={y}
          width={w}
          height={h}
          className={
            "page-hit " +
            (selected ? "selected" : "") +
            (s.kind === "region" ? " protected" : "")
          }
          role="button"
          pointerEvents={
            p.mode === "region" && s.kind !== "frame" ? "none" : "all"
          }
          tabIndex={0}
          aria-label={
            (s.kind === "frame"
              ? "选择格位 " +
                (data.frames.findIndex((f) => f.id === s.id) + 1) +
                " · "
              : s.kind === "region"
                ? "选择保护区 "
                : s.kind === "breakout"
                  ? "选择出框人物 "
                  : "选择文字层 ") + s.id.slice(0, 6)
          }
          onFocus={() => p.select(s)}
          onKeyDown={(e) => key(e, s)}
          onPointerDown={(e) => begin(e, s)}
        />
        {selected && (
          <rect
            x={x + w - 7}
            y={y + h - 7}
            width={14}
            height={14}
            className="page-handle"
            onPointerDown={(e) => begin(e, s, true)}
            aria-label="调整选区大小"
          />
        )}
      </g>
    );
  };
  return (
    <div className="page-canvas-scroll">
      <div
        className="page-canvas"
        style={{ width: p.zoom + "%", aspectRatio: `1000 / ${H}` }}
      >
        {p.image ? (
          <img src={p.image} alt="规范漫画页面预览" draggable={false} />
        ) : (
          <div className="page-no-preview">预览需要更新，请查看排版检查。</div>
        )}
        <svg
          ref={svg}
          viewBox={`0 0 1000 ${H}`}
          onPointerMove={update}
          onPointerUp={finish}
          onPointerCancel={() => {
            drag.current = null;
            setLive(null);
            setOutline(null);
          }}
          aria-label="漫画页面交互画布"
        >
          {data.frames.map((f, i) => {
            const parent = {
              x: f.rect.x * 1000,
              y: f.rect.y * H,
              w: f.rect.w * 1000,
              h: f.rect.h * H,
            };
            const out = p.outputs.find((o) => o.id === f.output_id),
              asset = p.assets.find((a) => a.id === out?.asset_id),
              m = imageMapping(f, data, asset);
            return (
              <g key={f.id}>
                {handles(f.rect, { kind: "frame", id: f.id })}
                <text
                  x={parent.x + 6}
                  y={parent.y + 20}
                  className="page-order"
                  pointerEvents="none"
                >
                  {i + 1}
                </text>
                {f.polygon && (
                  <polygon
                    points={f.polygon
                      .map(
                        (v) =>
                          `${parent.x + v.x * parent.w},${parent.y + v.y * parent.h}`,
                      )
                      .join(" ")}
                    fill="none"
                    stroke="var(--accent, #c26b4c)"
                    strokeDasharray="5 4"
                    pointerEvents="none"
                  />
                )}
                {p.selection?.id === f.id &&
                  f.polygon?.map((v, i) => (
                    <circle
                      key={i}
                      cx={parent.x + v.x * parent.w}
                      cy={parent.y + v.y * parent.h}
                      r={7}
                      className="page-handle"
                      role="button"
                      tabIndex={0}
                      aria-label={`多边形顶点 ${i + 1}`}
                      onPointerDown={(e) => {
                        begin(e, { kind: "frame", id: f.id });
                        if (drag.current) drag.current.vertex = i;
                      }}
                      onKeyDown={(e) => {
                        if (
                          ![
                            "ArrowLeft",
                            "ArrowRight",
                            "ArrowUp",
                            "ArrowDown",
                          ].includes(e.key)
                        )
                          return;
                        e.preventDefault();
                        const n = structuredClone(p.data),
                          frame = n.frames.find((q) => q.id === f.id)!;
                        const pt = frame.polygon![i];
                        pt.x = Math.max(
                          0,
                          Math.min(
                            1,
                            pt.x +
                              (e.key === "ArrowRight"
                                ? 0.005
                                : e.key === "ArrowLeft"
                                  ? -0.005
                                  : 0),
                          ),
                        );
                        pt.y = Math.max(
                          0,
                          Math.min(
                            1,
                            pt.y +
                              (e.key === "ArrowDown"
                                ? 0.005
                                : e.key === "ArrowUp"
                                  ? -0.005
                                  : 0),
                          ),
                        );
                        p.commit(n);
                      }}
                    />
                  ))}
                {f.regions.map((r) => {
                  const raw = {
                    x: (m.dx + (r.rect.x * m.iw - m.crop.x) * m.scale) / m.fw,
                    y: (m.dy + (r.rect.y * m.ih - m.crop.y) * m.scale) / m.fh,
                    w: (r.rect.w * m.iw * m.scale) / m.fw,
                    h: (r.rect.h * m.ih * m.scale) / m.fh,
                  };
                  const left = Math.max(0, raw.x),
                    top = Math.max(0, raw.y),
                    right = Math.min(1, raw.x + raw.w),
                    bottom = Math.min(1, raw.y + raw.h);
                  return right > left && bottom > top
                    ? handles(
                        { x: left, y: top, w: right - left, h: bottom - top },
                        { kind: "region", id: r.id },
                        parent,
                      )
                    : null;
                })}
                {p.mode !== "region" &&
                  data.balloons
                    .filter(
                      (b) =>
                        b.panel_id === f.panel_id && b.placement !== "page",
                    )
                    .map((b) => (
                      <g key={b.id}>
                        {handles(b.rect, { kind: "balloon", id: b.id }, parent)}
                        {b.tail && p.selection?.id === b.id && (
                          <circle
                            cx={parent.x + b.tail.x * parent.w}
                            cy={parent.y + b.tail.y * parent.h}
                            r={8}
                            className="page-handle"
                            onPointerDown={(e) =>
                              begin(
                                e,
                                { kind: "balloon", id: b.id },
                                false,
                                true,
                              )
                            }
                          />
                        )}
                      </g>
                    ))}
                {p.mode !== "region" &&
                  data.sfx
                    .filter(
                      (s) =>
                        s.panel_id === f.panel_id && s.placement !== "page",
                    )
                    .map((s) =>
                      handles(s.rect, { kind: "sfx", id: s.id }, parent),
                    )}
              </g>
            );
          })}
          {p.mode !== "region" && (
            <>
              {data.breakouts?.map((v) =>
                handles(v.rect, { kind: "breakout", id: v.id }),
              )}
              {data.balloons
                .filter((v) => v.placement === "page")
                .map((v) => (
                  <g key={v.id}>
                    {handles(v.rect, { kind: "balloon", id: v.id })}
                    {v.tail && p.selection?.id === v.id && (
                      <circle
                        cx={v.tail.x * 1000}
                        cy={v.tail.y * H}
                        r={8}
                        className="page-handle"
                        onPointerDown={(e) =>
                          begin(e, { kind: "balloon", id: v.id }, false, true)
                        }
                      />
                    )}
                  </g>
                ))}
              {data.sfx
                .filter((v) => v.placement === "page")
                .map((v) => handles(v.rect, { kind: "sfx", id: v.id }))}
            </>
          )}
          {outline && (
            <rect
              x={outline.x}
              y={outline.y}
              width={outline.w}
              height={outline.h}
              className="region-box"
            />
          )}
        </svg>
      </div>
    </div>
  );
}
