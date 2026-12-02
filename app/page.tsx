"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  BookOpen,
  Users,
  Palette,
  Plug,
  FolderOpen,
  Plus,
  ArrowRight,
  Save,
  Lock,
  Unlock,
  FileText,
  History,
  Upload,
  Check,
  X,
  PanelLeftClose,
  LoaderCircle,
  RefreshCw,
} from "lucide-react";

import ProductionWorkbench from "./features/ProductionWorkbench";
import StyleCatalog from "./features/StyleCatalog";
import ConsistencyWorkbench from "./features/ConsistencyWorkbench";
import AutomationWorkbench from "./features/AutomationWorkbench";
import PageWorkbench from "./features/PageWorkbench";
import { API, request, json } from "./lib/api";
type Entity = {
  id: string;
  kind: string;
  data: Record<string, string | boolean>;
  revision: number;
  locked: boolean;
  updated_at: string;
};
type Job = {
  id: string;
  status: string;
  result: string | null;
  error: string | null;
  input: string;
  kind: string;
  progress: string | null;
};
type Asset = { id: string; purpose: string };
type Schema = {
  properties: Record<
    string,
    {
      type: string;
      default?: string | boolean;
      enum?: string[];
      maxLength?: number;
    }
  >;
  required?: string[];
};
type Config = { ollama_url: string; comfy_url: string; model: string };
type CheckResult = {
  ollama?: {
    status: string;
    error?: string;
    details?: { models?: { name: string }[] };
  };
  comfy?: {
    status: string;
    error?: string;
    websocket?: string;
    details?: {
      system?: { comfyui_version?: string };
      devices?: { vram_free: number }[];
    };
  };
  gpu_driver?: string;
};
const names: Record<string, string> = {
  name: "名称",
  description: "描述",
  reading_direction: "阅读方向",
  archived: "归档",
  title: "标题",
  text: "故事正文",
  face_features: "脸部特征",
  hairstyle: "发型",
  body_shape: "体型",
  age_appearance: "外观年龄",
  personality: "性格",
  voice_style: "语言习惯",
  character_id: "所属人物",
  clothing: "服装",
  accessories: "配饰",
  source_id: "人物",
  target_id: "关系对象",
  rendering: "渲染方式",
  linework: "线条",
  color_palette: "色彩",
  lighting: "光线",
  texture: "质感",
  composition: "构图",
  character_rendering: "人物表现",
  background_rendering: "背景表现",
  negative_constraints: "负向约束",
};
const views = [
  { id: "project", label: "项目总览", icon: FolderOpen },
  { id: "story", label: "故事编辑器", icon: BookOpen },
  { id: "character", label: "人物资产库", icon: Users },
  { id: "style", label: "画风管理器", icon: Palette },
  { id: "production", label: "漫画生产", icon: PanelLeftClose },
  { id: "review", label: "参考与审核", icon: Check },
  { id: "automation", label: "调度与质量", icon: RefreshCw },
  { id: "layout", label: "页面排版", icon: FileText },
  { id: "connections", label: "本地连接", icon: Plug },
];
const stages = [
  "故事解析",
  "人物确认",
  "画风确认",
  "分镜确认",
  "画面生成",
  "审核排版",
  "导出",
];
export default function Studio() {
  const [projects, setProjects] = useState<Entity[]>([]),
    [project, setProject] = useState(""),
    [view, setView] = useState("project");
  const [items, setItems] = useState<Entity[]>([]),
    [selected, setSelected] = useState<Entity | null>(null),
    [schema, setSchema] = useState<Schema | null>(null),
    [draft, setDraft] = useState<Record<string, string | boolean>>({});
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false),
    [loaded, setLoaded] = useState(false),
    [dirty, setDirty] = useState(false);
  const [config, setConfig] = useState<Config>({
      ollama_url: "http://127.0.0.1:11434",
      comfy_url: "http://127.0.0.1:8188",
      model: "",
    }),
    [checks, setChecks] = useState<CheckResult>({});
  const [jobs, setJobs] = useState<Job[]>([]),
    [assets, setAssets] = useState<Asset[]>([]),
    [characters, setCharacters] = useState<Entity[]>([]),
    [kind, setKind] = useState("character");
  const [history, setHistory] = useState<
      { revision: number; data: Record<string, string | boolean> }[]
    >([]),
    [showHistory, setShowHistory] = useState(false),
    [purpose, setPurpose] = useState("reference");
  const [approvals, setApprovals] = useState<
    { entity_id: string; revision: number; decision: string }[]
  >([]);
  const projectRef = useRef(project);
  projectRef.current = project;
  const actualKind = view === "character" ? kind : view;
  const currentProject = projects.find((p) => p.id === project);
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
  const reloadProjects = useCallback(async () => {
    const data = await request("/projects");
    setProjects(data);
    return data as Entity[];
  }, []);
  const load = useCallback(async () => {
    const s = await request("/schema/" + actualKind);
    setSchema(s);
    const list =
      view === "project"
        ? await request("/projects")
        : project
          ? await request(`/projects/${project}/entities/${actualKind}`)
          : [];
    setItems(list);
    setSelected(null);
    setDraft({});
    setAssets([]);
    setShowHistory(false);
    setDirty(false);
    if (project) {
      setCharacters(await request(`/projects/${project}/entities/character`));
      setApprovals(await request(`/projects/${project}/approvals`));
    }
  }, [actualKind, project, view]);
  useEffect(() => {
    run(async () => {
      const data = await reloadProjects();
      if (data.length)
        setProject(
          data.find((p) => p.id === localStorage.getItem("comic-project"))
            ?.id ||
            data.find((p) => !p.data.archived)?.id ||
            data[0].id,
        );
      const rememberedView = localStorage.getItem("comic-view");
      if (views.some((v) => v.id === rememberedView)) setView(rememberedView!);
      setConfig(await request("/connections"));
      setLoaded(true);
    });
  }, [reloadProjects]);
  useEffect(() => {
    if (
      loaded &&
      !["connections", "production", "review", "layout", "automation"].includes(
        view,
      )
    )
      run(load);
  }, [load, loaded, view]);
  useEffect(() => {
    if (loaded) {
      localStorage.setItem("comic-project", project);
      localStorage.setItem("comic-view", view);
    }
  }, [loaded, project, view]);
  useEffect(() => {
    if (!dirty) return;
    const listener = (e: BeforeUnloadEvent) => {
      e.preventDefault();
    };
    window.addEventListener("beforeunload", listener);
    return () => window.removeEventListener("beforeunload", listener);
  }, [dirty]);
  useEffect(() => {
    if (!loaded) return;
    let socket: WebSocket | undefined,
      timer: ReturnType<typeof setTimeout>,
      stopped = false,
      cursor = 0;
    const refresh = () => {
      const p = projectRef.current;
      if (p)
        request(`/projects/${p}/jobs`)
          .then(setJobs)
          .catch(() => {});
    };
    const connect = () => {
      socket = new WebSocket(
        API.replace("http:", "ws:") + "/events?after=" + cursor,
      );
      socket.onmessage = (e) => {
        const data = JSON.parse(e.data);
        if (data.events.length) {
          cursor = data.events.at(-1).seq;
          refresh();
        }
      };
      socket.onclose = () => {
        if (!stopped) timer = setTimeout(connect, 3000);
      };
      socket.onerror = () => socket?.close();
    };
    connect();
    const poll = setInterval(refresh, 5000);
    refresh();
    return () => {
      stopped = true;
      clearTimeout(timer);
      clearInterval(poll);
      socket?.close();
    };
  }, [loaded]);
  useEffect(() => {
    if (project)
      request(`/projects/${project}/jobs`)
        .then(setJobs)
        .catch(() => {});
    else setJobs([]);
  }, [project]);
  function canLeave() {
    return !dirty || window.confirm("当前有未保存修改，是否放弃这些修改？");
  }
  function navigate(next: string) {
    if (next === view) return;
    if (canLeave()) {
      setDirty(false);
      setView(next);
      setSelected(null);
      setDraft({});
    }
  }
  function newItem() {
    if (!canLeave()) return;
    const data: Record<string, string | boolean> = {};
    Object.entries(schema?.properties || {}).forEach(([key, s]) => {
      data[key] = s.default ?? (s.type === "boolean" ? false : "");
    });
    setDraft(data);
    setSelected(null);
    setAssets([]);
    setShowHistory(false);
    setDirty(true);
  }
  async function select(item: Entity) {
    if (!canLeave()) return;
    setSelected(item);
    setDraft(item.data);
    setDirty(false);
    setShowHistory(false);
    setAssets(await request(`/entities/${item.id}/assets`));
  }
  async function save() {
    const saved = await request(
      selected
        ? `/entities/${selected.id}`
        : view === "project"
          ? "/projects"
          : `/projects/${project}/entities/${actualKind}`,
      json(
        { data: draft, expected_revision: selected?.revision || 0 },
        selected ? "PUT" : "POST",
      ),
    );
    await reloadProjects();
    if (view === "project") setProject(saved.id);
    setItems(
      await request(
        view === "project"
          ? "/projects"
          : `/projects/${project}/entities/${actualKind}`,
      ),
    );
    setSelected(saved);
    setDraft(saved.data);
    setDirty(false);
    setNotice("已保存 · 修订 " + saved.revision);
  }
  async function check() {
    setChecks(await request("/connections/check"));
  }
  const title = views.find((v) => v.id === view)?.label || "";
  const approval = selected
    ? approvals.find(
        (a) => a.entity_id === selected.id && a.revision === selected.revision,
      )
    : null;
  return (
    <div className="shell">
      <aside className="sidebar">
        <a className="brand" href="/" aria-label="Local Comic Studio 首页">
          <span className="brandmark">
            <BookOpen size={24} />
          </span>
          <span>
            LOCAL COMIC<span className="brand-sub">STUDIO / 本地创作</span>
          </span>
        </a>
        <div className="workspace-label">
          创作空间 <span>LOCAL</span>
        </div>
        <label className="project-switch">
          当前项目
          <select
            value={project}
            onChange={(e) => {
              if (canLeave()) {
                setDirty(false);
                setProject(e.target.value);
              }
            }}
          >
            <option value="">选择一个项目</option>
            {projects.map((p) => (
              <option value={p.id} key={p.id}>
                {String(p.data.name)}
                {p.data.archived ? " · 已归档" : ""}
              </option>
            ))}
          </select>
        </label>
        <nav aria-label="工作台导航">
          {views.map((v) => (
            <button
              className={view === v.id ? "nav-item active" : "nav-item"}
              key={v.id}
              disabled={busy}
              onClick={() => navigate(v.id)}
            >
              <v.icon size={19} />
              {v.label}
              {view === v.id && <ArrowRight size={15} />}
            </button>
          ))}
        </nav>
        <div className="sidebar-note">
          <span className="small-label">你的故事，留在本机</span>
          <p>
            文本推理由 Ollama 完成
            <br />
            图像引擎连接本地 ComfyUI
          </p>
          <div className="local-label">
            <span />
            本地优先 · 无云端回退
          </div>
        </div>
      </aside>
      <main>
        <header className="topbar">
          <span>
            工作台{" "}
            <span className="muted">
              /{" "}
              {currentProject
                ? String(currentProject.data.name)
                : "尚未选择项目"}
            </span>
          </span>
          <span className="version">
            漫画工作台 <span>v0.1.0</span>
          </span>
        </header>
        <div className="page">
          <div className="page-heading">
            <div>
              <div className="eyebrow">LOCAL COMIC STUDIO</div>
              <h1>{title}</h1>
              <p>
                {view === "project"
                  ? "从一段故事开始，逐步建立你的漫画世界。"
                  : view === "story"
                    ? "先整理故事，再进入分镜。每一次修改都有记录。"
                    : view === "character"
                      ? "把人物身份、服装和参考资产分别管理。"
                      : view === "style"
                        ? "统一视觉语言，让人物身份独立于画风。"
                        : view === "production"
                          ? "从原文证据到可编辑分镜，逐格生成并保留版本。"
                          : view === "review"
                            ? "明确参考用途，逐版本审核，保留人工决定。"
                            : view === "automation"
                              ? "按确认点推进生产，查看资源、批次、恢复与质量证据。"
                              : view === "layout"
                                ? "把画格排成完整漫画页，文字与图片分别编辑。"
                                : "连接已有的本地服务，查看真实状态。"}
              </p>
            </div>
            {![
              "connections",
              "production",
              "review",
              "layout",
              "automation",
            ].includes(view) && (
              <button
                className="primary"
                onClick={newItem}
                disabled={busy || !schema || (view !== "project" && !project)}
              >
                <Plus size={17} />
                {view === "project" ? "新建项目" : "新建档案"}
              </button>
            )}
          </div>
          {error && (
            <div role="alert" className="message error">
              {error}
              <button aria-label="关闭错误" onClick={() => setError("")}>
                <X size={16} />
              </button>
            </div>
          )}
          {notice && (
            <div role="status" className="message success">
              <Check size={16} />
              {notice}
            </div>
          )}
          {!loaded && (
            <div className="empty">
              <Plug />
              <h2>正在连接工作台后端</h2>
              <p>请确认 API 已在 127.0.0.1:18765 启动。</p>
              <button
                onClick={() =>
                  run(async () => {
                    await reloadProjects();
                    setLoaded(true);
                  })
                }
              >
                重试连接
              </button>
            </div>
          )}
          {loaded && view === "automation" ? (
            <AutomationWorkbench key={project} project={project} />
          ) : loaded && view === "layout" ? (
            <PageWorkbench key={project} project={project} onDirty={setDirty} />
          ) : loaded && view === "review" ? (
            <ConsistencyWorkbench
              key={project}
              project={project}
              onDirty={setDirty}
            />
          ) : loaded && view === "production" ? (
            <ProductionWorkbench
              key={project}
              project={project}
              onDirty={setDirty}
            />
          ) : loaded && view === "connections" ? (
            <>
              <section className="connection-grid">
                <article className="surface">
                  <div className="section-heading">
                    <h2>服务地址</h2>
                    <span className="tag">仅限本机</span>
                  </div>
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      run(async () => {
                        await request("/connections", json(config, "PUT"));
                        setNotice("连接设置已保存");
                        await check();
                      });
                    }}
                  >
                    <label>
                      Ollama HTTP 地址
                      <input
                        required
                        value={config.ollama_url}
                        onChange={(e) =>
                          setConfig({ ...config, ollama_url: e.target.value })
                        }
                      />
                    </label>
                    <label>
                      ComfyUI HTTP 地址
                      <input
                        required
                        value={config.comfy_url}
                        onChange={(e) =>
                          setConfig({ ...config, comfy_url: e.target.value })
                        }
                      />
                    </label>
                    <label>
                      文本模型
                      <select
                        aria-label="文本模型"
                        value={config.model}
                        onChange={(e) =>
                          setConfig({ ...config, model: e.target.value })
                        }
                      >
                        <option value="">请选择本机模型</option>
                        {config.model &&
                          !checks.ollama?.details?.models?.some(
                            (m) => m.name === config.model,
                          ) && <option>{config.model}</option>}
                        {checks.ollama?.details?.models?.map((m) => (
                          <option key={m.name}>{m.name}</option>
                        ))}
                      </select>
                    </label>
                    <p className="hint">
                      先探测服务以读取模型清单。名称来自本机，不代表质量或能力已验证。
                    </p>
                    <div className="actions">
                      <button className="primary" disabled={busy}>
                        <Save size={16} />
                        保存并探测
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => run(check)}
                      >
                        <Plug size={16} />
                        探测已保存地址
                      </button>
                    </div>
                  </form>
                </article>
                <article className="surface">
                  <div className="section-heading">
                    <h2>连接诊断</h2>
                    <span className="tag">实时读取</span>
                  </div>
                  {(["ollama", "comfy"] as const).map((key) => (
                    <div className="service" key={key}>
                      <strong>{key === "ollama" ? "Ollama" : "ComfyUI"}</strong>
                      <span
                        className={
                          "state " +
                          (checks[key]?.status === "online" ? "online" : "")
                        }
                      >
                        {checks[key]?.status === "online"
                          ? "已连接"
                          : checks[key]
                            ? "无法连接"
                            : "尚未检测"}
                      </span>
                      <p>
                        {checks[key]?.error ||
                          (key === "comfy" &&
                          checks.comfy?.details?.system?.comfyui_version
                            ? "版本 " +
                              checks.comfy.details.system.comfyui_version
                            : "")}
                      </p>
                      {key === "comfy" && checks.comfy?.websocket && (
                        <p>WebSocket：{checks.comfy.websocket}</p>
                      )}
                    </div>
                  ))}
                  <h3>整卡资源 / 驱动读数</h3>
                  <p className="resource">
                    {checks.gpu_driver || "探测后显示"}
                  </p>
                  <p className="hint">
                    顺序：型号、总显存、已用、空闲。ComfyUI
                    读数可能与整卡统计不同。此版本仅监测，不自动卸载任何驻留模型。
                  </p>
                </article>
              </section>
            </>
          ) : (
            loaded && (
              <>
                {view === "project" && (
                  <div className="pipeline" aria-label="生产阶段">
                    {stages.map((s, i) => (
                      <div className={i < 5 ? "available" : ""} key={s}>
                        <span>{String(i + 1).padStart(2, "0")}</span>
                        {s}
                        <small>
                          {i < 3 ? "基础档案" : i < 5 ? "生产核心" : "后续阶段"}
                        </small>
                      </div>
                    ))}
                  </div>
                )}
                {view === "character" && (
                  <div className="tabs">
                    {[
                      ["character", "人物身份"],
                      ["outfit", "服装档案"],
                      ["relation", "人物关系"],
                    ].map(([id, label]) => (
                      <button
                        key={id}
                        className={kind === id ? "chosen" : ""}
                        onClick={() => {
                          if (canLeave()) {
                            setDirty(false);
                            setKind(id);
                          }
                        }}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                )}
                {view === "style" && project && (
                  <StyleCatalog
                    key={project}
                    project={project}
                    disabled={dirty || busy}
                    existingStyle={
                      selected?.kind === "style"
                        ? {
                            id: selected.id,
                            name: String(selected.data.name || "自定义画风"),
                          }
                        : undefined
                    }
                    onApplied={load}
                  />
                )}
                {view !== "project" && !project ? (
                  <div className="empty">
                    <FolderOpen size={36} />
                    <h2>先创建或选择一个项目</h2>
                    <p>故事、人物和画风会保存在对应项目中。</p>
                    <button onClick={() => navigate("project")}>
                      前往项目总览
                      <ArrowRight size={16} />
                    </button>
                  </div>
                ) : (
                  <div className="editor-layout">
                    <section className="collection">
                      <div className="collection-heading">
                        <h2>
                          {view === "project"
                            ? "项目目录"
                            : view === "story"
                              ? "故事文稿"
                              : view === "style"
                                ? "画风库"
                                : "资产目录"}
                        </h2>
                        <span>{items.length}</span>
                      </div>
                      {items.length === 0 ? (
                        <div className="collection-empty">
                          <FileText size={26} />
                          <p>这里还是空白</p>
                          <small>新建第一份档案，开始创作。</small>
                        </div>
                      ) : (
                        items.map((item) => (
                          <button
                            key={item.id}
                            className={
                              "list-item " +
                              (selected?.id === item.id ? "selected" : "")
                            }
                            disabled={busy}
                            onClick={() => run(() => select(item))}
                          >
                            <span className="item-icon">
                              {view === "style" ? (
                                <Palette size={19} />
                              ) : view === "character" ? (
                                <Users size={19} />
                              ) : (
                                <FileText size={19} />
                              )}
                            </span>
                            <span>
                              <strong>
                                {String(
                                  item.data.name ||
                                    item.data.title ||
                                    item.data.description,
                                )}
                              </strong>
                              <small>
                                修订 {item.revision}
                                {item.locked ? " · 已锁定" : ""}
                                {item.data.archived ? " · 已归档" : ""}
                              </small>
                            </span>
                            <ArrowRight size={14} />
                          </button>
                        ))
                      )}
                      {view === "story" && (
                        <label className="import-button">
                          <Upload size={16} />
                          导入 TXT / MD / DOCX
                          <input
                            type="file"
                            accept=".txt,.md,.markdown,.docx"
                            disabled={busy}
                            onChange={(e) => {
                              const f = e.target.files?.[0];
                              if (f && canLeave())
                                run(async () => {
                                  const form = new FormData();
                                  form.append("file", f);
                                  const item = await request(
                                    `/projects/${project}/import-story`,
                                    { method: "POST", body: form },
                                  );
                                  await load();
                                  await select(item);
                                  setNotice("故事已导入");
                                });
                              e.target.value = "";
                            }}
                          />
                        </label>
                      )}
                    </section>
                    <section className="surface editor">
                      {Object.keys(draft).length === 0 ? (
                        <div className="empty editor-empty">
                          <BookOpen size={40} />
                          <div className="eyebrow">让创作有迹可循</div>
                          <h2>
                            {items.length
                              ? "选择一份档案，继续编辑"
                              : "给你的故事一个起点"}
                          </h2>
                          <p>
                            所有内容保存在本地。你可以随时修改，
                            <br />
                            逐步确认，再进入下一个阶段。
                          </p>
                          <button onClick={newItem} disabled={busy}>
                            <Plus size={16} />
                            {view === "project" ? "创建项目" : "新建档案"}
                          </button>
                        </div>
                      ) : (
                        <>
                          <div className="section-heading">
                            <div>
                              <h2>{selected ? "编辑档案" : "新建档案"}</h2>
                              <small className="muted">
                                {dirty
                                  ? "有未保存修改"
                                  : selected
                                    ? "已保存 · 修订 " + selected.revision
                                    : "尚未保存"}
                              </small>
                            </div>
                            {selected && (
                              <div className="actions">
                                <button
                                  title="查看历史版本"
                                  onClick={() =>
                                    run(async () => {
                                      setHistory(
                                        await request(
                                          `/entities/${selected.id}/revisions`,
                                        ),
                                      );
                                      setShowHistory(!showHistory);
                                    })
                                  }
                                >
                                  <History size={16} />
                                  <span>历史</span>
                                </button>
                                {["character", "style", "outfit"].includes(
                                  actualKind,
                                ) && (
                                  <button
                                    disabled={busy || dirty}
                                    onClick={() =>
                                      run(async () => {
                                        const item = await request(
                                          `/entities/${selected.id}/lock`,
                                          json({
                                            expected_revision:
                                              selected.revision,
                                            locked: !selected.locked,
                                          }),
                                        );
                                        setSelected(item);
                                        setItems(
                                          items.map((i) =>
                                            i.id === item.id ? item : i,
                                          ),
                                        );
                                      })
                                    }
                                  >
                                    {selected.locked ? (
                                      <Unlock size={16} />
                                    ) : (
                                      <Lock size={16} />
                                    )}
                                    <span>
                                      {selected.locked ? "解锁" : "锁定"}
                                    </span>
                                  </button>
                                )}
                              </div>
                            )}
                          </div>
                          {showHistory && (
                            <div className="history">
                              <h3>历史修订 · 载入后保存为新版本</h3>
                              {history.map((h) => (
                                <button
                                  key={h.revision}
                                  disabled={selected?.locked}
                                  onClick={() => {
                                    if (canLeave()) {
                                      setDraft(h.data);
                                      setDirty(true);
                                      setShowHistory(false);
                                    }
                                  }}
                                >
                                  修订 {h.revision}
                                </button>
                              ))}
                            </div>
                          )}
                          <form
                            onSubmit={(e) => {
                              e.preventDefault();
                              run(save);
                            }}
                          >
                            <fieldset disabled={busy || selected?.locked}>
                              <div className="fields">
                                {Object.entries(schema?.properties || {}).map(
                                  ([key, s]) => (
                                    <label
                                      key={key}
                                      className={
                                        key === "text" || key === "description"
                                          ? "wide"
                                          : ""
                                      }
                                    >
                                      {names[key] || key}
                                      {schema?.required?.includes(key) && (
                                        <span className="required"> *</span>
                                      )}
                                      {s.type === "boolean" ? (
                                        <input
                                          type="checkbox"
                                          checked={Boolean(draft[key])}
                                          onChange={(e) => {
                                            setDraft({
                                              ...draft,
                                              [key]: e.target.checked,
                                            });
                                            setDirty(true);
                                          }}
                                        />
                                      ) : s.enum ? (
                                        <select
                                          value={String(draft[key] ?? "")}
                                          onChange={(e) => {
                                            setDraft({
                                              ...draft,
                                              [key]: e.target.value,
                                            });
                                            setDirty(true);
                                          }}
                                        >
                                          {s.enum.map((v) => (
                                            <option key={v} value={v}>
                                              {v === "ltr"
                                                ? "左至右"
                                                : v === "rtl"
                                                  ? "右至左"
                                                  : v}
                                            </option>
                                          ))}
                                        </select>
                                      ) : [
                                          "character_id",
                                          "source_id",
                                          "target_id",
                                        ].includes(key) ? (
                                        <select
                                          required
                                          value={String(draft[key] || "")}
                                          onChange={(e) => {
                                            setDraft({
                                              ...draft,
                                              [key]: e.target.value,
                                            });
                                            setDirty(true);
                                          }}
                                        >
                                          <option value="">选择人物</option>
                                          {characters.map((c) => (
                                            <option key={c.id} value={c.id}>
                                              {String(c.data.name)}
                                            </option>
                                          ))}
                                        </select>
                                      ) : [
                                          "name",
                                          "title",
                                          "age_appearance",
                                        ].includes(key) ? (
                                        <input
                                          required={schema?.required?.includes(
                                            key,
                                          )}
                                          maxLength={s.maxLength}
                                          value={String(draft[key] ?? "")}
                                          onChange={(e) => {
                                            setDraft({
                                              ...draft,
                                              [key]: e.target.value,
                                            });
                                            setDirty(true);
                                          }}
                                        />
                                      ) : (
                                        <textarea
                                          className={
                                            key === "text" ? "manuscript" : ""
                                          }
                                          rows={key === "text" ? 17 : 3}
                                          maxLength={s.maxLength}
                                          value={String(draft[key] ?? "")}
                                          onChange={(e) => {
                                            setDraft({
                                              ...draft,
                                              [key]: e.target.value,
                                            });
                                            setDirty(true);
                                          }}
                                        />
                                      )}
                                    </label>
                                  ),
                                )}
                              </div>
                              <div className="form-footer">
                                <span>
                                  {view === "story"
                                    ? String(draft.text || "").length + " 字"
                                    : "保存在本机 · 独立版本管理"}
                                </span>
                                <button className="primary" disabled={!dirty}>
                                  <Save size={16} />
                                  保存档案
                                </button>
                              </div>
                            </fieldset>
                          </form>
                          {selected && (
                            <>
                              <div className="confirmation">
                                <span>
                                  {approval
                                    ? approval.decision === "confirmed"
                                      ? "当前修订已确认"
                                      : "当前修订已跳过确认"
                                    : "当前修订尚未确认"}
                                </span>
                                {["story", "character", "style"].includes(
                                  actualKind,
                                ) && (
                                  <div className="actions">
                                    {[
                                      ["confirmed", "确认当前版本"],
                                      ["skipped", "跳过确认"],
                                    ].map(([decision, label]) => (
                                      <button
                                        key={decision}
                                        disabled={busy || dirty}
                                        onClick={() =>
                                          run(async () => {
                                            await request(
                                              `/projects/${project}/approve/${selected.id}?decision=${decision}&revision=${selected.revision}`,
                                              json({}),
                                            );
                                            setApprovals(
                                              await request(
                                                `/projects/${project}/approvals`,
                                              ),
                                            );
                                            setNotice(
                                              "已记录当前修订的确认状态",
                                            );
                                          })
                                        }
                                      >
                                        {label}
                                      </button>
                                    ))}
                                  </div>
                                )}
                              </div>
                              {["character", "style", "outfit"].includes(
                                actualKind,
                              ) && (
                                <div className="asset-section">
                                  <div className="section-heading">
                                    <h3>参考资产</h3>
                                    <span className="tag">真实上传</span>
                                  </div>
                                  <div className="assets">
                                    {assets.map((a) => (
                                      <a
                                        href={API + "/assets/" + a.id}
                                        target="_blank"
                                        rel="noreferrer"
                                        key={a.id}
                                      >
                                        <img
                                          alt={
                                            a.purpose === "reference"
                                              ? "参考图"
                                              : a.purpose === "character_sheet"
                                                ? "三视图"
                                                : "表情参考图"
                                          }
                                          src={API + "/assets/" + a.id}
                                        />
                                        <small>
                                          {a.purpose === "reference"
                                            ? "参考图"
                                            : a.purpose === "character_sheet"
                                              ? "三视图"
                                              : "表情参考图"}
                                        </small>
                                      </a>
                                    ))}
                                  </div>
                                  {!assets.length && (
                                    <p className="hint">
                                      尚未上传图片。此阶段不自动生成参考图。
                                    </p>
                                  )}
                                  <div className="actions">
                                    <select
                                      aria-label="资产用途"
                                      value={purpose}
                                      onChange={(e) =>
                                        setPurpose(e.target.value)
                                      }
                                    >
                                      <option value="reference">参考图</option>
                                      <option value="character_sheet">
                                        三视图
                                      </option>
                                      <option value="expression_sheet">
                                        表情参考图
                                      </option>
                                    </select>
                                    <label className="upload-control">
                                      <Upload size={16} />
                                      上传图片
                                      <input
                                        type="file"
                                        accept="image/png,image/jpeg,image/webp"
                                        disabled={busy || selected.locked}
                                        onChange={(e) => {
                                          const file = e.target.files?.[0];
                                          if (file)
                                            run(async () => {
                                              const form = new FormData();
                                              form.append("file", file);
                                              const uploaded = await request(
                                                `/entities/${selected.id}/assets?purpose=${purpose}`,
                                                { method: "POST", body: form },
                                              );
                                              setSelected(uploaded.entity);
                                              setItems(
                                                items.map((i) =>
                                                  i.id === uploaded.entity.id
                                                    ? uploaded.entity
                                                    : i,
                                                ),
                                              );
                                              setAssets(
                                                await request(
                                                  `/entities/${selected.id}/assets`,
                                                ),
                                              );
                                              setNotice("图片已保存");
                                            });
                                          e.target.value = "";
                                        }}
                                      />
                                    </label>
                                  </div>
                                </div>
                              )}
                              {view === "story" && (
                                <div className="probe">
                                  <h3>本地结构化推理验证</h3>
                                  <p className="hint">
                                    验证已选模型能否输出 Schema
                                    合法的故事摘要与人物名；不替代 Phase 2
                                    的完整故事解析。最多发送当前正文前 5000 字。
                                  </p>
                                  <button
                                    disabled={
                                      busy ||
                                      dirty ||
                                      !config.model ||
                                      !draft.text
                                    }
                                    onClick={() =>
                                      run(async () => {
                                        await request(
                                          `/projects/${project}/probe`,
                                          json({
                                            text: String(draft.text).slice(
                                              0,
                                              5000,
                                            ),
                                          }),
                                        );
                                        setJobs(
                                          await request(
                                            `/projects/${project}/jobs`,
                                          ),
                                        );
                                        setNotice("已加入本地任务队列");
                                      })
                                    }
                                  >
                                    <ArrowRight size={16} />
                                    运行验证
                                  </button>
                                  {!config.model && (
                                    <p className="hint">
                                      请先在本地连接页面选择并保存模型。
                                    </p>
                                  )}
                                </div>
                              )}
                            </>
                          )}
                        </>
                      )}
                    </section>
                  </div>
                )}
              </>
            )
          )}
          {project &&
            view !== "layout" &&
            view !== "automation" &&
            jobs.length > 0 && (
              <section className="surface task-panel">
                <div className="section-heading">
                  <h2>任务记录</h2>
                  <span className="tag">可中断 / 显式重试</span>
                </div>
                {jobs.map((j) => (
                  <article className="job" key={j.id}>
                    <div className="job-header">
                      <strong>
                        {{
                          probe: "结构化推理验证",
                          analysis: "故事结构解析",
                          storyboard: "一页分镜规划",
                          image: "单格图像生成",
                          visual_review: "本地辅助审核",
                          style_extract: "画风草稿提取",
                          export: "页面导出",
                        }[j.kind] || j.kind}
                      </strong>
                      <span
                        className={
                          "state " + (j.status === "succeeded" ? "online" : "")
                        }
                      >
                        {
                          (
                            {
                              queued: "排队中",
                              running: "运行中",
                              succeeded: "成功",
                              failed: "失败",
                              cancelled: "已取消",
                              interrupted: "已中断",
                              reconcile_required: "提交待核对",
                            } as Record<string, string>
                          )[j.status]
                        }
                      </span>
                      <button
                        disabled={
                          busy ||
                          ["succeeded", "reconcile_required"].includes(j.status)
                        }
                        onClick={() =>
                          run(async () => {
                            await request(
                              `/jobs/${j.id}/${["queued", "running"].includes(j.status) ? "cancel" : "retry"}`,
                              json({}),
                            );
                            setJobs(await request(`/projects/${project}/jobs`));
                          })
                        }
                      >
                        {["queued", "running"].includes(j.status)
                          ? "取消"
                          : "重试"}
                      </button>
                    </div>
                    <small className="muted">
                      {j.kind === "export"
                        ? "本地 CPU 排版："
                        : j.kind === "image"
                          ? "图像工作流："
                          : "文本模型："}
                      {j.kind === "export"
                        ? "固定页面快照"
                        : j.kind === "image"
                          ? JSON.parse(j.input).workflow?.name
                          : JSON.parse(j.input).model ||
                            JSON.parse(j.input).policy?.data?.model ||
                            JSON.parse(j.input).config?.model ||
                            "本地模型"}{" "}
                      · {j.id.slice(0, 8)}
                    </small>
                    {j.progress && (
                      <pre>
                        {JSON.stringify(JSON.parse(j.progress), null, 2)}
                      </pre>
                    )}
                    {j.result && (
                      <pre>{JSON.stringify(JSON.parse(j.result), null, 2)}</pre>
                    )}
                    {j.error && <p className="error-text">{j.error}</p>}
                    {j.status === "reconcile_required" && (
                      <button
                        onClick={() =>
                          run(async () => {
                            await request(`/jobs/${j.id}/reconcile`, json({}));
                            setJobs(await request(`/projects/${project}/jobs`));
                          })
                        }
                      >
                        核对原 ComfyUI 任务
                      </button>
                    )}
                  </article>
                ))}
              </section>
            )}
          <footer className="footer">
            <span>LOCAL COMIC STUDIO</span>
            <span>v0.1.0 · 本地创作、版本与自由分格；自动重绘保持关闭</span>
          </footer>
        </div>
        {busy && (
          <div className="busy" role="status">
            <LoaderCircle size={17} />
            正在处理
          </div>
        )}
      </main>
    </div>
  );
}
