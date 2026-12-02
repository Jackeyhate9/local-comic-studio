"use client";
import {
  Composition,
  Doc,
  Rect,
  Selection,
  Font,
  Output,
  Panel,
  selectedFrame,
  bounded,
  Balloon,
} from "./pageTypes";
type Person = { id: string; data: { name: string } };
type Props = {
  data: Composition;
  selection: Selection;
  fonts: Font[];
  outputs: Output[];
  panels: Panel[];
  people: Person[];
  edit: (fn: (d: Composition) => void, review?: boolean) => void;
  select: (s: Selection) => void;
  protect: () => void;
};

export function RectEditor({
  value,
  onChange,
  label,
}: {
  value: Rect;
  onChange: (r: Rect) => void;
  label: string;
}) {
  return (
    <fieldset className="page-coordinates">
      <legend>{label} · 相对坐标 0—1</legend>
      {(["x", "y", "w", "h"] as const).map((k) => (
        <label key={k}>
          {label + " " + k}
          <input
            type="number"
            min={0}
            max={1}
            step={0.005}
            value={Number(value[k].toFixed(4))}
            onChange={(e) =>
              onChange(bounded({ ...value, [k]: Number(e.target.value) }))
            }
          />
        </label>
      ))}
    </fieldset>
  );
}

export function newBalloon(
  d: Composition,
  panelId: string,
  font: Font,
  text = "请编辑对白",
  speaker: string | null = null,
  kind: Balloon["kind"] = "speech",
) {
  const id = crypto.randomUUID();
  d.balloons.push({
    id,
    panel_id: panelId,
    text,
    speaker_id: speaker,
    kind,
    shape:
      kind === "narration" ? "box" : kind === "thought" ? "thought" : "ellipse",
    rect: { x: 0.04, y: 0.04, w: 0.7, h: 0.26 },
    tail: null,
    font_id: font.id,
    font_sha256: font.sha256,
    font_size: 18,
    line_height: 1.3,
    locked: false,
    placed: true,
    source_anchor: {},
  });
  return id;
}

export default function Inspector(p: Props) {
  const d = p.data,
    f = selectedFrame(d, p.selection),
    b =
      p.selection?.kind === "balloon"
        ? d.balloons.find((v) => v.id === p.selection!.id)
        : undefined,
    s =
      p.selection?.kind === "sfx"
        ? d.sfx.find((v) => v.id === p.selection!.id)
        : undefined,
    r =
      p.selection?.kind === "region"
        ? f?.regions.find((v) => v.id === p.selection!.id)
        : undefined;
  const panel = p.panels.find((v) => v.id === f?.panel_id),
    people = p.people.filter((v) => panel?.data.characters.includes(v.id));
  const dialogueFont =
    p.fonts.find((v) => v.id === d.balloons[0]?.font_id) || p.fonts[0];
  const changeFrame = (
    fn: (frame: NonNullable<typeof f>) => void,
    review = false,
  ) =>
    p.edit((next) => {
      const frame = next.frames.find((v) => v.id === f?.id);
      if (frame) fn(frame);
    }, review);
  const changeBubble = (fn: (bubble: NonNullable<typeof b>) => void) =>
    p.edit((next) => {
      const item = next.balloons.find((v) => v.id === b?.id);
      if (item) fn(item);
    });
  const changeSFX = (fn: (item: NonNullable<typeof s>) => void) =>
    p.edit((next) => {
      const item = next.sfx.find((v) => v.id === s?.id);
      if (item) fn(item);
    });
  const move = (direction: number) =>
    p.edit((next) => {
      const at = next.frames.findIndex((v) => v.id === f?.id),
        to = at + direction;
      if (
        at < 0 ||
        to < 0 ||
        to >= next.frames.length ||
        next.frames[at].locked ||
        next.frames[to].locked
      )
        return;
      [next.frames[at].rect, next.frames[to].rect] = [
        next.frames[to].rect,
        next.frames[at].rect,
      ];
      [next.frames[at], next.frames[to]] = [next.frames[to], next.frames[at]];
    });
  const fontControl = (
    item: { font_id: string; font_size: number },
    change: (id: string, size: number) => void,
  ) => (
    <div className="page-two-fields">
      <label>
        文字字体
        <select
          aria-label="文字字体"
          value={item.font_id}
          onChange={(e) => change(e.target.value, item.font_size)}
        >
          {p.fonts.map((font) => (
            <option key={font.id} value={font.id}>
              {font.display_name || font.name}
            </option>
          ))}
        </select>
      </label>
      <label>
        文字字号
        <input
          type="number"
          min={10}
          max={80}
          value={item.font_size}
          onChange={(e) => change(item.font_id, Number(e.target.value))}
        />
      </label>
    </div>
  );
  return (
    <aside className="page-inspector">
      <h2>
        {r
          ? "保护区"
          : b
            ? "对白与气泡"
            : s
              ? "拟声词"
              : f
                ? "格位与图片"
                : "页面属性"}
      </h2>
      {!f && (
        <>
          <label>
            页面标题
            <input
              value={d.title}
              maxLength={120}
              onChange={(e) =>
                p.edit((v) => {
                  v.title = e.target.value;
                })
              }
            />
          </label>
          <div className="page-two-fields">
            <label>
              纸张宽 mm
              <input
                type="number"
                min={100}
                max={500}
                value={d.paper_width}
                onChange={(e) =>
                  p.edit((v) => {
                    v.paper_width = Number(e.target.value);
                  })
                }
              />
            </label>
            <label>
              纸张高 mm
              <input
                type="number"
                min={100}
                max={4000}
                value={d.paper_height}
                onChange={(e) =>
                  p.edit((v) => {
                    v.paper_height = Number(e.target.value);
                  })
                }
              />
            </label>
          </div>
          <label>
            阅读方向
            <select
              aria-label="阅读方向"
              value={d.reading_direction}
              onChange={(e) =>
                p.edit((v) => {
                  v.reading_direction = e.target
                    .value as Composition["reading_direction"];
                })
              }
            >
              <option value="ltr">从左到右、从上到下</option>
              <option value="rtl">从右到左、从上到下</option>
            </select>
          </label>
          <label>
            页边距
            <input
              type="number"
              min={0.01}
              max={0.1}
              step={0.005}
              value={d.margin}
              onChange={(e) =>
                p.edit((v) => {
                  v.margin = Number(e.target.value);
                })
              }
            />
          </label>
          <label>
            格间距
            <input
              type="number"
              min={0.005}
              max={0.08}
              step={0.005}
              value={d.gutter}
              onChange={(e) =>
                p.edit((v) => {
                  v.gutter = Number(e.target.value);
                })
              }
            />
          </label>
          <label>
            边框粗细
            <input
              type="number"
              min={0}
              max={8}
              step={0.5}
              value={d.border}
              onChange={(e) =>
                p.edit((v) => {
                  v.border = Number(e.target.value);
                })
              }
            />
          </label>
          <p className="hint">
            方向和间距编辑后，使用“应用分格草稿”重新排格；不会镜像图片。
          </p>
        </>
      )}
      {f && (
        <>
          <p className="hint">
            第 {d.frames.indexOf(f) + 1} 格 · {panel?.data.action}
          </p>
          <div className="actions">
            <button onClick={() => p.select({ kind: "frame", id: f.id })}>
              选择格位
            </button>
            <button onClick={p.protect}>框选脸部 / 道具保护区</button>
          </div>
          <label className="inline-check">
            <input
              type="checkbox"
              checked={f.face_checked}
              onChange={(e) =>
                changeFrame((v) => {
                  v.face_checked = e.target.checked;
                }, true)
              }
            />
            已人工核对该格全部文字、尾巴与脸部/道具
          </label>
        </>
      )}
      {f && !b && !s && !r && (
        <>
          <div className="actions">
            <button
              disabled={f.locked || d.frames.indexOf(f) === 0}
              onClick={() => move(-1)}
            >
              格位前移
            </button>
            <button
              disabled={f.locked || d.frames.indexOf(f) === d.frames.length - 1}
              onClick={() => move(1)}
            >
              格位后移
            </button>
          </div>
          <label className="inline-check">
            <input
              type="checkbox"
              checked={f.locked}
              onChange={(e) =>
                changeFrame((v) => {
                  v.locked = e.target.checked;
                })
              }
            />
            锁定格位几何
          </label>
          <RectEditor
            value={f.rect}
            label="格位"
            onChange={(rect) =>
              changeFrame((v) => {
                if (!v.locked) v.rect = rect;
              })
            }
          />
          <label>
            固定图片版本
            <select
              aria-label="固定图片版本"
              value={f.output_id}
              onChange={(e) =>
                p.edit((next) => {
                  const frame = next.frames.find((v) => v.id === f.id)!,
                    out = p.outputs.find((o) => o.id === e.target.value)!;
                  frame.output_id = out.id;
                  frame.asset_sha256 = out.metadata.output_sha256;
                  frame.regions = [];
                  frame.crop = { x: 0, y: 0, w: 1, h: 1 };
                  frame.source_revision =
                    panel?.revision || frame.source_revision;
                  next.balloons
                    .filter((v) => v.panel_id === f.panel_id)
                    .forEach((v) => {
                      v.tail = null;
                    });
                })
              }
            >
              {p.outputs
                .filter((o) => o.panel_id === f.panel_id)
                .map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.adopted ? "采用" : "候选"} · {o.id.slice(0, 8)} · Seed{" "}
                    {o.metadata.inputs.seed}
                  </option>
                ))}
            </select>
          </label>
          <p className="hint">
            替换仅影响此格；清除本格旧保护区和尾巴锚点，需重新核对。
          </p>
          <label>
            图片显示
            <select
              aria-label="图片显示"
              value={f.fit}
              onChange={(e) =>
                changeFrame((v) => {
                  v.fit = e.target.value as "contain" | "cover";
                })
              }
            >
              <option value="contain">完整显示，保留留白</option>
              <option value="cover">裁剪填充，保持比例</option>
            </select>
          </label>
          <RectEditor
            value={f.crop}
            label="原图裁剪"
            onChange={(rect) =>
              changeFrame((v) => {
                v.crop = rect;
              })
            }
          />
          <h3>文字图层</h3>
          {d.balloons
            .filter((v) => v.panel_id === f.panel_id)
            .map((v) => (
              <button
                key={v.id}
                className="page-layer"
                onClick={() => p.select({ kind: "balloon", id: v.id })}
              >
                {v.text}
              </button>
            ))}
          {d.sfx
            .filter((v) => v.panel_id === f.panel_id)
            .map((v) => (
              <button
                key={v.id}
                className="page-layer"
                onClick={() => p.select({ kind: "sfx", id: v.id })}
              >
                拟声词：{v.text}
              </button>
            ))}
          <div className="actions">
            <button
              disabled={
                !p.fonts.length ||
                d.balloons.filter((v) => v.panel_id === f.panel_id).length >= 4
              }
              onClick={() => {
                const id = crypto.randomUUID();
                p.edit((next) => {
                  const made = newBalloon(
                    next,
                    f.panel_id,
                    dialogueFont,
                    "请编辑对白",
                    people[0]?.id || null,
                  );
                  next.balloons.find((v) => v.id === made)!.id = id;
                });
                p.select({ kind: "balloon", id });
              }}
            >
              新增气泡
            </button>
            <button
              disabled={
                !p.fonts.length ||
                d.sfx.filter((v) => v.panel_id === f.panel_id).length >= 4
              }
              onClick={() => {
                const id = crypto.randomUUID(),
                  font = p.fonts[0];
                p.edit((next) => {
                  next.sfx.push({
                    id,
                    panel_id: f.panel_id,
                    text: "沙沙",
                    rect: { x: 0.1, y: 0.7, w: 0.7, h: 0.2 },
                    font_id: font.id,
                    font_sha256: font.sha256,
                    font_size: 26,
                    rotation: 0,
                  });
                });
                p.select({ kind: "sfx", id });
              }}
            >
              新增拟声词
            </button>
          </div>
          <details>
            <summary>当前分镜对白 · 逐句手动合并</summary>
            {panel?.data.dialogue.map((v, i) => (
              <div key={i}>
                <p>{v.text}</p>
                <button
                  disabled={
                    d.balloons.filter((b) => b.panel_id === f.panel_id)
                      .length >= 4
                  }
                  onClick={() =>
                    p.edit((next) => {
                      newBalloon(
                        next,
                        f.panel_id,
                        dialogueFont,
                        v.text,
                        v.speaker_id || null,
                        v.kind,
                      );
                    })
                  }
                >
                  新增此句为气泡
                </button>
              </div>
            ))}
            <p className="hint">
              不会覆盖已编辑的气泡；重复或旧句由你选择删除。
            </p>
          </details>
          <h3>保护区</h3>
          {f.regions.map((region) => (
            <button
              className="page-layer"
              key={region.id}
              onClick={() => p.select({ kind: "region", id: region.id })}
            >
              {region.kind === "face" ? "脸部" : "关键道具"} ·{" "}
              {region.id.slice(0, 6)}
            </button>
          ))}
        </>
      )}
      {b && (
        <>
          <label>
            气泡对白
            <textarea
              aria-label="气泡对白"
              maxLength={40}
              rows={3}
              value={b.text}
              onChange={(e) =>
                changeBubble((v) => {
                  v.text = e.target.value;
                })
              }
            />
          </label>
          <small>{Array.from(b.text).length}/40 字</small>
          <label>
            发言类型
            <select
              aria-label="发言类型"
              value={b.kind}
              onChange={(e) =>
                changeBubble((v) => {
                  v.kind = e.target.value as Balloon["kind"];
                  if (v.kind === "narration") v.speaker_id = null;
                })
              }
            >
              <option value="speech">对白</option>
              <option value="thought">内心独白</option>
              <option value="narration">旁白</option>
            </select>
          </label>
          <label>
            说话者
            <select
              aria-label="说话者"
              value={b.speaker_id || ""}
              onChange={(e) =>
                changeBubble((v) => {
                  v.speaker_id = e.target.value || null;
                })
              }
            >
              <option value="">未指定 / 旁白</option>
              {people.map((v) => (
                <option value={v.id} key={v.id}>
                  {v.data.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            气泡形状
            <select
              aria-label="气泡形状"
              value={b.shape}
              onChange={(e) =>
                changeBubble((v) => {
                  v.shape = e.target.value as Balloon["shape"];
                })
              }
            >
              <option value="ellipse">椭圆气泡</option>
              <option value="circle">圆形气泡</option>
              <option value="box">旁白框</option>
              <option value="thought">内心独白框</option>
            </select>
          </label>
          <label>
            对白归属画格
            <select
              aria-label="对白归属画格"
              value={b.panel_id}
              onChange={(e) =>
                p.edit((next) => {
                  const item = next.balloons.find((v) => v.id === b.id)!;
                  item.panel_id = e.target.value;
                  item.rect = { x: 0.04, y: 0.04, w: 0.7, h: 0.26 };
                  item.tail = null;
                  item.speaker_id = null;
                  item.source_anchor = {};
                })
              }
            >
              {d.frames.map((v, i) => (
                <option key={v.id} value={v.panel_id}>
                  第 {i + 1} 格
                </option>
              ))}
            </select>
          </label>
          {fontControl(b, (id, size) =>
            changeBubble((v) => {
              v.font_id = id;
              v.font_sha256 = p.fonts.find((f) => f.id === id)!.sha256;
              v.font_size = size;
            }),
          )}
          <label>
            行高
            <input
              type="number"
              min={1}
              max={2}
              step={0.05}
              value={b.line_height}
              onChange={(e) =>
                changeBubble((v) => {
                  v.line_height = Number(e.target.value);
                })
              }
            />
          </label>
          <RectEditor
            value={b.rect}
            label="气泡"
            onChange={(rect) =>
              changeBubble((v) => {
                v.rect = rect;
                v.placed = true;
              })
            }
          />
          <label className="inline-check">
            <input
              type="checkbox"
              checked={b.locked}
              onChange={(e) =>
                changeBubble((v) => {
                  v.locked = e.target.checked;
                })
              }
            />
            锁定自动放置和拖动
          </label>
          <label className="inline-check">
            <input
              type="checkbox"
              checked={b.placed}
              onChange={(e) =>
                changeBubble((v) => {
                  v.placed = e.target.checked;
                })
              }
            />
            该气泡已放置
          </label>
          <button
            onClick={() =>
              changeBubble((v) => {
                v.tail = v.tail ? null : { x: 0.5, y: 0.65 };
              })
            }
          >
            {b.tail ? "移除尾巴锚点" : "添加尾巴 / 说话者锚点"}
          </button>
          {b.tail && (
            <div className="page-two-fields">
              {(["x", "y"] as const).map((k) => (
                <label key={k}>
                  尾巴 {k}
                  <input
                    type="number"
                    min={0}
                    max={1}
                    step={0.01}
                    value={b.tail![k]}
                    onChange={(e) =>
                      changeBubble((v) => {
                        v.tail = {
                          ...v.tail!,
                          [k]: Math.max(0, Math.min(1, Number(e.target.value))),
                        };
                      })
                    }
                  />
                </label>
              ))}
            </div>
          )}
          <div className="actions">
            {[-1, 1].map((direction) => (
              <button
                key={direction}
                onClick={() =>
                  p.edit((next) => {
                    const indexes = next.balloons
                        .map((v, i) => (v.panel_id === b.panel_id ? i : -1))
                        .filter((i) => i >= 0),
                      at = indexes.indexOf(
                        next.balloons.findIndex((v) => v.id === b.id),
                      ),
                      to = at + direction;
                    if (to < 0 || to >= indexes.length) return;
                    [next.balloons[indexes[at]], next.balloons[indexes[to]]] = [
                      next.balloons[indexes[to]],
                      next.balloons[indexes[at]],
                    ];
                  })
                }
              >
                {direction < 0 ? "对白前移" : "对白后移"}
              </button>
            ))}
            <button
              onClick={() => {
                p.edit((next) => {
                  next.balloons = next.balloons.filter((v) => v.id !== b.id);
                });
                p.select({ kind: "frame", id: f!.id });
              }}
            >
              删除气泡
            </button>
          </div>
        </>
      )}
      {s && (
        <>
          <label>
            拟声词文字
            <input
              maxLength={20}
              value={s.text}
              onChange={(e) =>
                changeSFX((v) => {
                  v.text = e.target.value;
                })
              }
            />
          </label>
          {fontControl(s, (id, size) =>
            changeSFX((v) => {
              v.font_id = id;
              v.font_sha256 = p.fonts.find((f) => f.id === id)!.sha256;
              v.font_size = size;
            }),
          )}
          <label>
            拟声词旋转角度
            <input
              type="number"
              min={-180}
              max={180}
              value={s.rotation}
              onChange={(e) =>
                changeSFX((v) => {
                  v.rotation = Number(e.target.value);
                })
              }
            />
          </label>
          <RectEditor
            value={s.rect}
            label="拟声词"
            onChange={(rect) =>
              changeSFX((v) => {
                v.rect = rect;
              })
            }
          />
          <button
            onClick={() => {
              p.edit((next) => {
                next.sfx = next.sfx.filter((v) => v.id !== s.id);
              });
              p.select({ kind: "frame", id: f!.id });
            }}
          >
            删除拟声词
          </button>
        </>
      )}
      {r && f && (
        <>
          <label>
            保护区用途
            <select
              aria-label="保护区用途"
              value={r.kind}
              onChange={(e) =>
                changeFrame((v) => {
                  v.regions.find((x) => x.id === r.id)!.kind = e.target
                    .value as "face" | "prop";
                })
              }
            >
              <option value="face">脸部</option>
              <option value="prop">关键道具</option>
            </select>
          </label>
          <RectEditor
            value={r.rect}
            label="保护区原图坐标"
            onChange={(rect) =>
              changeFrame((v) => {
                v.regions.find((x) => x.id === r.id)!.rect = rect;
              })
            }
          />
          <button
            onClick={() => {
              changeFrame((v) => {
                v.regions = v.regions.filter((x) => x.id !== r.id);
              });
              p.select({ kind: "frame", id: f.id });
            }}
          >
            删除此保护区
          </button>
          <p className="hint">
            保护区绑定此图片版本；裁剪和格位变换会换算到页面，换图需重新确认。
          </p>
        </>
      )}
    </aside>
  );
}
