"use client";
import { useState, useEffect, useCallback } from "react";
import { request, json } from "../lib/api";
type Entity = {
  id: string;
  revision: number;
  data: {
    title?: string;
    name?: string;
    page_id?: string;
    characters?: string[];
  };
};
type Ref = {
  id: string;
  entity_id: string;
  kind: string;
  profile?: { role: string; confirmed: boolean };
  entity_revision: number;
  owner_revision: number;
  owner_data: { character_id?: string };
};
type Job = {
  id: string;
  kind: string;
  status: string;
  error: string | null;
  lane: string;
  priority: number;
  attempts: number;
  retries: number;
  batch_id: string | null;
  external_id: string | null;
};
type Batch = {
  id: string;
  state: string;
  result_state: string;
  data: { request: { name: string } };
  completed: number;
  total: number;
};
type Run = {
  id: string;
  revision: number;
  data: {
    title: string;
    stage: string;
    paused: boolean;
    page_id?: string;
    style_id: string;
  };
};
type Resource = {
  policy: {
    gpu_index: number;
    min_free_mib: number;
    wait_timeout_seconds: number;
    max_retries: number;
  };
  telemetry: {
    gpus:
      | {
          index: number;
          total_mib: number;
          free_mib: number;
          used_mib: number;
        }[]
      | { error: string };
    comfy_online: boolean;
    ollama_online: boolean;
    queue_running: unknown[];
    queue_pending: unknown[];
    loaded_models: { name: string; size_vram: number }[];
  };
};
type Quality = {
  technical_score: number;
  rhythm_warnings: string[];
  layout_checks: {
    id: string;
    revision: number;
    errors: { message: string }[];
    warnings: { message: string }[];
  }[];
  panels: {
    panel_id: string;
    technical_score: number;
    checks: { name: string; weight: number; passed: boolean; reason: string }[];
    visual: {
      aesthetic_score: null;
      stale: boolean;
      measured_coverage_percent: number;
      issues: { category: string; status: string; observed: string }[];
      unknown_categories: string[];
    };
  }[];
};
const states: Record<string, string> = {
  queued: "排队",
  running: "执行中",
  waiting_resource: "等待资源",
  waiting_dependencies: "等待上游",
  paused: "已暂停",
  succeeded: "完成",
  failed: "失败",
  interrupted: "已中断",
  cancelled: "已取消",
  reconcile_required: "提交待核对",
};
const stages: Record<string, string> = {
  story_ready: "故事确认",
  analyzing: "故事解析中",
  cast_review: "人物与画风确认",
  storyboarding: "分镜规划中",
  panels_review: "分镜确认",
  generating: "画格批量生成中",
  outputs_review: "图片采用确认",
  reviewing: "视觉审核中",
  quality_review: "质量确认",
  layout_review: "页面编辑确认",
  exporting: "导出中",
  complete: "生产完成",
  dispatching: "派发待恢复",
};
export default function AutomationWorkbench({ project }: { project: string }) {
  const [jobs, setJobs] = useState<Job[]>([]),
    [batches, setBatches] = useState<Batch[]>([]),
    [runs, setRuns] = useState<Run[]>([]),
    [resource, setResource] = useState<Resource | null>(null);
  const [pages, setPages] = useState<Entity[]>([]),
    [stories, setStories] = useState<Entity[]>([]),
    [styles, setStyles] = useState<Entity[]>([]),
    [panels, setPanels] = useState<Entity[]>([]),
    [refs, setRefs] = useState<Ref[]>([]),
    [docs, setDocs] = useState<Entity[]>([]);
  const [page, setPage] = useState(""),
    [style, setStyle] = useState(""),
    [source, setSource] = useState(""),
    [seed, setSeed] = useState(52001),
    [chosen, setChosen] = useState<string[] | null>(null),
    [bindings, setBindings] = useState<Record<string, string[]>>({}),
    [serial, setSerial] = useState(true);
  const [panelCount, setPanelCount] = useState(4);
  const [quality, setQuality] = useState<Quality | null>(null),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false),
    [attempts, setAttempts] = useState<
      {
        number: number;
        status: string;
        error_class: string;
        external_id: string;
        input_sha256: string;
      }[]
    >([]),
    [attemptJob, setAttemptJob] = useState("");
  const [acceptOutputs, setAcceptOutputs] = useState(false),
    [skipReview, setSkipReview] = useState(false),
    [acceptQuality, setAcceptQuality] = useState(false),
    [composition, setComposition] = useState("");
  const [jobFilter, setJobFilter] = useState("active"),
    [visibleJobs, setVisibleJobs] = useState(20);
  const filteredJobs = jobs.filter(
    (j) =>
      jobFilter === "all" || !["succeeded", "cancelled"].includes(j.status),
  );
  const [fixedStyle, setFixedStyle] = useState("");
  const refresh = useCallback(async () => {
    if (!project) return;
    const [j, b, r, g, s, refs, stories, styles, layout] = await Promise.all([
      request(`/scheduler/projects/${project}/jobs`),
      request(`/scheduler/projects/${project}/batches`),
      request(`/agents/projects/${project}/runs`),
      request("/scheduler/resources"),
      request(`/production/projects/${project}/state`),
      request(`/consistency/projects/${project}/references`),
      request(`/projects/${project}/entities/story`),
      request(`/projects/${project}/entities/style`),
      request(`/layout/projects/${project}/pages`),
    ]);
    setJobs(j);
    setBatches(b);
    setRuns(r);
    setResource(g);
    setPages(s.page);
    setPanels(s.panel);
    setRefs(refs);
    setStories(stories);
    setStyles(styles);
    setDocs(layout.compositions);
    setPage((v) => v || s.page[0]?.id || "");
    setFixedStyle(s.style_binding?.binding?.style_id || "");
    setStyle(
      (v) => s.style_binding?.binding?.style_id || v || styles[0]?.id || "",
    );
    setSource(
      (v) =>
        v ||
        (s.page[0]
          ? `page:${s.page[0].id}`
          : stories[0]
            ? `story:${stories[0].id}`
            : ""),
    );
  }, [project]);
  useEffect(() => {
    let live = true;
    const load = () =>
      refresh().catch((e) => {
        if (live) setError(e.message);
      });
    load();
    const timer = setInterval(load, 4000);
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [refresh]);
  const act = async (f: () => Promise<void>) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await f();
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "操作失败");
    } finally {
      setBusy(false);
    }
  };
  const batchBody = (pageId = page) => {
    const all = panels.filter((v) => v.data.page_id === pageId);
    const selected =
      chosen !== null ? all.filter((v) => chosen.includes(v.id)) : all;
    return {
      name: "页面画格批次",
      request_key: crypto.randomUUID(),
      items: selected.map((v, i) => {
        const selectedRefs = (bindings[v.id] || []).map((id) =>
          refs.find((a) => a.id === id)!,
        );
        const explicit =
          selectedRefs.length > 0 &&
          selectedRefs.every((a) => a.profile?.confirmed);
        const references = explicit
          ? {
              reference_bindings: selectedRefs.map((a) => ({
                asset_id: a.id,
                source_revision: a.owner_revision,
                role: a.profile!.role,
                ...(a.kind === "character"
                  ? { character_id: a.entity_id }
                  : a.kind === "style"
                    ? { style_id: a.entity_id }
                    : {
                        outfit_id: a.entity_id,
                        character_id: a.owner_data.character_id,
                      }),
              })),
            }
          : { asset_ids: bindings[v.id] || [] };
        return {
          panel_id: v.id,
          depends_on: serial && i ? [selected[i - 1].id] : [],
          request: {
            expected_revision: v.revision,
            style_id: style,
            ...references,
            seed: seed + i,
            workflow_id: "qwen-local",
            bypass: false,
          },
        };
      }),
    };
  };
  const list = panels.filter((v) => v.data.page_id === page);
  if (!project)
    return (
      <section className="surface">
        <h2>先选择项目</h2>
        <p>调度器会保存各任务的输入、执行记录和恢复点。</p>
      </section>
    );
  return (
    <div className="automation-workbench">
      {error && (
        <p className="message error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="message success" role="status">
          {notice}
        </p>
      )}
      <section className="surface">
        <div className="section-heading">
          <h2>本地资源与队列</h2>
          <button disabled={busy} onClick={() => act(refresh)}>
            刷新
          </button>
        </div>
        <p>
          GPU 同时执行 1 项 · CPU 导出同时执行 1 项 · 自动重绘关闭 ·
          批次结果由你选择采用
        </p>
        {resource && (
          <>
            <p>
              ComfyUI {resource.telemetry.comfy_online ? "在线" : "离线"} ·
              Ollama {resource.telemetry.ollama_online ? "在线" : "离线"} ·
              共享图像队列{" "}
              {resource.telemetry.queue_running.length +
                resource.telemetry.queue_pending.length}{" "}
              项
            </p>
            {Array.isArray(resource.telemetry.gpus) ? (
              resource.telemetry.gpus.map((g) => (
                <p key={g.index}>
                  GPU {g.index}：空闲 {g.free_mib} / {g.total_mib} MiB
                </p>
              ))
            ) : (
              <p role="status">
                显存遥测不可用：{resource.telemetry.gpus.error}
              </p>
            )}
            <p className="hint">
              启动门槛 {resource.policy.min_free_mib} MiB；等待{" "}
              {resource.policy.wait_timeout_seconds}{" "}
              秒后暂停。仅安全的连接错误自动重试，最多{" "}
              {resource.policy.max_retries}{" "}
              次。显存不足需要处理后手动恢复。本工作台的 Ollama
              请求结束后释放所用模型。
            </p>
            <details>
              <summary>调整资源策略</summary>
              <form
                className="automation-policy"
                onSubmit={(e) => {
                  e.preventDefault();
                  const f = new FormData(e.currentTarget);
                  act(async () => {
                    await request(
                      "/scheduler/resources/policy",
                      json(
                        {
                          gpu_index: Number(f.get("gpu")),
                          min_free_mib: Number(f.get("free")),
                          wait_timeout_seconds: Number(f.get("wait")),
                          max_retries: Number(f.get("retry")),
                        },
                        "PUT",
                      ),
                    );
                    setNotice("资源策略已保存");
                  });
                }}
                key={JSON.stringify(resource.policy)}
              >
                <label>
                  GPU 编号
                  <input
                    name="gpu"
                    type="number"
                    min={0}
                    max={15}
                    defaultValue={resource.policy.gpu_index}
                  />
                </label>
                <label>
                  空闲显存门槛 MiB
                  <input
                    name="free"
                    type="number"
                    min={128}
                    max={131072}
                    defaultValue={resource.policy.min_free_mib}
                  />
                </label>
                <label>
                  等待秒数
                  <input
                    name="wait"
                    type="number"
                    min={10}
                    max={3600}
                    defaultValue={resource.policy.wait_timeout_seconds}
                  />
                </label>
                <label>
                  安全重试次数
                  <input
                    name="retry"
                    type="number"
                    min={0}
                    max={2}
                    defaultValue={resource.policy.max_retries}
                  />
                </label>
                <button disabled={busy}>保存策略</button>
              </form>
            </details>
          </>
        )}
      </section>
      <section className="surface">
        <h2>批量生成设置</h2>
        <div className="automation-policy">
          <label>
            漫画页
            <select
              value={page}
              onChange={(e) => {
                setPage(e.target.value);
                setChosen(null);
                setQuality(null);
              }}
            >
              <option value="">选择页面</option>
              {pages.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.data.title || v.id.slice(0, 8)}
                </option>
              ))}
            </select>
          </label>
          <label>
            画风
            <select
              value={style}
              disabled={!!fixedStyle}
              onChange={(e) => setStyle(e.target.value)}
            >
              {styles.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.data.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            起始 Seed
            <input
              type="number"
              min={0}
              max={9007199254740900}
              value={seed}
              onChange={(e) => setSeed(Number(e.target.value))}
            />
          </label>
        </div>
        <p className="hint">
          逐格选择已有参考图。请先在漫画生产中确认当前分镜和画风；在参考与审核中管理更详细的多图用途绑定。批次冻结当前参数，编辑分镜不会改变已排队任务。
        </p>
        {list.map((v, i) => (
          <fieldset key={v.id} className="automation-panel">
            <legend>画格 {i + 1}</legend>
            <label className="checkbox">
              <input
                type="checkbox"
                checked={chosen === null || chosen.includes(v.id)}
                onChange={(e) =>
                  setChosen((old) => {
                    const previous = old === null ? list.map((v) => v.id) : old;
                    return e.target.checked
                      ? [...new Set([...previous, v.id])]
                      : previous.filter((id) => id !== v.id);
                  })
                }
              />
              加入批次 · 修订 {v.revision}
            </label>
            <label>
              参考图（Ctrl 可多选，最多4张）
              <select
                multiple
                aria-label={`画格 ${i + 1} 参考图`}
                value={bindings[v.id] || []}
                onChange={(e) =>
                  setBindings((old) => ({
                    ...old,
                    [v.id]: Array.from(e.target.selectedOptions)
                      .map((o) => o.value)
                      .slice(0, 4),
                  }))
                }
              >
                {refs
                  .filter(
                    (a) =>
                      (a.kind === "character" &&
                        v.data.characters?.includes(a.entity_id)) ||
                      a.kind === "outfit" ||
                      (a.kind === "style" && a.entity_id === style),
                  )
                  .map((a) => (
                    <option value={a.id} key={a.id}>
                      {a.owner_data?.character_id ? "服装" : a.kind} ·{" "}
                      {a.profile?.role || "用途待确认"} · {a.id.slice(0, 8)}
                    </option>
                  ))}
              </select>
            </label>
          </fieldset>
        ))}
        <label className="checkbox">
          <input
            type="checkbox"
            checked={serial}
            onChange={(e) => setSerial(e.target.checked)}
          />
          前一格完成后再执行下一格（失败时保留后续项）
        </label>
        <button
          disabled={busy || !list.length}
          onClick={() =>
            act(async () => {
              const b = await request(
                `/scheduler/projects/${project}/batches`,
                json(batchBody()),
              );
              setNotice(`批次已保存，共 ${b.total} 格`);
            })
          }
        >
          提交所选画格批次
        </button>
        {batches.map((b) => (
          <div key={b.id} className="automation-row">
            <strong>{b.data.request.name}</strong>
            <span>
              {b.completed}/{b.total} ·{" "}
              {b.result_state === "succeeded"
                ? "全部完成"
                : b.state === "paused"
                  ? "已暂停"
                  : "待完成"}
            </span>
            <button
              disabled={busy}
              onClick={() =>
                act(async () => {
                  await request(
                    `/scheduler/batches/${b.id}/${b.state === "paused" ? "resume" : "pause"}`,
                    json({}),
                  );
                })
              }
            >
              {b.state === "paused" ? "恢复" : "暂停后续项"}
            </button>
            <button
              disabled={busy}
              onClick={() =>
                act(async () => {
                  await request(`/scheduler/batches/${b.id}/cancel`, json({}));
                })
              }
            >
              取消未执行项
            </button>
          </div>
        ))}
      </section>
      <section className="surface">
        <h2>Agent 生产运行</h2>
        <p>
          每个确认点保留人工编辑入口。请在故事、人物、生产、审核与页面排版中完成对应编辑，再继续这里的运行。
        </p>
        <label>
          起点
          <select value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="">选择起点</option>
            {stories.map((v) => (
              <option key={v.id} value={`story:${v.id}`}>
                故事 · {v.data.title}
              </option>
            ))}
            {pages.map((v) => (
              <option key={v.id} value={`page:${v.id}`}>
                漫画页 · {v.data.title}
              </option>
            ))}
          </select>
        </label>
        <button
          disabled={busy || !source || !style}
          onClick={() =>
            act(async () => {
              const [kind, id] = source.split(":");
              await request(
                `/agents/projects/${project}/runs`,
                json({
                  title: "漫画生产运行",
                  style_id: style,
                  [kind + "_id"]: id,
                }),
              );
            })
          }
        >
          创建生产运行
        </button>
        <label className="checkbox">
          <input
            type="checkbox"
            checked={acceptOutputs}
            onChange={(e) => setAcceptOutputs(e.target.checked)}
          />
          已逐格采用所需图片
        </label>
        <label className="checkbox">
          <input
            type="checkbox"
            checked={skipReview}
            onChange={(e) => setSkipReview(e.target.checked)}
          />
          此次跳过视觉模型审核，保留人工确认
        </label>
        <label className="checkbox">
          <input
            type="checkbox"
            checked={acceptQuality}
            onChange={(e) => setAcceptQuality(e.target.checked)}
          />
          已查看质量报告并人工确认
        </label>
        <label>
          导出排版
          <select
            value={composition}
            onChange={(e) => setComposition(e.target.value)}
          >
            <option value="">选择已保存排版</option>
            {docs.map((v) => (
              <option key={v.id} value={v.id}>
                {v.data.title} · r{v.revision}
              </option>
            ))}
          </select>
        </label>
        <label>
          分镜格数（1—16）
          <input
            aria-label="Agent 分镜格数"
            type="number"
            min={1}
            max={16}
            value={panelCount}
            onChange={(e) => setPanelCount(Number(e.target.value))}
          />
        </label>
        {runs.map((r) => (
          <div className="automation-row" key={r.id}>
            <strong>{r.data.title}</strong>
            <span>
              {stages[r.data.stage] || r.data.stage} · r{r.revision}
              {r.data.paused ? " · 已暂停" : ""}
            </span>
            <button
              disabled={busy}
              onClick={() =>
                act(async () => {
                  await request(
                    `/agents/runs/${r.id}/${r.data.paused ? "resume" : "pause"}?expected_revision=${r.revision}`,
                    json({}),
                  );
                })
              }
            >
              {r.data.paused ? "恢复运行" : "暂停运行"}
            </button>
            <button
              disabled={
                busy ||
                r.data.paused ||
                ![
                  "story_ready",
                  "cast_review",
                  "panels_review",
                  "outputs_review",
                  "quality_review",
                  "layout_review",
                  "dispatching",
                ].includes(r.data.stage)
              }
              onClick={() =>
                act(async () => {
                  await request(
                    `/agents/runs/${r.id}/advance`,
                    json({
                      expected_revision: r.revision,
                      panels: panelCount,
                      accept_outputs: acceptOutputs,
                      skip_visual_review: skipReview,
                      accept_quality: acceptQuality,
                      composition_id: composition || null,
                      ...(r.data.stage === "panels_review"
                        ? { batch: batchBody(r.data.page_id) }
                        : {}),
                    }),
                  );
                  setAcceptOutputs(false);
                  setAcceptQuality(false);
                })
              }
            >
              确认并继续
            </button>
          </div>
        ))}
      </section>
      <section className="surface">
        <div className="section-heading">
          <h2>本页质量报告</h2>
          <button
            disabled={busy || !page}
            onClick={() =>
              act(async () =>
                setQuality(await request(`/quality/pages/${page}`)),
              )
            }
          >
            刷新质量报告
          </button>
        </div>
        <p className="hint">
          技术就绪分检查确认、图片、修订和追溯。审美未测项目保持未知，不换算为高分，也不会触发重绘。
        </p>
        {quality && (
          <>
            <p>
              技术就绪 {quality.technical_score}/100 ·
              审美评分：尚无可靠量化分数
            </p>
            {quality.rhythm_warnings.map((v) => (
              <p key={v}>{v}</p>
            ))}
            {quality.layout_checks?.map((c) => (
              <details key={c.id}>
                <summary>
                  排版 {c.id.slice(0, 8)} · r{c.revision} · {c.errors.length}{" "}
                  项待处理、{c.warnings.length} 项提示
                </summary>
                {[...c.errors, ...c.warnings].map((v, i) => (
                  <p key={i}>{v.message}</p>
                ))}
              </details>
            ))}
            {quality.panels.map((v, i) => (
              <details key={v.panel_id}>
                <summary>
                  画格 {i + 1} · 技术 {v.technical_score}/100 · 视觉覆盖{" "}
                  {v.visual.measured_coverage_percent}%
                  {v.visual.stale ? " · 报告已过期" : ""}
                </summary>
                {v.checks.map((c) => (
                  <p key={c.name}>
                    {c.passed ? "通过" : "待处理"} · {c.name}（{c.weight}分）：
                    {c.reason}
                  </p>
                ))}
                {v.visual.issues.map((c, i) => (
                  <p key={i}>
                    {c.category} · {c.status}：{c.observed}
                  </p>
                ))}
                <p>
                  未知维度：
                  {v.visual.unknown_categories.join("、") || "请查看报告说明"}
                </p>
              </details>
            ))}
          </>
        )}
      </section>
      <section className="surface">
        <h2>任务与执行记录</h2>
        <label>
          任务范围
          <select
            value={jobFilter}
            onChange={(e) => {
              setJobFilter(e.target.value);
              setVisibleJobs(20);
            }}
          >
            <option value="active">进行中与待处理</option>
            <option value="all">最近全部任务</option>
          </select>
        </label>
        <p className="hint">
          显示 {Math.min(visibleJobs, filteredJobs.length)} /{" "}
          {filteredJobs.length} 项。完成和取消的记录可在“最近全部任务”中查看。
        </p>
        {filteredJobs.length === 0 && <p>暂无待处理任务。</p>}
        <div className="automation-table">
          <table>
            <thead>
              <tr>
                <th>任务</th>
                <th>状态</th>
                <th>执行/重试</th>
                <th>优先级</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {filteredJobs.slice(0, visibleJobs).map((j) => (
                <tr key={j.id}>
                  <td>
                    {j.kind} · {j.id.slice(0, 8)}
                    <small>
                      {j.external_id
                        ? "prompt " + j.external_id.slice(0, 8)
                        : j.lane || "待分配"}
                    </small>
                  </td>
                  <td>
                    {states[j.status] || j.status}
                    {j.error && (
                      <details>
                        <summary>原因</summary>
                        <p>{j.error}</p>
                      </details>
                    )}
                  </td>
                  <td>
                    {j.attempts || 0} / {j.retries || 0}
                  </td>
                  <td>
                    <input
                      aria-label={`任务 ${j.id.slice(0, 8)} 优先级`}
                      type="number"
                      min={-10}
                      max={10}
                      defaultValue={j.priority || 0}
                      onBlur={(e) => {
                        if (Number(e.target.value) !== (j.priority || 0))
                          act(async () => {
                            await request(
                              `/scheduler/jobs/${j.id}/priority`,
                              json({ priority: Number(e.target.value) }, "PUT"),
                            );
                          });
                      }}
                    />
                  </td>
                  <td>
                    <button
                      onClick={() =>
                        act(async () => {
                          setAttemptJob(j.id);
                          setAttempts(
                            await request(`/scheduler/jobs/${j.id}/attempts`),
                          );
                        })
                      }
                    >
                      记录
                    </button>
                    {["failed", "interrupted", "cancelled"].includes(
                      j.status,
                    ) && (
                      <button
                        disabled={busy}
                        onClick={() =>
                          act(async () => {
                            await request(`/jobs/${j.id}/retry`, json({}));
                          })
                        }
                      >
                        核对并重试
                      </button>
                    )}
                    {[
                      "paused",
                      "waiting_resource",
                      "waiting_dependencies",
                    ].includes(j.status) && (
                      <button
                        disabled={busy}
                        onClick={() =>
                          act(async () => {
                            await request(
                              `/scheduler/jobs/${j.id}/resume`,
                              json({}),
                            );
                          })
                        }
                      >
                        继续等待
                      </button>
                    )}
                    {j.status === "reconcile_required" && (
                      <button
                        disabled={busy}
                        onClick={() =>
                          act(async () => {
                            await request(`/jobs/${j.id}/reconcile`, json({}));
                          })
                        }
                      >
                        核对原任务
                      </button>
                    )}
                    {[
                      "queued",
                      "running",
                      "waiting_resource",
                      "waiting_dependencies",
                      "paused",
                    ].includes(j.status) && (
                      <button
                        disabled={busy}
                        onClick={() =>
                          act(async () => {
                            await request(`/jobs/${j.id}/cancel`, json({}));
                          })
                        }
                      >
                        取消
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {filteredJobs.length > visibleJobs && (
          <button onClick={() => setVisibleJobs((v) => v + 20)}>
            显示更多任务
          </button>
        )}
        {attemptJob && (
          <details open>
            <summary>执行记录 · {attemptJob.slice(0, 8)}</summary>
            {attempts.length === 0 ? (
              <p>尚未开始执行，或属于旧版任务。</p>
            ) : (
              attempts.map((a) => (
                <p key={a.number}>
                  第 {a.number} 次 · {states[a.status] || a.status} ·{" "}
                  {a.error_class || "—"} · prompt {a.external_id || "尚未提交"}
                  <small>输入 SHA256 {a.input_sha256}</small>
                </p>
              ))
            )}
          </details>
        )}
      </section>
    </div>
  );
}
