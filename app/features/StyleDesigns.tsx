"use client";
import { useEffect, useRef, useState } from "react";
import { API, request, json } from "../lib/api";
type Candidate = {
  output_id: string;
  asset_id: string;
  sha256: string;
  character_revision: number;
  stale: boolean;
  source?: string;
  performance_label?: string;
};
type Row = {
  outfits: { id: string; data: { name: string } }[];
  character: {
    id: string;
    revision: number;
    locked: boolean;
    data: { name: string };
  };
  approved: { output_id: string } | null;
  candidates: Candidate[];
  jobs: { id: string; status: string; error?: string }[];
};
const checks = [
  ["identity", "仍是本项目角色，年龄、发型和服装正确"],
  ["face", "五官简化与目标画风一致"],
  ["proportions", "头身比和身体轮廓与目标画风一致"],
  ["gesture", "动作姿态和表情具有目标画风特征"],
] as const;
function CropPreview({ asset, bbox }: { asset: string; bbox: number[] }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const image = new window.Image();
    let active = true;
    image.onload = () => {
      if (!active || !ref.current) return;
      const [x1, y1, x2, y2] = bbox,
        w = (x2 - x1) * image.width,
        h = (y2 - y1) * image.height;
      const ctx = ref.current.getContext("2d");
      if (!ctx) return;
      if (
        w <= 0 ||
        h <= 0 ||
        bbox.some((v) => !Number.isFinite(v) || v < 0 || v > 1)
      ) {
        ctx.clearRect(0, 0, ref.current.width, ref.current.height);
        return;
      }
      const scale = Math.min(320 / w, 400 / h);
      ref.current.width = Math.max(1, Math.round(w * scale));
      ref.current.height = Math.max(1, Math.round(h * scale));
      ctx.drawImage(
        image,
        x1 * image.width,
        y1 * image.height,
        w,
        h,
        0,
        0,
        ref.current.width,
        ref.current.height,
      );
    };
    image.src = `${API}/assets/${asset}`;
    return () => {
      active = false;
      image.onload = null;
    };
  }, [asset, bbox]);
  return (
    <figure>
      <canvas ref={ref} role="img" aria-label="确认后用于生成的裁剪人物预览">
        裁剪人物参考预览
      </canvas>
      <figcaption>裁剪预览：应只包含一个完整角色。</figcaption>
    </figure>
  );
}
export default function StyleDesigns({
  project,
  styleHash,
  onDone,
  disabled = false,
}: {
  project: string;
  styleHash: string;
  onDone: () => Promise<void>;
  disabled?: boolean;
}) {
  const [rows, setRows] = useState<Row[]>([]),
    [refresh, setRefresh] = useState(0),
    [error, setError] = useState(""),
    [busy, setBusy] = useState("");
  const [outfitChoices, setOutfitChoices] = useState<Record<string, string>>(
    {},
  );
  const [selected, setSelected] = useState<Record<string, string[]>>({}),
    [crops, setCrops] = useState<Record<string, number[]>>({});
  const [seeds, setSeeds] = useState<Record<string, number>>({}),
    [notes, setNotes] = useState<Record<string, string>>({});
  const [performances, setPerformances] = useState<{id:string;label:string;kind:string}[]>([]);
  const [performanceChoices, setPerformanceChoices] = useState<Record<string,string>>({});
  useEffect(()=>{const controller=new AbortController();request('/styles/performance-catalog',{signal:controller.signal}).then(data=>{if(!controller.signal.aborted)setPerformances(data.items);}).catch(e=>{if(!controller.signal.aborted)setError(e.message);});return ()=>controller.abort();},[]);
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function load() {
      try {
        const data = await request(
          `/styles/projects/${project}/character-designs`,
          { signal: controller.signal },
        );
        if (controller.signal.aborted) return;
        setRows(data.characters);
        if (
          data.characters.some((v: Row) =>
            v.jobs.some((j) =>
              [
                "queued",
                "running",
                "waiting_resource",
                "waiting_dependencies",
              ].includes(j.status),
            ),
          )
        )
          timer = setTimeout(load, 2500);
      } catch (e) {
        if (!controller.signal.aborted)
          setError(e instanceof Error ? e.message : "读取人物设定失败");
      }
    }
    void load();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [project, styleHash, refresh]);
  async function act(id: string, fn: () => Promise<void>) {
    setBusy(id);
    setError("");
    try {
      await fn();
      setRefresh((v) => v + 1);
      await onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : "人物设定操作失败");
    } finally {
      setBusy("");
    }
  }
  return (
    <section className="style-designs" aria-label="本画风人物设定">
      <h3>先确认本画风人物设定</h3>
      <p className="hint">
        可按人物档案生成草稿，也可上传已有本画风设定，核对后用于后续画格。仅换色调不算通过。默认裁剪左侧全身；上传图请按实际位置调整，确保只有一个完整角色。人物或服装修改后需要重新确认，设定不会自动采用或重绘。
      </p>
      {!rows.length && <p>先在人物资产库建立角色，再生成设定。</p>}
      {rows.map((row) => (
        <details key={row.character.id} open={!row.approved}>
          <summary>
            {row.character.data.name} ·{" "}
            {row.approved ? "本画风设定已确认" : "待确认造型"}
          </summary>
          <label>
            上传已有本画风设定
            <input
              type="file"
              aria-label={row.character.data.name + " 上传已有本画风设定"}
              accept="image/png,image/jpeg,image/webp"
              disabled={!!busy || disabled || row.character.locked}
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (!file) return;
                void act(row.character.id, async () => {
                  const form = new FormData();
                  form.append("file", file);
                  const asset = await request(
                    `/entities/${row.character.id}/assets?purpose=character_sheet`,
                    { method: "POST", body: form },
                  );
                  await request(
                    `/styles/projects/${project}/character-designs/from-asset`,
                    json({
                      asset_id: asset.id,
                      expected_revision: asset.entity.revision,
                    }),
                  );
                });
              }}
            />
          </label>
          <label>
            设定 Seed
            <input
              type="number"
              aria-label={row.character.data.name + " 设定 Seed"}
              disabled={!!busy || disabled}
              min={0}
              max={Number.MAX_SAFE_INTEGER}
              value={seeds[row.character.id] ?? 95100}
              onChange={(e) =>
                setSeeds((v) => ({
                  ...v,
                  [row.character.id]: Number(e.target.value),
                }))
              }
            />
          </label>
          <label>人物练习<select aria-label={row.character.data.name + " 人物练习"} disabled={!!busy || disabled} value={performanceChoices[row.character.id] || ""} onChange={e=>setPerformanceChoices(v=>({...v,[row.character.id]:e.target.value}))}><option value="">基础造型设定（三项研究）</option>{performances.map(p=><option key={p.id} value={p.id}>{p.kind === 'expression' ? '表情' : p.kind === 'pose' ? '动作' : '视角'} · {p.label}</option>)}</select></label>
          <p className="hint">实验性人物练习：表情源自 VNCCS，动作和视角为本工作台预设。当前模型仍可能沿用中性表情和站姿，需实看核对，未达到要求请保留未确认。练习需先确认基础人物设定；每次生成一个候选，默认不替换参考。确认时请调整裁剪到实际人物。</p>
          <label>
            手动修订说明
            <textarea
              aria-label={row.character.data.name + " 设定修订说明"}
              disabled={!!busy || disabled}
              maxLength={1000}
              value={notes[row.character.id] || ""}
              placeholder="例如：眼睛改为点眼，缩短四肢；保留角色身份。修改后需主动点击生成。"
              onChange={(e) =>
                setNotes((v) => ({ ...v, [row.character.id]: e.target.value }))
              }
            />
          </label>
          {!!row.outfits.length && (
            <label>
              设定服装
              <select
                aria-label={row.character.data.name + " 设定服装"}
                disabled={!!busy || disabled}
                value={outfitChoices[row.character.id] || row.outfits[0].id}
                onChange={(e) =>
                  setOutfitChoices((v) => ({
                    ...v,
                    [row.character.id]: e.target.value,
                  }))
                }
              >
                {row.outfits.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.data.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          <button
            type="button"
            disabled={
              !!busy ||
              disabled ||
              row.character.locked ||
              row.jobs.some((j) =>
                [
                  "queued",
                  "running",
                  "waiting_resource",
                  "waiting_dependencies",
                  "paused",
                ].includes(j.status),
              )
            }
            onClick={() =>
              act(row.character.id, async () => {
                await request(
                  `/styles/projects/${project}/character-designs`,
                  json({
                    character_id: row.character.id,
                    expected_revision: row.character.revision,
                    seed: seeds[row.character.id] ?? 95100,
                    note: notes[row.character.id] || "",
                    performance_id: performanceChoices[row.character.id] || null,
                    outfit_id:
                      outfitChoices[row.character.id] ||
                      row.outfits[0]?.id ||
                      null,
                  }),
                );
              })
            }
          >
            生成人物画风设定
          </button>
          {row.character.locked && (
            <p className="hint">人物档案已锁定，请先解锁再建立设定。</p>
          )}
          {row.jobs.slice(0, 1).map((j) => (
            <p role="status" key={j.id}>
              设定任务：
              {(
                {
                  queued: "排队中",
                  running: "生成中",
                  succeeded: "已生成，需实看确认",
                  failed: "失败",
                  paused: "已暂停",
                  waiting_resource: "等待本地资源",
                } as Record<string, string>
              )[j.status] || j.status}
              {j.error ? " · " + j.error : ""}
            </p>
          ))}
          {row.candidates.map((c) => {
            const agreed = selected[c.output_id] || [],
              bbox = crops[c.output_id] || [0, 0, 0.44, 1],
              confirmed = row.approved?.output_id === c.output_id,
              stale = c.stale && !confirmed;
            let legend = "候选设定 · 请放大核对";
            if (stale) legend = "历史设定 · 人物已变化";
            if (confirmed) legend = "已确认的人物设定";
            return (
              <fieldset
                key={c.output_id}
                disabled={
                  !!busy ||
                  disabled ||
                  confirmed ||
                  stale ||
                  row.character.locked
                }
                className="style-design-candidate"
              >
                <legend>
                  {legend} · {c.performance_label || "基础设定"}
                  {c.source === "uploaded_reference" ? " · 上传资产" : ""}
                </legend>
                <a
                  href={`${API}/assets/${c.asset_id}`}
                  target="_blank"
                  rel="noreferrer"
                >
                  <img
                    src={`${API}/assets/${c.asset_id}`}
                    alt={row.character.data.name + "画风人物设定原图"}
                  />
                </a>
                {checks.map(([key, label]) => (
                  <label className="check" key={key}>
                    <input
                      type="checkbox"
                      checked={confirmed || agreed.includes(key)}
                      onChange={(e) =>
                        setSelected((v) => ({
                          ...v,
                          [c.output_id]: e.target.checked
                            ? [...agreed, key]
                            : agreed.filter((k) => k !== key),
                        }))
                      }
                    />
                    {label}
                  </label>
                ))}
                <div className="fields">
                  {["裁剪左 x", "裁剪上 y", "裁剪右 x", "裁剪下 y"].map(
                    (label, i) => (
                      <label key={label}>
                        {label}
                        <input
                          type="number"
                          aria-label={row.character.data.name + " " + label}
                          min={0}
                          max={1}
                          step={0.01}
                          value={bbox[i]}
                          onChange={(e) =>
                            setCrops((v) => {
                              const next = [...bbox];
                              next[i] = Number(e.target.value);
                              return { ...v, [c.output_id]: next };
                            })
                          }
                        />
                      </label>
                    ),
                  )}
                </div>
                <CropPreview asset={c.asset_id} bbox={bbox} />
                <button
                  type="button"
                  disabled={agreed.length !== 4 || !!busy || confirmed || stale}
                  onClick={() =>
                    act(c.output_id, async () => {
                      await request(
                        `/styles/projects/${project}/character-designs/${c.output_id}/confirm`,
                        json({
                          expected_revision: row.character.revision,
                          output_sha256: c.sha256,
                          checks: agreed,
                          bbox,
                        }),
                      );
                    })
                  }
                >
                  确认设定并用于后续画格
                </button>
              </fieldset>
            );
          })}
        </details>
      ))}
      {error && (
        <p role="alert" className="message error">
          {error}
        </p>
      )}
    </section>
  );
}
