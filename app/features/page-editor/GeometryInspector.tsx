"use client";
import { useState, useRef } from "react";
import { API, request } from "../../lib/api";
import {
  Composition,
  Selection,
  selectedFrame,
  bounded,
  Point,
} from "./pageTypes";
import ContourEditor, { CutoutAsset } from "./ContourEditor";
import { RectEditor } from "./Inspector";

export default function GeometryInspector({
  data,
  selection,
  documentId,
  project,
  edit,
  select,
}: {
  data: Composition;
  selection: Selection;
  documentId: string;
  project: string;
  edit: (f: (d: Composition) => void, review?: boolean) => void;
  select: (s: Selection) => void;
}) {
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const editRef = useRef(edit);
  editRef.current = edit;
  const frame = selectedFrame(data, selection),
    layer = data.breakouts?.find((v) => v.id === selection?.id);
  const text =
    selection?.kind === "balloon"
      ? data.balloons.find((v) => v.id === selection.id)
      : selection?.kind === "sfx"
        ? data.sfx.find((v) => v.id === selection.id)
        : null;
  if (!frame) return null;
  const addAsset = (a: CutoutAsset) => {
    const id = crypto.randomUUID();
    editRef.current((d) => {
      (d.breakouts ??= []).push({
        id,
        panel_id: frame.panel_id,
        asset_id: a.id,
        asset_sha256: a.sha256,
        rect: {
          x: 0.3,
          y: 0.25,
          w: 0.3,
          h: Math.min(
            0.6,
            (((0.3 * a.height) / a.width) * data.paper_width) /
              data.paper_height,
          ),
        },
        z_index: 20,
        face_checked: false,
        protected_regions: [],
      });
    });
    select({ kind: "breakout", id });
  };
  const presets: Record<string, Point[] | null> = {
    rectangle: null,
    slant: [
      { x: 0, y: 0 },
      { x: 1, y: 0 },
      { x: 0.8, y: 1 },
      { x: 0, y: 1 },
    ],
    triangle: [
      { x: 0, y: 0 },
      { x: 1, y: 0.5 },
      { x: 0, y: 1 },
    ],
    diamond: [
      { x: 0.5, y: 0 },
      { x: 1, y: 0.5 },
      { x: 0.5, y: 1 },
      { x: 0, y: 0.5 },
    ],
  };
  return (
    <section
      className="surface geometry-inspector"
      aria-label="不规则分格与出框"
    >
      <h3>不规则分格与出框</h3>
      {error && (
        <p className="message error" role="alert">
          {error}
        </p>
      )}
      {selection?.kind === "frame" && (
        <>
          <label>
            格位形状
            <select
              aria-label="格位形状"
              disabled={frame.locked}
              value={frame.polygon ? "custom" : "rectangle"}
              onChange={(e) =>
                edit((d) => {
                  d.frames.find((v) => v.id === frame.id)!.polygon =
                    presets[e.target.value];
                })
              }
            >
              <option value="rectangle">矩形</option>
              <option value="slant">斜边四边形</option>
              <option value="triangle">三角形</option>
              <option value="diamond">菱形</option>
              {frame.polygon && <option value="custom">自定义顶点</option>}
            </select>
          </label>
          {frame.polygon?.map((v, i) => (
            <fieldset key={i} className="page-coordinates">
              <legend>顶点 {i + 1}</legend>
              {(["x", "y"] as const).map((k) => (
                <label key={k}>
                  {k}
                  <input
                    aria-label={`顶点 ${i + 1} ${k}`}
                    type="number"
                    min={0}
                    max={1}
                    step={0.005}
                    disabled={frame.locked}
                    value={v[k]}
                    onChange={(e) =>
                      edit((d) => {
                        d.frames.find((q) => q.id === frame.id)!.polygon![i][
                          k
                        ] = Math.max(0, Math.min(1, Number(e.target.value)));
                      })
                    }
                  />
                </label>
              ))}
            </fieldset>
          ))}
          <p className="hint">
            可拖动顶点或用方向键微调。顶点不得交叉。格内图像与文字按此轮廓裁切。
          </p>
        </>
      )}
      {text && (
        <label>
          文字层范围
          <select
            aria-label="文字层范围"
            value={text.placement || "panel"}
            onChange={(e) =>
              edit((d) => {
                const v =
                  selection!.kind === "balloon"
                    ? d.balloons.find((v) => v.id === text.id)!
                    : d.sfx.find((v) => v.id === text.id)!;
                const page = e.target.value === "page";
                if (page === (v.placement === "page")) return;
                v.rect = bounded(
                  page
                    ? {
                        x: frame.rect.x + v.rect.x * frame.rect.w,
                        y: frame.rect.y + v.rect.y * frame.rect.h,
                        w: v.rect.w * frame.rect.w,
                        h: v.rect.h * frame.rect.h,
                      }
                    : {
                        x: (v.rect.x - frame.rect.x) / frame.rect.w,
                        y: (v.rect.y - frame.rect.y) / frame.rect.h,
                        w: v.rect.w / frame.rect.w,
                        h: v.rect.h / frame.rect.h,
                      },
                );
                if ("tail" in v && v.tail)
                  v.tail = page
                    ? {
                        x: frame.rect.x + v.tail.x * frame.rect.w,
                        y: frame.rect.y + v.tail.y * frame.rect.h,
                      }
                    : {
                        x: Math.max(
                          0,
                          Math.min(1, (v.tail.x - frame.rect.x) / frame.rect.w),
                        ),
                        y: Math.max(
                          0,
                          Math.min(1, (v.tail.y - frame.rect.y) / frame.rect.h),
                        ),
                      };
                v.placement = page ? "page" : "panel";
              })
            }
          >
            <option value="panel">格内文字</option>
            <option value="page">页面出框文字</option>
          </select>
        </label>
      )}
      <label className="file-label">
        {busy ? "正在载入透明素材…" : "添加透明 PNG 人物出框"}
        <input
          type="file"
          accept="image/png"
          disabled={busy}
          onChange={async (e) => {
            const file = e.target.files?.[0];
            if (!file) return;
            setBusy(true);
            setError("");
            try {
              const body = new FormData();
              body.append("file", file);
              const a = await request(
                `/layout/compositions/${documentId}/cutout-assets`,
                { method: "POST", body },
              );
              addAsset(a);
            } catch (e) {
              setError(e instanceof Error ? e.message : "素材载入失败");
            } finally {
              setBusy(false);
              e.target.value = "";
            }
          }}
        />
      </label>
      <p className="hint">
        使用已抠图的透明素材。人物图层覆盖格线，文字可跨格；系统不自动分割人物或识别人脸。
      </p>
      <ContourEditor
        project={project}
        documentId={documentId}
        onCreated={addAsset}
      />
      {layer && (
        <>
          <img
            src={`${API}/assets/${layer.asset_id}`}
            alt="透明出框素材"
            style={{ maxHeight: 140, maxWidth: "100%", objectFit: "contain" }}
          />
          <RectEditor
            label="出框人物"
            value={layer.rect}
            onChange={(r) =>
              edit((d) => {
                d.breakouts!.find((v) => v.id === layer.id)!.rect = r;
              })
            }
          />
          <label>
            人物叠放顺序
            <input
              type="number"
              min={1}
              max={60}
              value={layer.z_index}
              onChange={(e) =>
                edit((d) => {
                  d.breakouts!.find((v) => v.id === layer.id)!.z_index =
                    Math.max(1, Math.min(60, Number(e.target.value)));
                })
              }
            />
          </label>
          <button
            onClick={() =>
              edit((d) => {
                d.breakouts!.find(
                  (v) => v.id === layer.id,
                )!.protected_regions.push({ x: 0.3, y: 0.02, w: 0.4, h: 0.25 });
              })
            }
          >
            添加出框人物脸部保护区
          </button>
          {layer.protected_regions.map((r, i) => (
            <div key={i}>
              <RectEditor
                label={`出框保护区 ${i + 1}`}
                value={r}
                onChange={(r) =>
                  edit((d) => {
                    d.breakouts!.find(
                      (v) => v.id === layer.id,
                    )!.protected_regions[i] = r;
                  })
                }
              />
              <button
                onClick={() =>
                  edit((d) => {
                    d.breakouts!.find(
                      (v) => v.id === layer.id,
                    )!.protected_regions.splice(i, 1);
                  })
                }
              >
                移除保护区 {i + 1}
              </button>
            </div>
          ))}
          <label className="checkbox">
            <input
              type="checkbox"
              checked={layer.face_checked}
              onChange={(e) =>
                edit((d) => {
                  d.breakouts!.find((v) => v.id === layer.id)!.face_checked =
                    e.target.checked;
                }, true)
              }
            />
            已核对出框人物轮廓及遮挡
          </label>
          <button
            onClick={() => {
              edit((d) => {
                d.breakouts = d.breakouts!.filter((v) => v.id !== layer.id);
              });
              select({ kind: "frame", id: frame.id });
            }}
          >
            移除此出框人物层
          </button>
        </>
      )}
    </section>
  );
}
