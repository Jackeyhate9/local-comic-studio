"use client";
import { useState } from "react";
import { API, request, json } from "../../lib/api";
import { Point } from "./pageTypes";
export type CutoutAsset = {
  id: string;
  sha256: string;
  width: number;
  height: number;
};
type Source = CutoutAsset & { kind: string; name: string | null };
export default function ContourEditor({
  project,
  documentId,
  onCreated,
}: {
  project: string;
  documentId: string;
  onCreated: (a: CutoutAsset) => void;
}) {
  const [sources, setSources] = useState<Source[]>([]),
    [sourceId, setSourceId] = useState(""),
    [points, setPoints] = useState<Point[]>([]),
    [open, setOpen] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const source = sources.find((s) => s.id === sourceId);
  const load = async () => {
    setBusy(true);
    setError("");
    try {
      const list = await request(`/layout/projects/${project}/cutout-sources`);
      setSources(list);
      setSourceId(list[0]?.id || "");
      setOpen(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : "原图列表不可用");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="contour-editor">
      <button disabled={busy} onClick={load}>
        从已有原图描人物轮廓
      </button>
      {error && (
        <p role="alert" className="message error">
          {error}
        </p>
      )}
      {open && (
        <>
          <label>
            描边原图
            <select
              aria-label="描边原图"
              value={sourceId}
              onChange={(e) => {
                setSourceId(e.target.value);
                setPoints([]);
              }}
            >
              {sources.map((s) => (
                <option value={s.id} key={s.id}>
                  {s.name || s.kind} · {s.id.slice(0, 8)}
                </option>
              ))}
            </select>
          </label>
          {source && (
            <div
              className="contour-source"
              style={{ aspectRatio: `${source.width}/${source.height}` }}
            >
              <img src={`${API}/assets/${source.id}`} alt="人物轮廓描边原图" />
              <svg
                viewBox="0 0 1000 1000"
                preserveAspectRatio="none"
                role="img"
                aria-label="人物轮廓描边画布"
                onPointerDown={(e) => {
                  if (points.length >= 64) return;
                  const r = e.currentTarget.getBoundingClientRect();
                  setPoints((p) => [
                    ...p,
                    {
                      x: Math.max(
                        0,
                        Math.min(1, (e.clientX - r.left) / r.width),
                      ),
                      y: Math.max(
                        0,
                        Math.min(1, (e.clientY - r.top) / r.height),
                      ),
                    },
                  ]);
                }}
              >
                {points.length > 1 && (
                  <polyline
                    points={points
                      .map((p) => `${p.x * 1000},${p.y * 1000}`)
                      .join(" ")}
                    fill="none"
                    stroke="#ffce60"
                    strokeWidth={6}
                  />
                )}
                {points.map((p, i) => (
                  <circle
                    key={i}
                    cx={p.x * 1000}
                    cy={p.y * 1000}
                    r={9}
                    fill="#173d31"
                    stroke="white"
                    strokeWidth={3}
                  />
                ))}
              </svg>
            </div>
          )}
          <p className="hint">
            依次点击人物外轮廓，最后闭合。最多64点，可用坐标精调。蒙版只作用于新素材，不改原图，也不会自动识别人物。
          </p>
          <div className="actions">
            <button
              disabled={points.length >= 64}
              onClick={() => setPoints((p) => [...p, { x: 0.5, y: 0.5 }])}
            >
              添加轮廓点
            </button>
            <button
              disabled={!points.length}
              onClick={() => setPoints((p) => p.slice(0, -1))}
            >
              撤回最后一点
            </button>
            <button onClick={() => setPoints([])}>清空轮廓</button>
          </div>
          <details>
            <summary>轮廓坐标 · {points.length} 点</summary>
            {points.map((p, i) => (
              <fieldset className="page-coordinates" key={i}>
                <legend>轮廓点 {i + 1}</legend>
                {(["x", "y"] as const).map((k) => (
                  <label key={k}>
                    {k}
                    <input
                      aria-label={`轮廓点 ${i + 1} ${k}`}
                      type="number"
                      min={0}
                      max={1}
                      step={0.001}
                      value={Number(p[k].toFixed(4))}
                      onChange={(e) =>
                        setPoints((v) =>
                          v.map((p, j) =>
                            j === i
                              ? {
                                  ...p,
                                  [k]: Math.max(
                                    0,
                                    Math.min(1, Number(e.target.value)),
                                  ),
                                }
                              : p,
                          ),
                        )
                      }
                    />
                  </label>
                ))}
              </fieldset>
            ))}
          </details>
          <button
            disabled={busy || !source || points.length < 3}
            onClick={async () => {
              if (!source) return;
              setBusy(true);
              setError("");
              try {
                const a = await request(
                  `/layout/compositions/${documentId}/trace-cutout`,
                  json({
                    source_asset_id: source.id,
                    source_sha256: source.sha256,
                    polygon: points,
                  }),
                );
                onCreated(a);
                setOpen(false);
                setPoints([]);
              } catch (e) {
                setError(e instanceof Error ? e.message : "轮廓裁切失败");
              } finally {
                setBusy(false);
              }
            }}
          >
            闭合轮廓并添加出框人物
          </button>
        </>
      )}
    </div>
  );
}
