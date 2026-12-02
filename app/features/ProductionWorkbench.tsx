"use client";
import { useCallback, useEffect, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  Check,
  FileText,
  ImagePlus,
  RefreshCw,
  Save,
} from "lucide-react";
import { API, json, request } from "../lib/api";
import OutputAcceptance from "./OutputAcceptance";
import StyleCatalog, { type StyleStatus } from "./StyleCatalog";
import {
  NativeTextFields,
  LetteringAcceptance,
  type ImageText,
  type TextReview,
} from "./NativeTextFields";

type Entity<T> = { id: string; revision: number; data: T };
type Candidate = {
  key: string;
  name: string;
  description: string;
  appearance: string;
  unknowns: string[];
  evidence: { chunk_id: string; quote: string }[];
};
type Bible = {
  summary: string;
  background: string;
  characters: Candidate[];
  scenes: { key: string; title: string; location: string; events: string[] }[];
};
type Analysis = {
  bible: Bible;
  coverage: { characters: number; covered: number; complete: boolean };
  source: { id: string; revision: number };
  chunks: { id: string; start: number; end: number; text: string }[];
};
type PanelData = {
  panel_id: string;
  page_id: string;
  scene_id: string;
  characters: string[];
  camera_shot: string;
  image_prompt: string;
  image_text?: ImageText[];
  visual_requirements?: string[];
  image_aspect?: "portrait" | "square" | "landscape";
  action: string;
  dialogue: { speaker_id: string; text: string; kind: string }[];
  reference_assets: string[];
};
type Person = Entity<{ name: string }>;
type Asset = { id: string; entity_id: string; purpose: string };
type Output = {
  id: string;
  asset_id: string;
  panel_id: string;
  panel_revision: number;
  adopted: number;
  image_text_review?: TextReview | null;
  visual_acceptance?: { decision: string; note?: string } | null;
  metadata: {
    output_sha256: string;
    palette_check?: { status: string; color_fraction?: number };
    prompt_id: string;
    inputs: {
      seed: number;
      panel?: { data: { image_text?: ImageText[] } };
      generation_contract?: { version: number };
    };
  };
};
type State = {
  style_binding?: StyleStatus;
  analysis: Entity<Analysis>[];
  page: Entity<{ title: string }>[];
  panel: Entity<PanelData>[];
  archived_panel: Entity<PanelData>[];
  workflow: Entity<{ name: string }>[];
  candidate_links: {
    analysis_id: string;
    candidate_key: string;
    character_id: string | null;
    decision: string;
  }[];
  outputs: Output[];
  dependencies: {
    entity_id: string;
    source_revision: number;
    current_source_revision: number;
    ordinal: number;
  }[];
};
type Decision = {
  key: string;
  action: "create" | "link" | "ignore";
  character_id?: string;
};
const blank: State = {
  analysis: [],
  page: [],
  panel: [],
  archived_panel: [],
  workflow: [],
  candidate_links: [],
  outputs: [],
  dependencies: [],
};

export default function ProductionWorkbench({
  project,
  onDirty,
}: {
  project: string;
  onDirty: (dirty: boolean) => void;
}) {
  const [state, setState] = useState<State>(blank),
    [stories, setStories] = useState<Entity<{ title: string; text: string }>[]>(
      [],
    ),
    [styles, setStyles] = useState<Person[]>([]),
    [people, setPeople] = useState<Person[]>([]),
    [assets, setAssets] = useState<Asset[]>([]);
  const [storyId, setStoryId] = useState(""),
    [analysisId, setAnalysisId] = useState(""),
    [pageId, setPageId] = useState(""),
    [panelId, setPanelId] = useState(""),
    [styleId, setStyleId] = useState("");
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [bypass, setBypass] = useState(false),
    [seed, setSeed] = useState(42002),
    [selectedAssets, setSelectedAssets] = useState<string[]>([]),
    [workflowId, setWorkflowId] = useState("qwen-local");
  const [decisions, setDecisions] = useState<Record<string, Decision>>({}),
    [raw, setRaw] = useState(""),
    [editing, setEditing] = useState<"analysis" | "panel" | null>(null),
    [dirty, setDirty] = useState(false),
    [count, setCount] = useState(4);
  const [sceneKey, setSceneKey] = useState("");
  const [editCurrent, setEditCurrent] = useState(true);
  const [editSource, setEditSource] = useState("");
  const [outfits, setOutfits] = useState<
    Entity<{ name: string; character_id: string }>[]
  >([]);
  const [editingRevision, setEditingRevision] = useState(0);
  useEffect(() => {
    setDecisions({});
    setSceneKey("");
  }, [analysisId]);
  const editingData: Record<string, unknown> = (() => {
    try {
      return JSON.parse(raw);
    } catch {
      return {};
    }
  })();
  function fieldEdit(key: string, value: string) {
    setRaw(JSON.stringify({ ...editingData, [key]: value }, null, 2));
    setDirty(true);
  }
  const analysis = state.analysis.find((a) => a.id === analysisId),
    panel = state.panel.find((p) => p.id === panelId);
  const panels = state.panel
    .filter((p) => !pageId || p.data.page_id === pageId)
    .sort(
      (a, b) =>
        (state.dependencies.find((d) => d.entity_id === a.id)?.ordinal || 0) -
        (state.dependencies.find((d) => d.entity_id === b.id)?.ordinal || 0),
    );
  const refresh = useCallback(async () => {
    if (!project) return;
    const [s, t, st, c, cloth] = await Promise.all([
      request(`/production/projects/${project}/state`),
      request(`/projects/${project}/entities/story`),
      request(`/projects/${project}/entities/style`),
      request(`/projects/${project}/entities/character`),
      request(`/projects/${project}/entities/outfit`),
    ]);
    setState(s);
    setStories(t);
    setStyles(st);
    setPeople(c);
    setOutfits(cloth);
    const list: Asset[][] = await Promise.all(
      [...c, ...st, ...cloth].map((e: Person) =>
        request(`/entities/${e.id}/assets`),
      ),
    );
    setAssets(list.flat().filter((a) => a.purpose !== "generated"));
    setStoryId((old) => old || t[0]?.id || "");
    setStyleId(
      (old) => s.style_binding?.binding?.style_id || old || st[0]?.id || "",
    );
    setAnalysisId((old) =>
      s.analysis.some((a: Entity<Analysis>) => a.id === old)
        ? old
        : s.analysis.at(-1)?.id || "",
    );
    setPageId((old) => old || s.page.at(-1)?.id || "");
  }, [project]);
  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : "操作失败");
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    run(refresh);
    const timer = setInterval(() => refresh().catch(() => {}), 4000);
    return () => clearInterval(timer);
  }, [refresh]);
  useEffect(() => {
    onDirty(dirty);
  }, [dirty, onDirty]);
  const outputs = state.outputs.filter((o) => o.panel_id === panelId),
    adopted = state.outputs.find((o) => o.panel_id === panelId && o.adopted);
  const editReference =
    outputs.find((o) => o.id === editSource)?.id ||
    adopted?.id ||
    outputs[0]?.id;
  const allowedAssets = assets.filter(
    (a) =>
      !panel ||
      panel.data.characters.includes(a.entity_id) ||
      outfits.some(
        (o) =>
          o.id === a.entity_id &&
          panel.data.characters.includes(o.data.character_id),
      ) ||
      a.entity_id === styleId,
  );
  function leaveEditor() {
    if (dirty && !window.confirm("放弃未保存的生产文档修改？")) return false;
    setDirty(false);
    setEditing(null);
    return true;
  }
  async function approve(id: string, revision: number) {
    await request(
      `/production/documents/${id}/approve?expected_revision=${revision}&skipped=false`,
      json({}),
    );
    setNotice("当前修订已确认");
  }
  async function generate() {
    if (!panel) return;
    await request(
      `/production/panels/${panel.id}/generate`,
      json({
        expected_revision: panel.revision,
        style_id: styleId,
        asset_ids: selectedAssets,
        edit_output_id:
          editCurrent && panel.data.image_text?.length && editReference
            ? editReference
            : null,
        seed,
        workflow_id: workflowId,
        bypass,
      }),
    );
    setNotice("当前画格已排队；旧版和其他画格保持不变。");
  }
  if (!project)
    return (
      <section className="empty">
        <h2>先选择一个项目</h2>
        <p>生产结果会关联到项目中的故事与人物资产。</p>
      </section>
    );
  return (
    <div className="production">
      {error && (
        <div className="message error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="message success" role="status">
          {notice}
        </div>
      )}
      <StyleCatalog
        project={project}
        compact
        disabled={dirty || busy}
        onApplied={refresh}
      />
      <section className="production-controls surface">
        <div className="section-heading">
          <h2>故事 → 人物 → 分镜 → 画格</h2>
          <button disabled={busy} onClick={() => run(refresh)}>
            <RefreshCw size={15} />
            刷新状态
          </button>
        </div>
        <div className="fields">
          <label>
            源故事
            <select
              aria-label="源故事"
              value={storyId}
              onChange={(e) => setStoryId(e.target.value)}
            >
              <option value="">选择故事</option>
              {stories.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.data.title} · 修订 {s.revision}
                </option>
              ))}
            </select>
          </label>
          <label>
            本页画风
            <select
              aria-label="本页画风"
              disabled={!!state.style_binding?.binding}
              value={styleId}
              onChange={(e) => setStyleId(e.target.value)}
            >
              <option value="">选择画风</option>
              {styles.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.data.name} · 修订 {s.revision}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="actions production-actions">
          <button
            className="primary"
            disabled={busy || !storyId}
            onClick={() =>
              run(async () => {
                const story = stories.find((s) => s.id === storyId)!;
                await request(
                  `/production/projects/${project}/analyze`,
                  json({
                    story_id: storyId,
                    expected_revision: story.revision,
                    bypass,
                  }),
                );
                setNotice("全文解析已排队，分块进度见下方任务记录。");
              })
            }
          >
            <FileText size={16} />
            解析完整故事
          </button>
          <label className="inline-check">
            <input
              type="checkbox"
              checked={bypass}
              onChange={(e) => setBypass(e.target.checked)}
            />
            本次明确跳过阶段确认
          </label>
        </div>
        <p className="hint">
          先在故事与画风编辑器确认当前修订；跳过仍保留记录及结构校验。单次支持 7
          万字，不静默截断。文本与图像重任务串行执行。
        </p>
      </section>
      <section className="surface production-section">
        <div className="section-heading">
          <h2>Story Bible 与人物候选</h2>
          <select
            aria-label="选择解析版本"
            value={analysisId}
            onChange={(e) => {
              if (leaveEditor()) setAnalysisId(e.target.value);
            }}
          >
            <option value="">等待故事解析</option>
            {state.analysis.map((a, i) => (
              <option key={a.id} value={a.id}>
                解析 {i + 1} · 修订 {a.revision}
              </option>
            ))}
          </select>
        </div>
        {!analysis ? (
          <p className="hint">解析任务完成后在这里检查故事结构和原文证据。</p>
        ) : (
          <>
            <div className="actions">
              <span className="tag">
                已覆盖 {analysis.data.coverage.covered} /{" "}
                {analysis.data.coverage.characters} 字
              </span>
              <span className="tag">
                {state.dependencies.find(
                  (d) =>
                    d.entity_id === analysis.id &&
                    d.source_revision !== d.current_source_revision,
                )
                  ? "源故事已更新 · 待复核"
                  : "源故事修订 " + analysis.data.source.revision}
              </span>
              <button
                disabled={busy || dirty}
                onClick={() =>
                  run(() => approve(analysis.id, analysis.revision))
                }
              >
                <Check size={15} />
                确认故事结构
              </button>
              <button
                onClick={() => {
                  if (leaveEditor()) {
                    setRaw(JSON.stringify(analysis.data.bible, null, 2));
                    setEditing("analysis");
                    setEditingRevision(analysis.revision);
                  }
                }}
              >
                编辑结构 JSON
              </button>
            </div>
            <p>{analysis.data.bible.summary}</p>
            <details>
              <summary>场景与原文块</summary>
              {analysis.data.bible.scenes.map((s) => (
                <div key={s.key} className="scene-note">
                  <strong>
                    {s.title} / {s.location}
                  </strong>
                  <p>{s.events.join(" → ")}</p>
                </div>
              ))}
              {analysis.data.chunks.map((c) => (
                <details key={c.id}>
                  <summary>
                    {c.id} · 字符 {c.start}—{c.end}
                  </summary>
                  <p className="source-text">{c.text}</p>
                </details>
              ))}
            </details>
            <div className="candidate-list">
              {analysis.data.bible.characters.map((c) => {
                const applied = state.candidate_links.find(
                  (l) =>
                    l.analysis_id === analysis.id && l.candidate_key === c.key,
                );
                const decision = decisions[c.key] || {
                  key: c.key,
                  action: "create",
                };
                return (
                  <article key={c.key} className="candidate">
                    <div>
                      <strong>{c.name}</strong>
                      <p>{c.description}</p>
                      <small>
                        外观原文信息：{c.appearance || "未说明"}；待设计：
                        {c.unknowns.join("、") || "无"}
                      </small>
                      <blockquote>
                        {c.evidence.map((e) => e.quote).join(" / ")}
                      </blockquote>
                    </div>
                    <div>
                      {applied ? (
                        <span className="state online">
                          已处理：{applied.decision}
                        </span>
                      ) : (
                        <>
                          <select
                            aria-label={c.name + "候选处理"}
                            value={decision.action}
                            onChange={(e) =>
                              setDecisions({
                                ...decisions,
                                [c.key]: {
                                  ...decision,
                                  action: e.target.value as Decision["action"],
                                },
                              })
                            }
                          >
                            <option value="create">新建人物</option>
                            <option value="link">关联既有人物</option>
                            <option value="ignore">忽略</option>
                          </select>
                          {decision.action === "link" && (
                            <select
                              aria-label={c.name + "关联人物"}
                              value={decision.character_id || ""}
                              onChange={(e) =>
                                setDecisions({
                                  ...decisions,
                                  [c.key]: {
                                    ...decision,
                                    character_id: e.target.value,
                                  },
                                })
                              }
                            >
                              <option value="">选择人物</option>
                              {people.map((p) => (
                                <option key={p.id} value={p.id}>
                                  {p.data.name}
                                </option>
                              ))}
                            </select>
                          )}
                        </>
                      )}
                    </div>
                  </article>
                );
              })}
            </div>
            <div className="actions">
              <button
                disabled={busy || dirty}
                onClick={() =>
                  run(async () => {
                    await request(
                      `/production/analyses/${analysis.id}/characters`,
                      json({
                        expected_revision: analysis.revision,
                        decisions: analysis.data.bible.characters.map(
                          (c) =>
                            decisions[c.key] || {
                              key: c.key,
                              action: "create",
                            },
                        ),
                      }),
                    );
                    await refresh();
                    setNotice("候选处理已保存；已有记录不会重复创建人物。");
                  })
                }
              >
                应用人物选择
              </button>
              <label>
                选定场景
                <select
                  value={sceneKey}
                  onChange={(e) => setSceneKey(e.target.value)}
                >
                  <option value="">全部场景（短故事）</option>
                  {analysis.data.bible.scenes.map((s) => (
                    <option key={s.key} value={s.key}>
                      {s.title}
                    </option>
                  ))}
                </select>
              </label>
              <label className="compact-number">
                本页格数
                <input
                  type="number"
                  min={1}
                  max={16}
                  value={count}
                  onChange={(e) => setCount(Number(e.target.value))}
                />
              </label>
              <button
                className="primary"
                disabled={busy || dirty || !styleId}
                onClick={() =>
                  run(async () => {
                    await request(
                      `/production/projects/${project}/storyboard`,
                      json({
                        analysis_id: analysis.id,
                        expected_revision: analysis.revision,
                        style_id: styleId,
                        panels: count,
                        scene_keys: sceneKey ? [sceneKey] : [],
                        bypass,
                      }),
                    );
                    setNotice("分镜已排队，请在任务完成后选择漫画页。");
                  })
                }
              >
                规划一页分镜
              </button>
            </div>
          </>
        )}
      </section>
      <section className="production-section">
        <div className="section-heading">
          <h2>分镜与单格生成</h2>
          <select
            aria-label="选择漫画页"
            value={pageId}
            onChange={(e) => {
              if (leaveEditor()) {
                setPageId(e.target.value);
                setPanelId("");
              }
            }}
          >
            <option value="">等待分镜生成</option>
            {state.page.map((p, i) => (
              <option key={p.id} value={p.id}>
                {i + 1}. {p.data.title} ·{" "}
                {state.panel.filter((v) => v.data.page_id === p.id).length} 格
              </option>
            ))}
          </select>
        </div>
        <div className="panel-grid">
          {panels.map((p, index) => {
            const image = state.outputs.find(
              (o) => o.panel_id === p.id && o.adopted,
            );
            return (
              <button
                key={p.id}
                className={
                  "panel-thumbnail " + (panelId === p.id ? "selected" : "")
                }
                onClick={() => {
                  if (leaveEditor()) {
                    setPanelId(p.id);
                    setSelectedAssets([]);
                    setEditSource("");
                  }
                }}
              >
                {image ? (
                  <img
                    src={API + "/assets/" + image.asset_id}
                    alt={"第 " + (index + 1) + " 格已生成画面"}
                  />
                ) : (
                  <div className="panel-placeholder">
                    <ImagePlus size={30} />
                    <span>尚未生成</span>
                  </div>
                )}
                <strong>
                  第 {index + 1} 格 · {p.data.camera_shot}
                </strong>
                <span>{p.data.action}</span>
              </button>
            );
          })}
        </div>
        {panel && (
          <article className="surface panel-inspector">
            <div className="section-heading">
              <h3>当前画格 · 修订 {panel.revision}</h3>
              {adopted && adopted.panel_revision !== panel.revision && (
                <span className="tag">采用画面来自旧修订 · 待复核</span>
              )}
              <div className="actions">
                <button
                  disabled={busy || dirty}
                  onClick={() => run(() => approve(panel.id, panel.revision))}
                >
                  确认分镜
                </button>
                <button
                  onClick={() => {
                    if (leaveEditor()) {
                      setRaw(JSON.stringify(panel.data, null, 2));
                      setEditing("panel");
                      setEditingRevision(panel.revision);
                    }
                  }}
                >
                  编辑画格 JSON
                </button>
                <button
                  disabled={busy || dirty}
                  onClick={() =>
                    run(async () => {
                      await request(
                        `/production/panels/${panel.id}/duplicate?expected_revision=${panel.revision}`,
                        json({}),
                      );
                      await refresh();
                      setNotice("已新增一格副本，请修改后确认。");
                    })
                  }
                >
                  复制新增一格
                </button>
                <button
                  disabled={busy || dirty}
                  onClick={() => {
                    if (
                      window.confirm("移除此画格？原图与历史会保留，可恢复。")
                    )
                      run(async () => {
                        await request(
                          `/production/panels/${panel.id}/visibility?archived=true&expected_revision=${panel.revision}`,
                          json({}),
                        );
                        setPanelId("");
                        await refresh();
                      });
                  }}
                >
                  移除画格
                </button>
                <button
                  disabled={busy || dirty}
                  onClick={() =>
                    run(async () => {
                      await request(
                        `/production/panels/${panel.id}/move?direction=-1`,
                        json({}),
                      );
                      await refresh();
                    })
                  }
                  aria-label="画格前移"
                >
                  <ArrowUp size={15} />
                </button>
                <button
                  disabled={busy || dirty}
                  onClick={() =>
                    run(async () => {
                      await request(
                        `/production/panels/${panel.id}/move?direction=1`,
                        json({}),
                      );
                      await refresh();
                    })
                  }
                  aria-label="画格后移"
                >
                  <ArrowDown size={15} />
                </button>
              </div>
            </div>
            <p>{panel.data.action}</p>
            <p className="hint">
              对白：{panel.data.dialogue.map((d) => d.text).join(" / ") || "无"}
              （对白独立保存，可在页面排版编辑）
            </p>
            <p className="hint">
              画内指定文字：
              {panel.data.image_text
                ?.map((v) => `「${v.text}」· ${v.placement}`)
                .join("；") || "无"}
              。在“编辑画格 JSON”中设置指定文字，仅生成当前格并人工验收。
            </p>
            {!!panel.data.visual_requirements?.length && (
              <p className="hint">
                画面硬约束：{panel.data.visual_requirements.join("；")}
                。可在编辑画格 JSON 中修改。
              </p>
            )}
            <details>
              <summary>查看图像提示词</summary>
              <p className="source-text">{panel.data.image_prompt}</p>
            </details>
            {!!panel.data.image_text?.length && outputs.length > 0 && (
              <label className="check">
                <input
                  type="checkbox"
                  checked={editCurrent}
                  onChange={(e) => setEditCurrent(e.target.checked)}
                />
                参考已有版本修改文字（仍需核对其他区域）
              </label>
            )}
            {!!panel.data.image_text?.length &&
              editCurrent &&
              outputs.length > 0 && (
                <label>
                  文字修改参考版本
                  <select
                    aria-label="文字修改参考版本"
                    value={editReference || ""}
                    onChange={(e) => setEditSource(e.target.value)}
                  >
                    {outputs.map((o, i) => (
                      <option key={o.id} value={o.id}>
                        版本 {outputs.length - i} ·{" "}
                        {o.adopted ? "当前采用" : "候选，仍需验收"}
                      </option>
                    ))}
                  </select>
                </label>
              )}
            <h3>独立参考条件</h3>
            {state.style_binding?.binding?.family === "structural" && (
              <p className="hint">
                本项目使用造型画风。请先在上方画风选择区确认各角色设定；生成时优先读取该画风已确认的人物参考，旧全身参考保留，不直接套滤镜。修改人物或服装后需重建设定。
              </p>
            )}
            <p className="hint">
              选择 1—4
              张人物或本页画风参考。身份、服装与画风在资料中分开保存；此工作流使用统一参考通道，尚无独立权重或姿态控制。人物参考需先在人物资产库上传。
            </p>
            <div className="reference-picker">
              {allowedAssets.map((a) => (
                <label key={a.id}>
                  <input
                    type="checkbox"
                    checked={selectedAssets.includes(a.id)}
                    onChange={(e) =>
                      setSelectedAssets(
                        e.target.checked
                          ? [...selectedAssets, a.id]
                          : selectedAssets.filter((x) => x !== a.id),
                      )
                    }
                  />
                  <img src={API + "/assets/" + a.id} alt="可选参考图" />
                  <span>
                    {people.find((p) => p.id === a.entity_id)?.data.name ||
                      "画风参考"}
                  </span>
                </label>
              ))}
            </div>
            <div className="fields">
              <label>
                工作流
                <select
                  aria-label="工作流"
                  value={workflowId}
                  onChange={(e) => setWorkflowId(e.target.value)}
                >
                  <option value="qwen-local">Qwen 本地参考图（已验证）</option>
                  <option value="minimax-local">
                    MiniMax 本地图像（短文字已验证）
                  </option>
                  {state.workflow.map((w) => (
                    <option value={w.id} key={w.id}>
                      {w.data.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Seed
                <input
                  type="number"
                  min={0}
                  max={Number.MAX_SAFE_INTEGER}
                  value={seed}
                  onChange={(e) => setSeed(Number(e.target.value))}
                />
              </label>
            </div>
            <div className="actions production-actions">
              <button
                className="primary"
                disabled={
                  busy ||
                  dirty ||
                  (selectedAssets.length < 1 &&
                    !(
                      editCurrent &&
                      panel.data.image_text?.length &&
                      editReference
                    )) ||
                  selectedAssets.length +
                    (editCurrent &&
                    panel.data.image_text?.length &&
                    editReference
                      ? 1
                      : 0) >
                    4 ||
                  !styleId
                }
                onClick={() => run(generate)}
              >
                <ImagePlus size={16} />
                {adopted ? "仅重绘当前格" : "生成当前格"}
              </button>
              <span className="hint">
                运行任务取消后不再采用结果；不会全局中断其他 ComfyUI 会话。
              </span>
            </div>
            {outputs.length > 0 && (
              <div className="output-versions">
                <h3>独立画格版本</h3>
                {outputs.map((o, i) => (
                  <div key={o.id}>
                    <a
                      target="_blank"
                      rel="noreferrer"
                      href={API + "/assets/" + o.asset_id}
                    >
                      <img
                        src={API + "/assets/" + o.asset_id}
                        alt={"画格版本 " + (outputs.length - i)}
                      />
                    </a>
                    {o.metadata.inputs.generation_contract?.version === 2 && (
                      <OutputAcceptance
                        id={o.id}
                        sha={o.metadata.output_sha256}
                        previousNote={o.visual_acceptance?.note}
                        accepted={o.visual_acceptance?.decision === "accept"}
                        disabled={busy}
                        onDone={refresh}
                      />
                    )}
                    <span>
                      版本 {outputs.length - i} · 源修订 {o.panel_revision} ·
                      Seed {o.metadata.inputs.seed}
                    </span>
                    <button
                      disabled={
                        busy ||
                        !!o.adopted ||
                        (o.metadata.inputs.generation_contract?.version === 2 &&
                          o.visual_acceptance?.decision !== "accept") ||
                        o.metadata.palette_check?.status === "fail" ||
                        (!!o.metadata.inputs.panel?.data.image_text?.length &&
                          o.image_text_review?.decision !== "accept")
                      }
                      onClick={() =>
                        run(async () => {
                          await request(
                            `/production/outputs/${o.id}/adopt`,
                            json({}),
                          );
                          await refresh();
                        })
                      }
                    >
                      {o.adopted ? "当前采用" : "采用此版"}
                    </button>
                    {o.metadata.palette_check &&
                      o.metadata.palette_check.status !== "unknown" && (
                        <p className="palette-check">
                          黑白色彩检查：
                          {o.metadata.palette_check.status === "pass"
                            ? "通过"
                            : "未通过，有颜色泄漏"}
                          。仅检查颜色，整体画风仍需人工核对。
                        </p>
                      )}
                    {!!o.metadata.inputs.panel?.data.image_text?.length && (
                      <LetteringAcceptance
                        outputId={o.id}
                        spec={o.metadata.inputs.panel.data.image_text}
                        review={o.image_text_review}
                        busy={busy}
                        onDone={refresh}
                      />
                    )}
                    <details>
                      <summary>参数记录</summary>
                      <pre>{JSON.stringify(o.metadata, null, 2)}</pre>
                    </details>
                  </div>
                ))}
              </div>
            )}
          </article>
        )}
      </section>
      {state.archived_panel?.length > 0 && (
        <details className="surface">
          <summary>已移除画格 · 可恢复</summary>
          {state.archived_panel.map((p) => (
            <div className="actions" key={p.id}>
              <span>{p.data.action}</span>
              <button
                disabled={busy}
                onClick={() =>
                  run(async () => {
                    await request(
                      `/production/panels/${p.id}/visibility?archived=false&expected_revision=${p.revision}`,
                      json({}),
                    );
                    await refresh();
                  })
                }
              >
                恢复画格
              </button>
            </div>
          ))}
        </details>
      )}
      {editing && (
        <section className="surface json-editor">
          <h3>
            {editing === "analysis" ? "编辑 Story Bible" : "编辑 Panel"} ·
            结构与引用会再次校验
          </h3>
          {editing === "panel" && (
            <div className="fields">
              <label>
                景别
                <select
                  value={String(editingData.camera_shot || "medium")}
                  onChange={(e) => fieldEdit("camera_shot", e.target.value)}
                >
                  <option value="wide">远景</option>
                  <option value="medium">中景</option>
                  <option value="close_up">近景</option>
                  <option value="detail">细节特写</option>
                </select>
              </label>
              {[
                ["action", "画格动作"],
                ["composition", "画格构图"],
                ["continuity", "空间连续性"],
                ["image_prompt", "画面提示词"],
              ].map(([key, label]) => (
                <label key={key}>
                  {label}
                  <textarea
                    aria-label={label}
                    rows={3}
                    value={String(editingData[key] || "")}
                    onChange={(e) => fieldEdit(key, e.target.value)}
                  />
                </label>
              ))}
            </div>
          )}
          {editing === "panel" && (
            <NativeTextFields
              value={(editingData.image_text as ImageText[]) || []}
              change={(v) => {
                setRaw(
                  JSON.stringify({ ...editingData, image_text: v }, null, 2),
                );
                setDirty(true);
              }}
            />
          )}
          <label>
            文档 JSON
            <textarea
              aria-label="文档 JSON"
              rows={24}
              value={raw}
              onChange={(e) => {
                setRaw(e.target.value);
                setDirty(true);
              }}
            />
          </label>
          <div className="actions">
            <button
              className="primary"
              disabled={busy || !dirty}
              onClick={() =>
                run(async () => {
                  const item = editing === "analysis" ? analysis : panel;
                  if (!item) return;
                  await request(
                    `/production/documents/${item.id}`,
                    json(
                      {
                        expected_revision: editingRevision,
                        data: JSON.parse(raw),
                      },
                      "PUT",
                    ),
                  );
                  setDirty(false);
                  setEditing(null);
                  await refresh();
                  setNotice("已保存为新修订；需要重新确认。");
                })
              }
            >
              <Save size={15} />
              校验并保存新修订
            </button>
            <button onClick={leaveEditor}>关闭编辑</button>
          </div>
        </section>
      )}
      <details className="surface workflow-import">
        <summary>导入经过审查的 API 工作流</summary>
        <p className="hint">
          支持已审查的 Qwen / MiniMax
          本地图像节点；不接受付费、网络调用节点或前端 UI JSON。文件应包含
          name、graph、mapping（encoder/reference/noise/save）。
        </p>
        <label>
          选择工作流包 JSON
          <input
            type="file"
            accept=".json"
            disabled={busy}
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f)
                run(async () => {
                  if (f.size > 1024 * 1024)
                    throw new Error("工作流文件超过 1MB");
                  await request(
                    `/production/projects/${project}/workflows`,
                    json(JSON.parse(await f.text())),
                  );
                  await refresh();
                  setNotice("工作流预检通过并已保存。");
                });
              e.target.value = "";
            }}
          />
        </label>
      </details>
    </div>
  );
}
