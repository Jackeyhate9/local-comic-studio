"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Save,
  Undo2,
  Redo2,
  Download,
  RefreshCw,
  Plus,
  Check,
} from "lucide-react";
import { API, request, json } from "../lib/api";
import Canvas from "./page-editor/Canvas";
import GeometryInspector from "./page-editor/GeometryInspector";
import Inspector from "./page-editor/Inspector";
import FontLibrary from "./page-editor/FontLibrary";
import {
  Asset,
  Composition,
  Doc,
  Font,
  Output,
  Panel,
  Selection,
  Checks,
  selectedFrame,
} from "./page-editor/pageTypes";
type Page = { id: string; revision: number; data: { title: string } };
type Job = {
  id: string;
  status: string;
  error: string | null;
  progress: string | null;
  result: string | null;
};
type Artifact = { id: string; filename: string; size: number };
export default function PageWorkbench({
  project,
  onDirty,
}: {
  project: string;
  onDirty: (v: boolean) => void;
}) {
  const [pages, setPages] = useState<Page[]>([]),
    [docs, setDocs] = useState<Doc[]>([]),
    [pageId, setPageId] = useState(""),
    [doc, setDoc] = useState<Doc | null>(null),
    [draft, setDraft] = useState<Composition | null>(null);
  const [projectFont, setProjectFont] = useState("");
  const [createTemplate, setCreateTemplate] = useState<"grid" | "webtoon">(
    "grid",
  );
  const [fonts, setFonts] = useState<Font[]>([]),
    [outputs, setOutputs] = useState<Output[]>([]),
    [assets, setAssets] = useState<Asset[]>([]),
    [panels, setPanels] = useState<Panel[]>([]),
    [people, setPeople] = useState<{ id: string; data: { name: string } }[]>(
      [],
    );
  const [selection, setSelection] = useState<Selection>(null),
    [mode, setMode] = useState<"select" | "region">("select"),
    [zoom, setZoom] = useState(100),
    [image, setImage] = useState<string | null>(null),
    [checks, setChecks] = useState<Checks>({ errors: [], warnings: [] });
  const [past, setPast] = useState<Composition[]>([]),
    [future, setFuture] = useState<Composition[]>([]),
    [history, setHistory] = useState<{ revision: number; data: Composition }[]>(
      [],
    );
  const [busy, setBusy] = useState(false),
    [previewing, setPreviewing] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [previewError, setPreviewError] = useState("");
  const [jobs, setJobs] = useState<Job[]>([]),
    [artifacts, setArtifacts] = useState<Record<string, Artifact[]>>({}),
    [selectedExports, setSelectedExports] = useState<string[]>([]),
    [format, setFormat] = useState<"png" | "pdf">("png"),
    [dpi, setDpi] = useState(300);
  const [tab, setTab] = useState<"canvas" | "inspector">("canvas");
  useEffect(() => {
    if (window.matchMedia("(max-width: 760px)").matches)
      setCreateTemplate("webtoon");
  }, []);
  const previewSequence = useRef(0),
    artifactCache = useRef<Record<string, Artifact[]>>({});
  const dirty =
    !!draft && !!doc && JSON.stringify(draft) !== JSON.stringify(doc.data);
  const dirtyLatest = useRef(dirty);
  dirtyLatest.current = dirty;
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
  const refresh = useCallback(async () => {
    const [list, state, ref, chars, fontData] = await Promise.all([
      request(`/layout/projects/${project}/pages`),
      request(`/production/projects/${project}/state`),
      request(`/consistency/projects/${project}/references`),
      request(`/projects/${project}/entities/character`),
      request("/layout/fonts"),
    ]);
    setPages(list.pages);
    setDocs(list.compositions);
    setPageId((old) => old || list.pages[0]?.id || "");
    setOutputs(state.outputs);
    setPanels(state.panel.concat(state.archived_panel));
    setAssets(ref);
    setPeople(chars);
    setFonts(fontData.fonts);
    setProjectFont(list.default_dialogue_font || "");
    return list as { pages: Page[]; compositions: Doc[] };
  }, [project]);
  const activate = (next: Doc) => {
    setDoc(next);
    if (next.data.layout_profile === "mobile") {
      setZoom(100);
      setDpi(150);
    }
    setDraft(structuredClone(next.data));
    setSelection(null);
    setPast([]);
    setFuture([]);
    setHistory([]);
    setImage(null);
    setMode("select");
    setSelectedExports((old) => (old.length ? old : [next.id]));
  };
  useEffect(() => {
    if (project)
      run(async () => {
        const data = await refresh();
        if (data.compositions[0]) activate(data.compositions[0]);
      });
  }, [project, refresh]);
  useEffect(() => {
    onDirty(dirty);
  }, [dirty, onDirty]);
  useEffect(() => {
    const listener = (e: BeforeUnloadEvent) => {
      if (dirty) e.preventDefault();
    };
    window.addEventListener("beforeunload", listener);
    return () => window.removeEventListener("beforeunload", listener);
  }, [dirty]);
  useEffect(() => {
    if (!draft || !doc) return;
    const controller = new AbortController(),
      seq = ++previewSequence.current;
    setPreviewing(true);
    setPreviewError("");
    const timer = setTimeout(async () => {
      try {
        const result = await request(`/layout/compositions/${doc.id}/preview`, {
          ...json({ data: draft }),
          signal: controller.signal,
        });
        if (seq === previewSequence.current) {
          setChecks(result.checks);
          setImage(result.image);
        }
      } catch (e) {
        if (!controller.signal.aborted && seq === previewSequence.current) {
          setPreviewError(e instanceof Error ? e.message : "预览失败");
          setImage(null);
        }
      } finally {
        if (seq === previewSequence.current) setPreviewing(false);
      }
    }, 450);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [draft, doc?.id]);
  const poll = useCallback(async () => {
    const list: Job[] = await request(`/layout/projects/${project}/exports`);
    setJobs(list);
    for (const job of list.filter((j) => j.status === "succeeded"))
      if (!artifactCache.current[job.id])
        artifactCache.current[job.id] = await request(
          `/layout/exports/${job.id}/artifacts`,
        );
    setArtifacts({ ...artifactCache.current });
  }, [project]);
  useEffect(() => {
    if (!project) return;
    let active = true;
    const tick = () =>
      poll().catch((e) => {
        if (active)
          setError(e instanceof Error ? e.message : "导出状态获取失败");
      });
    tick();
    const timer = setInterval(tick, 2500);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [poll, project]);
  const commit = (next: Composition, review = false) => {
    if (!draft) return;
    if (!review) {
      const changedPaper =
        draft.paper_width !== next.paper_width ||
        draft.paper_height !== next.paper_height ||
        draft.border !== next.border;
      const signature = (value: Composition, id: string) =>
        JSON.stringify({
          global: {
            breakouts: value.breakouts?.map((v) => ({
              ...v,
              face_checked: undefined,
            })),
            balloons: value.balloons.filter((v) => v.placement === "page"),
            sfx: value.sfx.filter((v) => v.placement === "page"),
          },
          frame: value.frames
            .filter((f) => f.id === id)
            .map((f) => ({ ...f, face_checked: undefined, locked: undefined })),
          balloons: value.balloons
            .filter(
              (b) =>
                b.panel_id === value.frames.find((f) => f.id === id)?.panel_id,
            )
            .map((b) => ({ ...b, locked: undefined })),
          sfx: value.sfx.filter(
            (s) =>
              s.panel_id === value.frames.find((f) => f.id === id)?.panel_id,
          ),
        });
      next.breakouts?.forEach((v) => {
        const old = draft.breakouts?.find((q) => q.id === v.id);
        if (
          JSON.stringify({ ...old, face_checked: undefined }) !==
          JSON.stringify({ ...v, face_checked: undefined })
        )
          v.face_checked = false;
      });
      next.frames.forEach((f) => {
        if (changedPaper || signature(draft, f.id) !== signature(next, f.id))
          f.face_checked = false;
      });
      next.warnings_acknowledged = false;
    }
    if (JSON.stringify(next) === JSON.stringify(draft)) return;
    setPast((v) => [...v.slice(-39), structuredClone(draft)]);
    setFuture([]);
    setDraft(next);
  };
  const edit = (fn: (d: Composition) => void, review = false) => {
    if (!draft) return;
    const next = structuredClone(draft);
    fn(next);
    commit(next, review);
  };
  const switchDoc = (next: Doc) => {
    if (dirty && !window.confirm("当前页面有未保存修改，放弃这些修改并切换？"))
      return;
    activate(next);
  };
  const select = (s: Selection) => {
    setSelection(s);
  };
  const statuses: Record<string, string> = {
    queued: "排队中",
    running: "正在导出",
    succeeded: "导出完成",
    failed: "失败",
    interrupted: "已中断",
    cancelled: "已取消",
  };
  if (!project)
    return (
      <section className="surface">
        <h2>先选择一个项目</h2>
        <p>完成分镜和画格图片后，即可开始页面排版。</p>
      </section>
    );
  return (
    <div className="page-workbench">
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
      <div className="page-create surface">
        <label>
          新建排版方式
          <select
            aria-label="新建排版方式"
            value={createTemplate}
            onChange={(e) =>
              setCreateTemplate(e.target.value as "grid" | "webtoon")
            }
          >
            <option value="grid">纸页网格</option>
            <option value="webtoon">手机竖屏长条（自动高度）</option>
          </select>
        </label>
        <label>
          分镜页面
          <select
            aria-label="分镜页面"
            value={pageId}
            onChange={(e) => setPageId(e.target.value)}
          >
            <option value="">先完成一页分镜和采用图片</option>
            {pages.map((p) => (
              <option key={p.id} value={p.id}>
                {p.data.title}
              </option>
            ))}
          </select>
        </label>
        <button
          className="primary"
          disabled={busy || !pageId}
          onClick={() =>
            run(async () => {
              if (dirty && !window.confirm("当前草稿未保存，放弃并新建排版？"))
                return;
              const next = await request(
                `/layout/pages/${pageId}/compositions`,
                json({
                  template: createTemplate,
                  title:
                    pages.find((p) => p.id === pageId)?.data.title ||
                    "漫画排版",
                }),
              );
              await refresh();
              activate(next);
              setNotice("已导入当前采用图片和对白，原分镜与原图保持不变。");
            })
          }
        >
          <Plus size={16} />
          新建此页排版
        </button>
        <button
          disabled={busy}
          onClick={() =>
            run(async () => {
              await refresh();
              setNotice("列表已刷新，当前未保存草稿保留。");
            })
          }
        >
          <RefreshCw size={16} />
          刷新列表
        </button>
      </div>
      <FontLibrary
        key={project}
        fonts={fonts}
        defaultFont={projectFont}
        dirty={dirty || busy}
        onFonts={setFonts}
        onApply={async (fontId) => {
          if (dirtyLatest.current) throw new Error("请先保存当前草稿");
          await request(
            `/layout/projects/${project}/dialogue-font`,
            json({
              font_id: fontId,
              expected_revisions: Object.fromEntries(
                docs.map((d) => [d.id, d.revision]),
              ),
            }),
          );
          const list = await refresh();
          const current = list.compositions.find((d) => d.id === doc?.id);
          if (current && !dirtyLatest.current) activate(current);
          else if (dirtyLatest.current)
            throw new Error(
              "字体已同步，当前草稿已保留；请重新载入后合并修改。",
            );
        }}
      />
      {!doc || !draft ? (
        <section className="surface empty">
          <h2>把画格排成一页漫画</h2>
          <p>
            从已有分镜页创建排版。每格需要一张采用图片，文字将作为独立气泡导入。
          </p>
          <p>不调用模型，不会生成占位成品。</p>
        </section>
      ) : (
        <>
          <div className="page-toolbar surface">
            <strong>
              {draft.title}{" "}
              <span className="tag">
                修订 {doc.revision} · {dirty ? "未保存" : "已保存"}
              </span>
            </strong>
            <div className="actions">
              <button
                className="primary"
                disabled={busy || !dirty}
                onClick={() =>
                  run(async () => {
                    const saved: Doc = await request(
                      `/layout/compositions/${doc.id}`,
                      json(
                        { expected_revision: doc.revision, data: draft },
                        "PUT",
                      ),
                    );
                    setDoc(saved);
                    setDraft(structuredClone(saved.data));
                    await refresh();
                    setNotice("排版已保存为新修订，其他画格与原图未修改。");
                  })
                }
              >
                <Save size={16} />
                保存排版
              </button>
              <button
                disabled={!past.length}
                onClick={() => {
                  const prev = past[past.length - 1];
                  setPast(past.slice(0, -1));
                  setFuture([structuredClone(draft), ...future]);
                  setDraft(prev);
                }}
              >
                <Undo2 size={16} />
                撤销
              </button>
              <button
                disabled={!future.length}
                onClick={() => {
                  setPast([...past, structuredClone(draft)]);
                  setDraft(future[0]);
                  setFuture(future.slice(1));
                }}
              >
                <Redo2 size={16} />
                重做
              </button>
              <button
                onClick={() => {
                  setSelection(null);
                  setTab("inspector");
                }}
              >
                页面属性
              </button>
              <button
                disabled={busy || dirty}
                onClick={() =>
                  run(async () => {
                    const next = await request(
                      `/layout/compositions/${doc.id}/duplicate?expected_revision=${doc.revision}`,
                      json({}),
                    );
                    await refresh();
                    activate(next);
                    setNotice("已复制为独立排版变体。");
                  })
                }
              >
                复制排版
              </button>
            </div>
          </div>
          {docs.find((v) => v.id === doc.id)?.revision !== doc.revision && (
            <div className="message error">
              服务器已有新修订，当前草稿不会覆盖它。
              <button
                onClick={() =>
                  run(async () => {
                    if (!dirty || window.confirm("放弃草稿并重新载入？"))
                      activate(await request(`/layout/compositions/${doc.id}`));
                  })
                }
              >
                重新载入此页
              </button>
            </div>
          )}
          <nav className="page-mobile-tabs" aria-label="排版工作区">
            <button
              aria-pressed={tab === "canvas"}
              onClick={() => setTab("canvas")}
            >
              页面画布
            </button>
            <button
              aria-pressed={tab === "inspector"}
              onClick={() => setTab("inspector")}
            >
              属性与文字
            </button>
          </nav>
          <div className={"page-editor tab-" + tab}>
            <aside className="page-filmstrip">
              <h2>排版页面</h2>
              {docs.map((v, i) => (
                <button
                  key={v.id}
                  className={"page-thumb " + (v.id === doc.id ? "active" : "")}
                  onClick={() => switchDoc(v)}
                >
                  <img
                    src={
                      API +
                      `/layout/compositions/${v.id}/thumbnail?revision=${v.revision}`
                    }
                    alt={"排版页 " + (i + 1)}
                    loading="lazy"
                  />
                  <span>
                    {i + 1}. {v.data.title}
                  </span>
                  <small>修订 {v.revision}</small>
                </button>
              ))}
            </aside>
            <section className="page-stage">
              <div className="page-stage-toolbar">
                <label>
                  分格模板
                  <select
                    aria-label="分格模板"
                    value={draft.template}
                    onChange={(e) =>
                      edit((v) => {
                        v.template = e.target.value as Composition["template"];
                      })
                    }
                  >
                    <option value="grid">均衡网格</option>
                    <option value="strips">上下条带</option>
                    <option value="hero-first">首格重点</option>
                    <option value="hero-last">末格重点</option>
                    <option value="diagonal">斜切多边形</option>
                    <option value="webtoon">手机竖屏长条（自动高度）</option>
                  </select>
                </label>
                <button
                  disabled={busy}
                  onClick={() =>
                    run(async () => {
                      const result = await request(
                        `/layout/compositions/${doc.id}/arrange`,
                        json({ data: draft, target: "frames" }),
                      );
                      commit(result.data);
                      if (result.data.layout_profile === "mobile") {
                        setZoom(100);
                        setDpi(150);
                      }
                      setNotice(result.notes.join(" "));
                    })
                  }
                >
                  应用分格草稿
                </button>
                <button
                  disabled={busy}
                  onClick={() =>
                    run(async () => {
                      const result = await request(
                        `/layout/compositions/${doc.id}/arrange`,
                        json({ data: draft, target: "balloons" }),
                      );
                      commit(result.data);
                      setNotice(
                        "气泡已尝试避开保护区；无位置的气泡会标为待手动放置。",
                      );
                    })
                  }
                >
                  自动放置未锁定气泡
                </button>
                <label>
                  画布缩放
                  <input
                    type="range"
                    min={40}
                    max={180}
                    step={5}
                    value={zoom}
                    onChange={(e) => setZoom(Number(e.target.value))}
                  />
                  <span>{zoom}%</span>
                </label>
                <button onClick={() => setZoom(100)}>适配宽度</button>
                <button
                  onClick={() => {
                    const width =
                      document.querySelector(".page-canvas-scroll")
                        ?.clientWidth || 600;
                    const target = Math.min(
                      860,
                      Math.max(300, window.innerHeight - 220),
                    );
                    setZoom(
                      Math.max(
                        40,
                        Math.min(
                          100,
                          Math.floor(
                            (target /
                              ((width * draft.paper_height) /
                                draft.paper_width)) *
                              100,
                          ),
                        ),
                      ),
                    );
                  }}
                >
                  适配整页
                </button>
              </div>
              <p className="hint page-preview-state" role="status">
                {mode === "region"
                  ? "保护区模式：在选中画格的原图区域拖动框选。"
                  : previewing
                    ? "正在更新规范预览…"
                    : "预览由本地排版器生成。拖动时显示轮廓，松手后更新画面。"}{" "}
                {previewError && "预览未更新：" + previewError}
              </p>
              <Canvas
                data={draft}
                image={image}
                selection={selection}
                select={select}
                commit={commit}
                zoom={zoom}
                mode={mode}
                endRegion={() => setMode("select")}
                assets={assets}
                outputs={outputs}
              />
              <p className="hint">
                点击格位或文字层编辑；方向键移动，Shift＋方向键加速；右侧坐标可精确调整。框选保护区不会识别人脸。
              </p>
            </section>
            <div className="page-inspector-stack">
              <GeometryInspector
                project={project}
                data={draft}
                selection={selection}
                documentId={doc.id}
                edit={edit}
                select={select}
              />
              <Inspector
                data={draft}
                selection={selection}
                fonts={fonts}
                outputs={outputs}
                panels={panels}
                people={people}
                edit={edit}
                select={select}
                protect={() => {
                  const f = selectedFrame(draft, selection);
                  if (f) {
                    setSelection({ kind: "frame", id: f.id });
                    setMode("region");
                    setTab("canvas");
                  }
                }}
              />
            </div>
          </div>
          <section className="surface page-checks">
            <div className="section-heading">
              <h2>页面预检与确认</h2>
              <span className="tag">
                {checks.errors.length} 个阻止项 · {checks.warnings.length}{" "}
                个提示
              </span>
            </div>
            {previewError && <p className="message error">{previewError}</p>}
            {checks.errors.map((v, i) => (
              <p className="message error" key={"e" + i}>
                {v.message}
              </p>
            ))}
            {checks.warnings.map((v, i) => (
              <p className="hint" key={"w" + i}>
                {v.message}
              </p>
            ))}
            {!checks.errors.length && !checks.warnings.length && (
              <p>已完成技术预检；画面质量仍需人工核对。</p>
            )}
            <label className="inline-check">
              <input
                type="checkbox"
                checked={draft.warnings_acknowledged}
                onChange={(e) =>
                  edit((v) => {
                    v.warnings_acknowledged = e.target.checked;
                  }, true)
                }
              />
              我已核对页面提示、历史图片和阅读顺序
            </label>
            <p className="hint">
              缺字、溢出、缺图、哈希不符、保护区冲突会阻止成品导出。每个有文字的画格还需在属性中确认脸部/道具。自动重绘保持关闭。
            </p>
          </section>
          <section className="surface">
            <div className="section-heading">
              <h2>排版修订记录</h2>
              <button
                disabled={busy}
                onClick={() =>
                  run(async () => {
                    setHistory(
                      await request(`/layout/compositions/${doc.id}/history`),
                    );
                  })
                }
              >
                查看排版历史
              </button>
            </div>
            {history.map((v) => (
              <button
                key={v.revision}
                disabled={v.revision === doc.revision}
                onClick={() => {
                  commit(structuredClone(v.data));
                  setNotice(
                    `已载入修订 ${v.revision} 为草稿，保存将创建新修订。`,
                  );
                }}
              >
                载入修订 {v.revision} 为草稿
              </button>
            ))}
          </section>
        </>
      )}
      <section className="surface page-export">
        <div className="section-heading">
          <h2>导出 PNG / PDF</h2>
          <span className="tag">固定修订 · 本地 CPU</span>
        </div>
        <p className="hint">
          PDF 使用与 PNG
          相同的页面图，文字不可搜索；可编辑内容保留在排版原稿。提高 DPI
          不会增加原图细节。
        </p>
        <div className="page-export-order">
          {docs.map((v) => (
            <label key={v.id} className="inline-check">
              <input
                type="checkbox"
                checked={selectedExports.includes(v.id)}
                onChange={(e) =>
                  setSelectedExports(
                    e.target.checked
                      ? [...selectedExports, v.id]
                      : selectedExports.filter((id) => id !== v.id),
                  )
                }
              />
              {v.data.title} · 修订 {v.revision}
            </label>
          ))}
        </div>
        <ol className="page-export-selected">
          {selectedExports
            .filter((id) => docs.some((v) => v.id === id))
            .map((id, i) => (
              <li key={id}>
                {docs.find((v) => v.id === id)?.data.title}
                <button
                  disabled={i === 0}
                  onClick={() => {
                    const next = [...selectedExports];
                    [next[i], next[i - 1]] = [next[i - 1], next[i]];
                    setSelectedExports(next);
                  }}
                >
                  导出页前移
                </button>
                <button
                  disabled={i === selectedExports.length - 1}
                  onClick={() => {
                    const next = [...selectedExports];
                    [next[i], next[i + 1]] = [next[i + 1], next[i]];
                    setSelectedExports(next);
                  }}
                >
                  导出页后移
                </button>
              </li>
            ))}
        </ol>
        {draft?.layout_profile === "mobile" && (
          <p className="hint">
            手机竖屏按分镜顺序纵向阅读。建议 150 DPI；每页最多 16
            格，更多内容可另建页面后合并
            PDF。重新排格后请核对气泡、指定文字和出框层。
          </p>
        )}
        <div className="page-two-fields">
          <label>
            导出格式
            <select
              aria-label="导出格式"
              value={format}
              onChange={(e) => setFormat(e.target.value as "png" | "pdf")}
            >
              <option value="png">PNG 页面与 ZIP</option>
              <option value="pdf">多页 PDF、PNG 与 ZIP</option>
            </select>
          </label>
          <label>
            输出 DPI
            <input
              type="number"
              min={72}
              max={400}
              value={dpi}
              onChange={(e) => setDpi(Number(e.target.value))}
            />
          </label>
        </div>
        <button
          className="primary"
          disabled={
            busy ||
            dirty ||
            !selectedExports.length ||
            selectedExports.length > 10 ||
            previewing
          }
          onClick={() =>
            run(async () => {
              await request(
                `/layout/projects/${project}/exports`,
                json({
                  format,
                  dpi,
                  selections: selectedExports.map((id) => ({
                    id,
                    revision: docs.find((v) => v.id === id)!.revision,
                  })),
                }),
              );
              await poll();
              setNotice(
                "已冻结所选排版修订并排队导出；后续编辑不会改变此任务。",
              );
            })
          }
        >
          <Download size={16} />
          导出所选页面
        </button>
        {dirty && <p className="hint">先保存当前排版，再提交导出。</p>}
        <div className="page-export-jobs">
          {jobs.map((j) => (
            <article key={j.id}>
              <div className="section-heading">
                <strong>
                  {statuses[j.status] || j.status} · {j.id.slice(0, 8)}
                </strong>
                {[
                  "queued",
                  "running",
                  "failed",
                  "interrupted",
                  "cancelled",
                ].includes(j.status) && (
                  <button
                    onClick={() =>
                      run(async () => {
                        await request(
                          `/jobs/${j.id}/${["queued", "running"].includes(j.status) ? "cancel" : "retry"}`,
                          json({}),
                        );
                        await poll();
                      })
                    }
                  >
                    {["queued", "running"].includes(j.status)
                      ? "取消此导出"
                      : "恢复此导出"}
                  </button>
                )}
              </div>
              {j.progress && (
                <p className="hint">
                  {JSON.parse(j.progress).stage === "page_render"
                    ? `已完成 ${JSON.parse(j.progress).completed}/${JSON.parse(j.progress).total} 页`
                    : JSON.parse(j.progress).stage === "pdf_assembly"
                      ? "正在装订 PDF"
                      : j.status === "succeeded"
                        ? "文件已完成，可下载"
                        : ""}
                </p>
              )}
              {j.error && <p className="message error">{j.error}</p>}
              <div className="actions">
                {(artifacts[j.id] || []).map((a) => (
                  <a
                    className="page-download"
                    key={a.id}
                    href={API + "/layout/artifacts/" + a.id}
                  >
                    {a.filename} · {(a.size / 1024 / 1024).toFixed(1)} MB
                  </a>
                ))}
              </div>
            </article>
          ))}
        </div>
      </section>
    </div>
  );
}
