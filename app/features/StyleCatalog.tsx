"use client";
import { useEffect, useState } from "react";
import { Lock, Search } from "lucide-react";
import { API, request, json } from "../lib/api";
import StyleDesigns from "./StyleDesigns";
import StyleEngineWorkbench from "./StyleEngineWorkbench";
export type StyleStatus = {
  binding: {
    style_id: string;
    revision: number;
    style_revision: number;
    name: string;
    era: string;
    profile_sha256: string;
    catalog_id: string | null;
    library_version?: string | null;
    family?: string;
    color_mode?: "color" | "monochrome" | null;
    constraints?: { monochrome?: boolean };
  } | null;
  valid: boolean;
  outdated_adopted: number;
  error?: string;
};
type Entry = {
  id: string;
  name: string;
  era: string;
  description: string;
  tags: string[];
  profile: Record<string, string>;
  preview_available: boolean;
  family?: string;
  shape_signature?: string;
  preview_scope?: string;
};
export default function StyleCatalog({
  project,
  compact = false,
  disabled = false,
  onApplied,
  existingStyle,
}: {
  project: string;
  compact?: boolean;
  disabled?: boolean;
  onApplied: () => Promise<void>;
  existingStyle?: { id: string; name: string };
}) {
  const [libraryVersion, setLibraryVersion] = useState("");
  const [status, setStatus] = useState<StyleStatus | null>(null);
  const [entries, setEntries] = useState<Entry[]>([]),
    [eras, setEras] = useState<string[]>([]);
  const [query, setQuery] = useState(""),
    [era, setEra] = useState(""),
    [selected, setSelected] = useState("");
  const [family, setFamily] = useState("structural");
  const [colorMode, setColorMode] = useState<"color" | "monochrome">("color");
  const [loading, setLoading] = useState(true),
    [saving, setSaving] = useState(false),
    [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    request(`/styles/projects/${project}/binding`, {
      signal: controller.signal,
    })
      .then((next) => {
        if (controller.signal.aborted) return;
        setStatus(next);
        setColorMode(next.binding?.color_mode || (next.binding?.constraints?.monochrome ? "monochrome" : "color"));
        if (next.binding?.catalog_id) {
          setSelected(next.binding.catalog_id);
          setFamily(
            next.binding.family === "structural" ? "structural" : "legacy",
          );
        }
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, [project]);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    const timer = setTimeout(async () => {
      try {
        const data = await request(
          `/styles/catalog?q=${encodeURIComponent(query)}&era=${encodeURIComponent(era)}&family=${family}&color_mode=${colorMode}`,
          { signal: controller.signal },
        );
        setEntries(data.entries);
        setLibraryVersion(data.version);
        setEras(data.eras);
        setSelected((v) =>
          data.entries.some((e: Entry) => e.id === v)
            ? v
            : data.entries[0]?.id || "",
        );
      } catch (e) {
        if (!controller.signal.aborted)
          setError(e instanceof Error ? e.message : "画风检索失败");
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }, 250);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [query, era, family, colorMode]);
  const chosen = entries.find((e) => e.id === selected),
    binding = status?.binding;
  async function apply(existingId?: string) {
    if ((!chosen && !existingId) || !status) return;
    setSaving(true);
    setError("");
    try {
      const next = await request(
        `/styles/projects/${project}/binding`,
        json(
          {
            expected_revision: binding?.revision || 0,
            ...(existingId
              ? { existing_style_id: existingId }
              : { catalog_id: chosen!.id, ...(chosen?.family === "structural" ? {color_mode: colorMode} : {}) }),
          },
          "PUT",
        ),
      );
      setStatus(next);
      await onApplied();
    } catch (e) {
      setError(e instanceof Error ? e.message : "固定画风失败");
      const latest = await request(`/styles/projects/${project}/binding`).catch(
        () => null,
      );
      if (latest) setStatus(latest);
    } finally {
      setSaving(false);
    }
  }
  const body = (
    <>
      {existingStyle && (
        <div className="style-choice">
          <p>
            当前档案：<strong>{existingStyle.name}</strong>
          </p>
          <button
            type="button"
            disabled={
              disabled ||
              saving ||
              !status ||
              (status.valid && binding?.style_id === existingStyle.id)
            }
            onClick={() => apply(existingStyle.id)}
          >
            固定当前画风档案
          </button>
        </div>
      )}
      <div className="fields style-filters">
        <label>
          预设类型
          <select
            aria-label="画风预设类型"
            value={family}
            onChange={(e) => setFamily(e.target.value)}
          >
            <option value="structural">造型画风（六类）</option>
            <option value="legacy">既有表现预设</option>
            <option value="">全部预设</option>
          </select>
        </label>
        <label>
          按年代分类
          <select
            aria-label="画风年代"
            value={era}
            onChange={(e) => setEra(e.target.value)}
          >
            <option value="">不限年代</option>
            {eras.map((v) => (
              <option key={v} value={v}>
                {v.slice(0, 4)} 年代
              </option>
            ))}
          </select>
        </label>
        <label>
          搜索画风
          <Search size={14} aria-hidden="true" />
          <input
            aria-label="搜索画风"
            maxLength={120}
            placeholder="例如：黑白、水彩、港漫、webtoon"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
      </div>
      <p className="hint">
        造型画风区分五官、头身比、轮廓和动作，可选择彩色或黑白表现。年代为辅助标签，先选择再固定到本项目。
      </p>
      <div className="style-catalog-results" aria-busy={loading}>
        <ul className="style-catalog-list" aria-label="可选画风">
          {entries.map((e) => (
            <li key={e.id}>
              <button
                type="button"
                className={selected === e.id ? "chosen" : ""}
                aria-pressed={selected === e.id}
                onClick={() => setSelected(e.id)}
              >
                {e.preview_available && (
                  <img
                    loading="lazy"
                    src={`${API}/styles/catalog/${e.id}/preview?color_mode=${colorMode}`}
                    alt={e.name + "本机验收样张"}
                  />
                )}
                <span>
                  <strong>{e.name}</strong>
                  <small>
                    {e.era.slice(0, 4)} 年代 · {e.description}
                  </small>
                </span>
                {binding?.catalog_id === e.id && (
                  <span className="tag">本项目已固定</span>
                )}
              </button>
            </li>
          ))}
        </ul>
        {!loading && !entries.length && (
          <p role="status">没有匹配的画风。可清空关键词或选择“不限年代”。</p>
        )}
      </div>
      {chosen && (
        <div className="style-choice">
          {chosen.family === "structural" && <label>色彩表现<select aria-label="色彩表现" value={colorMode} onChange={e=>setColorMode(e.target.value as "color" | "monochrome")}><option value="color">彩色</option><option value="monochrome">黑白</option></select></label>}
          <p>
            将固定：<strong>{chosen.name}</strong> · {chosen.description}
          </p>
          {chosen.preview_available && (
            <a
              className={
                "style-preview-detail" +
                (chosen.family === "structural"
                  ? " style-preview-structural"
                  : "")
              }
              href={`${API}/styles/catalog/${chosen.id}/preview?color_mode=${colorMode}`}
              target="_blank"
              rel="noreferrer"
            >
              <img
                src={`${API}/styles/catalog/${chosen.id}/preview?color_mode=${colorMode}`}
                alt={chosen.name + "画风放大预览"}
              />
              <span>
                {chosen.family === "structural"
                  ? "放大比较全身、五官和动作；确认项目人物设定后再生成画格"
                  : "查看完整预览，放大核对画内文字"}
              </span>
            </a>
          )}
          {chosen.shape_signature && (
            <p className="hint">造型特征：{chosen.shape_signature}</p>
          )}
          <details>
            <summary>查看完整画风规范</summary>
            <dl>
              {Object.entries(chosen.profile).map(([k, v]) => (
                <div key={k}>
                  <dt>
                    {(
                      {
                        name: "名称",
                        rendering: "渲染",
                        linework: "线条",
                        color_palette: "色彩",
                        lighting: "光线",
                        texture: "质感",
                        composition: "构图",
                        character_rendering: "人物",
                        background_rendering: "背景",
                        negative_constraints: "负向约束",
                      } as Record<string, string>
                    )[k] || k}
                  </dt>
                  <dd>{v}</dd>
                </div>
              ))}
            </dl>
          </details>
          <button
            type="button"
            className="primary"
            disabled={
              disabled ||
              loading ||
              saving ||
              !status ||
              (status.valid &&
                binding?.catalog_id === chosen.id &&
                binding?.library_version === libraryVersion &&
                (chosen.family !== "structural" || binding?.color_mode === colorMode))
            }
            onClick={() => apply()}
          >
            <Lock size={15} />
            {saving
              ? "正在固定…"
              : binding
                ? "更换并固定项目画风"
                : "固定本项目画风"}
          </button>
          <p className="hint">
            更换只影响后续分镜与生成，原图和人物资产保留。旧图不会自动重绘；不同画风的旧图需替换后才能按当前画风导出。
          </p>
        </div>
      )}
    </>
  );
  return (
    <section className="surface style-catalog" aria-label="项目画风选择">
      {!compact && <StyleEngineWorkbench key={project} project={project}/>}
      <div className="section-heading">
        <h2>{binding ? "项目固定画风" : "选择项目画风"}</h2>
        {binding && (
          <span className="tag">
            <Lock size={13} />
            已固定
          </span>
        )}
      </div>
      {binding && (
        <p>
          <strong>{binding.name}</strong> ·{" "}
          {binding.era === "custom"
            ? "自定义画风"
            : binding.era.slice(0, 4) + " 年代"}{" "}
          · 规范 {binding.profile_sha256.slice(0, 8)}
          {binding.family === "structural" && ` · ${binding.color_mode === "color" ? "彩色" : "黑白"}`}
        </p>
      )}
      {status?.outdated_adopted ? (
        <p className="message">
          有 {status.outdated_adopted}{" "}
          张已采用旧图不符合当前固定画风，原图保留，请逐格更换。
        </p>
      ) : null}
      {status && !status.valid && (
        <p role="alert" className="message error">
          {status.error}
        </p>
      )}
      {error && (
        <p role="alert" className="message error">
          {error}
        </p>
      )}
      {compact && binding ? (
        <details>
          <summary>按年代检索并更换画风</summary>
          {body}
        </details>
      ) : (
        body
      )}
      {binding?.family === "structural" && status?.valid && (
        <StyleDesigns
          key={project + binding.profile_sha256}
          project={project}
          styleHash={binding.profile_sha256}
          onDone={onApplied}
          disabled={disabled || saving}
        />
      )}
    </section>
  );
}
