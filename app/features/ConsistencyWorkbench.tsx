"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { Check, Save, ScanEye, Scissors, RefreshCw } from "lucide-react";
import { API, json, request } from "../lib/api";

type Role =
  | "identity_face"
  | "identity_body"
  | "outfit"
  | "style"
  | "composition"
  | "prop";
const roles: Record<Role, string> = {
  identity_face: "人物脸部",
  identity_body: "人物体型",
  outfit: "服装",
  style: "画风",
  composition: "构图",
  prop: "道具",
};
type Box = [number, number, number, number];
type Asset = {
  id: string;
  entity_id: string;
  kind: string;
  owner_revision: number;
  profile_revision: number;
  owner_data: { name?: string; character_id?: string };
  profile: {
    role: Role;
    view: string;
    confirmed: boolean;
    notes: string;
    derived_from?: { asset_id: string; bbox: Box };
  } | null;
};
type Entity = {
  id: string;
  revision: number;
  kind: string;
  data: Record<string, unknown>;
};
type Panel = Entity & {
  data: {
    panel_id: string;
    page_id: string;
    scene_id: string;
    characters: string[];
    outfit_ids: string[];
    visible_subjects?: Subject[];
    action: string;
    [key: string]: unknown;
  };
};
type Subject = {
  character_id: string;
  outfit_id: string | null;
  visibility: string;
  position: string;
};
type Binding = {
  asset_id: string;
  role: Role;
  source_revision: number;
  character_id?: string;
  outfit_id?: string;
  style_id?: string;
};
type Output = {
  id: string;
  panel_id: string;
  asset_id: string;
  adopted: number;
  metadata: { inputs: { style: { id: string } } };
};
type Report = {
  id: string;
  output_id: string;
  status: string;
  stale: boolean;
  data: {
    elapsed_seconds: number;
    context: {
      references: { id: string }[];
      neighbors: { id: string; asset_id: string }[];
    };
    issues: {
      category: string;
      status: string;
      observed: string;
      expected: string;
      suggestion: string;
      evidence_ids: string[];
    }[];
  };
};
const statuses: Record<string, string> = {
  pass: "请求维度通过",
  warn: "建议复核",
  fail: "发现问题",
  unknown: "未知 / 未判断",
  spec_conflict: "分镜规范冲突",
};
const categories: Record<string, string> = {
  prop: "道具内容",
  outfit: "服装归属",
  visibility: "人脸可见性（保守标未知）",
  composition: "构图/姿态（未通过生产验证）",
  style_context: "光线与页内风格",
  identity: "身份（未校准）",
  style_adherence: "指定画风遵循（未校准）",
  anatomy: "解剖（未校准）",
  continuity: "连续性（未校准）",
};

function RegionPicker({
  src,
  box,
  onChange,
  label,
}: {
  src: string;
  box: Box;
  onChange: (v: Box) => void;
  label: string;
}) {
  const start = useRef<[number, number] | null>(null);
  const point = (
    event: React.PointerEvent<HTMLDivElement>,
  ): [number, number] => {
    const r = event.currentTarget.getBoundingClientRect();
    return [
      Math.max(0, Math.min(1, (event.clientX - r.left) / r.width)),
      Math.max(0, Math.min(1, (event.clientY - r.top) / r.height)),
    ];
  };
  return (
    <div className="region-picker">
      <p className="hint">
        拖动框选 {label}，或用下方坐标输入。坐标为相对原图的 0—1 范围。
      </p>
      <div
        className="region-image"
        onPointerDown={(e) => {
          start.current = point(e);
          e.currentTarget.setPointerCapture(e.pointerId);
        }}
        onPointerMove={(e) => {
          if (start.current) {
            const end = point(e);
            onChange([
              Math.min(start.current[0], end[0]),
              Math.min(start.current[1], end[1]),
              Math.max(start.current[0], end[0]),
              Math.max(start.current[1], end[1]),
            ]);
          }
        }}
        onPointerUp={() => {
          start.current = null;
        }}
        onPointerCancel={() => {
          start.current = null;
        }}
      >
        <img src={src} alt={label + "原图"} draggable={false} />
        <span
          className="region-box"
          style={{
            left: box[0] * 100 + "%",
            top: box[1] * 100 + "%",
            width: (box[2] - box[0]) * 100 + "%",
            height: (box[3] - box[1]) * 100 + "%",
          }}
        />
      </div>
      <div className="coordinates">
        {["左 x", "上 y", "右 x", "下 y"].map((text, i) => (
          <label key={text}>
            {label + " " + text}
            <input
              type="number"
              min={0}
              max={1}
              step={0.01}
              value={Number(box[i].toFixed(3))}
              onChange={(e) => {
                const next = [...box] as Box;
                next[i] = Number(e.target.value);
                onChange(next);
              }}
            />
          </label>
        ))}
      </div>
    </div>
  );
}

export default function ConsistencyWorkbench({
  project,
  onDirty,
}: {
  project: string;
  onDirty: (v: boolean) => void;
}) {
  const [assets, setAssets] = useState<Asset[]>([]),
    [people, setPeople] = useState<Entity[]>([]),
    [outfits, setOutfits] = useState<Entity[]>([]),
    [styles, setStyles] = useState<Entity[]>([]),
    [panels, setPanels] = useState<Panel[]>([]),
    [outputs, setOutputs] = useState<Output[]>([]),
    [reports, setReports] = useState<Report[]>([]),
    [proposals, setProposals] = useState<Entity[]>([]);
  const [selected, setSelected] = useState(""),
    [panelId, setPanelId] = useState(""),
    [styleId, setStyleId] = useState(""),
    [outputId, setOutputId] = useState("");
  const [role, setRole] = useState<Role>("identity_face"),
    [view, setView] = useState("other"),
    [confirmed, setConfirmed] = useState(false),
    [notes, setNotes] = useState(""),
    [profileDirty, setProfileDirty] = useState(false),
    [subjectDirty, setSubjectDirty] = useState(false),
    [profileRevision, setProfileRevision] = useState(0),
    [crop, setCrop] = useState<Box>([0, 0, 1, 1]),
    [target, setTarget] = useState("");
  const [chosen, setChosen] = useState<string[]>([]),
    [preview, setPreview] = useState<{
      references: { id: string; slot: number; role: Role }[];
      condition_prompt: string;
    } | null>(null),
    [subjects, setSubjects] = useState<Subject[]>([]),
    [subjectRevision, setSubjectRevision] = useState(0);
  const [policy, setPolicy] = useState({
      revision: 0,
      data: { model: "", auto_redraw: false },
    }),
    [model, setModel] = useState(""),
    [auto, setAuto] = useState(false),
    [qualified, setQualified] = useState<
      {
        model: string;
        visual_checks: number;
        matched: number;
        protocol: string;
      }[]
    >([]);
  const [requested, setRequested] = useState([
      "prop",
      "outfit",
      "visibility",
      "composition",
      "style_context",
    ]),
    [region, setRegion] = useState<Box>([0, 0, 1, 1]),
    [useRegion, setUseRegion] = useState(false),
    [regionName, setRegionName] = useState("目标人物服装"),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const [decisions, setDecisions] = useState<
    { report_id: string; decision: string; note: string }[]
  >([]);
  const [decisionNotes, setDecisionNotes] = useState<Record<string, string>>(
    {},
  );
  const [proposalDrafts, setProposalDrafts] = useState<Record<string, string>>(
    {},
  );
  const [proposalDirty, setProposalDirty] = useState<Record<string, boolean>>(
    {},
  );
  const [proposalConfirm, setProposalConfirm] = useState<
    Record<string, boolean>
  >({});
  const asset = assets.find((a) => a.id === selected),
    panel = panels.find((p) => p.id === panelId),
    output = outputs.find((o) => o.id === outputId);
  const dirty =
    Object.values(proposalDirty).some(Boolean) ||
    profileDirty ||
    subjectDirty ||
    model !== policy.data.model ||
    auto !== policy.data.auto_redraw;
  const [fixedStyle, setFixedStyle] = useState("");
  const reload = useCallback(async () => {
    if (!project) return;
    const [a, s, p, r, cal] = await Promise.all([
      request(`/consistency/projects/${project}/references`),
      request(`/production/projects/${project}/state`),
      request(`/review/projects/${project}/policy`),
      request(`/review/projects/${project}/reports`),
      request("/review/calibration"),
    ]);
    const [c, o, st] = await Promise.all([
      request(`/projects/${project}/entities/character`),
      request(`/projects/${project}/entities/outfit`),
      request(`/projects/${project}/entities/style`),
    ]);
    setAssets(a);
    setPanels(s.panel);
    setOutputs(s.outputs);
    setProposals(s.style_proposal || []);
    setPeople(c);
    setOutfits(o);
    setStyles(st);
    setReports(r.reports);
    setDecisions(r.decisions);
    setQualified(cal.qualified);
    setPolicy(p);
    setSelected((old) =>
      a.some((x: Asset) => x.id === old) ? old : a[0]?.id || "",
    );
    setPanelId((old) => old || s.panel[0]?.id || "");
    setFixedStyle(s.style_binding?.binding?.style_id || "");
    setStyleId(
      (old) => s.style_binding?.binding?.style_id || old || st[0]?.id || "",
    );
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
    run(reload);
  }, [reload]);
  useEffect(() => {
    setModel(policy.data.model);
    setAuto(policy.data.auto_redraw);
  }, [policy.revision, policy.data.model, policy.data.auto_redraw]);
  useEffect(() => {
    if (asset) {
      setRole(
        asset.profile?.role ||
          (asset.kind === "style"
            ? "style"
            : asset.kind === "outfit"
              ? "outfit"
              : asset.kind === "character"
                ? "identity_face"
                : "prop"),
      );
      setView(asset.profile?.view || "other");
      setConfirmed(asset.profile?.confirmed || false);
      setNotes(asset.profile?.notes || "");
      setTarget(asset.entity_id);
      setCrop([0, 0, 1, 1]);
      setProfileDirty(false);
      setProfileRevision(asset.profile_revision);
    }
  }, [selected]);
  useEffect(() => {
    if (panel) {
      setSubjects(
        panel.data.visible_subjects?.length
          ? panel.data.visible_subjects
          : panel.data.characters.map((id) => ({
              character_id: id,
              outfit_id: null,
              visibility: "full",
              position: "",
            })),
      );
      setSubjectRevision(panel.revision);
      setOutputId(
        outputs.find((o) => o.panel_id === panel.id && o.adopted)?.id || "",
      );
      setChosen([]);
      setPreview(null);
      setUseRegion(false);
    }
  }, [panelId]);
  useEffect(() => onDirty(dirty), [dirty, onDirty]);
  const binding = (a: Asset): Binding => ({
    asset_id: a.id,
    role: a.profile!.role,
    source_revision: a.owner_revision,
    ...(a.profile!.role.startsWith("identity_")
      ? { character_id: a.entity_id }
      : a.profile!.role === "outfit"
        ? { outfit_id: a.entity_id, character_id: a.owner_data.character_id }
        : a.profile!.role === "style"
          ? { style_id: a.entity_id }
          : {}),
  });
  const bindingList = chosen
    .map((id) => assets.find((a) => a.id === id))
    .filter((a): a is Asset => !!a && !!a.profile?.confirmed)
    .map(binding);
  const panelOutputs = outputs.filter((o) => o.panel_id === panelId);
  if (!project)
    return (
      <section className="empty">
        <h2>先选择一个项目</h2>
        <p>参考与审核记录会独立保存在当前项目。</p>
      </section>
    );
  return (
    <div className="consistency-workbench">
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
      <section className="surface">
        <div className="section-heading">
          <h2>本地审核策略</h2>
          <button disabled={busy} onClick={() => run(reload)}>
            <RefreshCw size={16} />
            刷新资料与报告
          </button>
        </div>
        <p className="hint">
          仅为经过小样本校准的辅助判断。服装需要整图＋目标区域；身份、解剖和指定画风遵循仍需人工复核。不会给出单一“审美分”。
        </p>
        <div className="fields">
          <label>
            已校准的本机模型
            <select value={model} onChange={(e) => setModel(e.target.value)}>
              <option value="">选择审核模型</option>
              {qualified.map((m) => (
                <option key={m.model} value={m.model}>
                  {m.model} · {m.matched}/{m.visual_checks} 小样本 ·{" "}
                  {m.protocol}
                </option>
              ))}
            </select>
          </label>
          <label className="inline-check">
            <input
              type="checkbox"
              checked={auto}
              disabled
              onChange={(e) => setAuto(e.target.checked)}
            />
            自动重绘（默认关闭，尚未开放）
          </label>
        </div>
        <p className="hint">
          生产审核仍有误报，暂不开放自动重绘；人工核对后可使用单格修复。每条修复链最多一次、每页最多两次，存在未知项或规范冲突即停止，新图不自动采用。
        </p>
        <button
          disabled={busy || !model}
          className="primary"
          onClick={() =>
            run(async () => {
              const result = await request(
                `/review/projects/${project}/policy`,
                json(
                  {
                    expected_revision: policy.revision,
                    model,
                    auto_redraw: auto,
                  },
                  "PUT",
                ),
              );
              setPolicy(result);
              setNotice("审核策略已保存；变更前的报告将标为待复核。");
            })
          }
        >
          <Save size={16} />
          保存审核策略
        </button>
      </section>
      <section className="surface">
        <div className="section-heading">
          <h2>参考资料用途与非破坏裁剪</h2>
          <span className="tag">不改原图</span>
        </div>
        <label>
          选择参考资料
          <select
            value={selected}
            onChange={(e) => {
              if (!dirty || window.confirm("放弃未保存的用途标注？"))
                setSelected(e.target.value);
            }}
          >
            <option value="">先上传人物或画风参考图</option>
            {assets.map((a) => (
              <option key={a.id} value={a.id}>
                {a.owner_data.name || a.kind} ·{" "}
                {a.profile?.confirmed ? roles[a.profile.role] : "用途未确认"} ·{" "}
                {a.id.slice(0, 8)}
              </option>
            ))}
          </select>
        </label>
        {asset && (
          <div className="reference-editor">
            <div>
              <RegionPicker
                src={API + "/assets/" + asset.id}
                box={crop}
                onChange={setCrop}
                label="参考裁剪"
              />
              {asset.profile?.derived_from && (
                <p className="hint">
                  派生自 {asset.profile.derived_from.asset_id.slice(0, 8)}
                  ，原图和裁剪坐标已记录。
                </p>
              )}
            </div>
            <div>
              <div className="fields">
                <label>
                  这张图的用途
                  <select
                    value={role}
                    onChange={(e) => {
                      setRole(e.target.value as Role);
                      setProfileDirty(true);
                    }}
                  >
                    {Object.entries(roles).map(([k, v]) => (
                      <option key={k} value={k}>
                        {v}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  参考视角
                  <select
                    value={view}
                    onChange={(e) => {
                      setView(e.target.value);
                      setProfileDirty(true);
                    }}
                  >
                    {[
                      ["front", "正面"],
                      ["side", "侧面"],
                      ["back", "背面"],
                      ["detail", "细节"],
                      ["sheet", "设定表"],
                      ["other", "其他"],
                    ].map(([k, v]) => (
                      <option key={k} value={k}>
                        {v}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <label>
                使用说明
                <textarea
                  value={notes}
                  onChange={(e) => {
                    setNotes(e.target.value);
                    setProfileDirty(true);
                  }}
                  rows={3}
                />
              </label>
              <label className="inline-check">
                <input
                  type="checkbox"
                  checked={confirmed}
                  onChange={(e) => {
                    setConfirmed(e.target.checked);
                    setProfileDirty(true);
                  }}
                />
                我已核对图像与归属，确认此用途
              </label>
              <button
                disabled={busy}
                onClick={() =>
                  run(async () => {
                    await request(
                      `/consistency/assets/${asset.id}/profile`,
                      json(
                        {
                          expected_revision: profileRevision,
                          role,
                          view,
                          confirmed,
                          notes,
                        },
                        "PUT",
                      ),
                    );
                    setProfileDirty(false);
                    setProfileRevision(profileRevision + 1);
                    await reload();
                    setNotice("参考用途已保存；既有审核将检查其版本变化。");
                  })
                }
              >
                保存用途标注
              </button>
              <h3>将框选区域保存为新参考</h3>
              <label>
                裁剪归属档案
                <select
                  value={target}
                  onChange={(e) => setTarget(e.target.value)}
                >
                  {[...people, ...outfits, ...styles, ...panels].map((e) => (
                    <option key={e.id} value={e.id}>
                      {String(e.data.name || e.data.action || e.kind)} ·{" "}
                      {e.id.slice(0, 6)}
                    </option>
                  ))}
                </select>
              </label>
              <button
                disabled={busy}
                onClick={() =>
                  run(async () => {
                    const created = await request(
                      `/consistency/assets/${asset.id}/crop`,
                      json({ bbox: crop, target_entity_id: target }),
                    );
                    await reload();
                    setSelected(created.id);
                    setNotice("裁剪图已保存为新资产，请确认它的用途。");
                  })
                }
              >
                <Scissors size={16} />
                保存裁剪副本
              </button>
              {asset.kind === "style" && (
                <button
                  disabled={busy || !policy.data.model}
                  onClick={() =>
                    run(async () => {
                      await request(
                        `/review/styles/${asset.entity_id}/extract?asset_id=${asset.id}`,
                        json({}),
                      );
                      setNotice(
                        "画风提取已排队；结果仅为待确认草稿，请稍后刷新。",
                      );
                    })
                  }
                >
                  提取画风草稿
                </button>
              )}
            </div>
          </div>
        )}
        {proposals.map((p) => (
          <details key={p.id}>
            <summary>待确认画风草稿 · {p.id.slice(0, 8)}</summary>
            <pre>{JSON.stringify(p.data.draft, null, 2)}</pre>
            <p className="hint">
              提取可能夹带人物服装或特定场景。请先修订以下
              Profile，保留可复用的画风属性。
            </p>
            <label>
              画风草稿 JSON
              <textarea
                rows={16}
                value={
                  proposalDrafts[p.id] ??
                  JSON.stringify(
                    (p.data.draft as { profile: unknown }).profile,
                    null,
                    2,
                  )
                }
                onChange={(e) => {
                  setProposalDirty({ ...proposalDirty, [p.id]: true });
                  setProposalDrafts({
                    ...proposalDrafts,
                    [p.id]: e.target.value,
                  });
                }}
              />
            </label>
            <label className="inline-check">
              <input
                type="checkbox"
                checked={proposalConfirm[p.id] || false}
                onChange={(e) =>
                  setProposalConfirm({
                    ...proposalConfirm,
                    [p.id]: e.target.checked,
                  })
                }
              />
              我已去除具体人物身份、服装与场景绑定
            </label>
            <button
              disabled={
                busy ||
                !proposalConfirm[p.id] ||
                styles.find((s) => s.id === p.data.style_id)?.revision !==
                  p.data.source_revision
              }
              onClick={() =>
                run(async () => {
                  await request(
                    `/review/style-proposals/${p.id}/apply?expected_revision=${p.data.source_revision}`,
                    json({
                      profile: JSON.parse(
                        proposalDrafts[p.id] ??
                          JSON.stringify(
                            (p.data.draft as { profile: unknown }).profile,
                          ),
                      ),
                      confirmed_identity_separation:
                        proposalConfirm[p.id] || false,
                    }),
                  );
                  await reload();
                  setProposalDirty({ ...proposalDirty, [p.id]: false });
                  setNotice("已应用画风草稿为新修订，需要重新确认画风。");
                })
              }
            >
              确认应用此草稿
            </button>
          </details>
        ))}
      </section>
      <section className="surface">
        <div className="section-heading">
          <h2>画格人物与多图绑定</h2>
          <span className="tag">共享参考通道 · 无独立权重</span>
        </div>
        <div className="fields">
          <label>
            当前画格
            <select
              value={panelId}
              onChange={(e) => {
                if (
                  !subjectDirty ||
                  window.confirm("放弃未保存的画格人物修改？")
                ) {
                  setSubjectDirty(false);
                  setPanelId(e.target.value);
                }
              }}
            >
              <option value="">先生成分镜</option>
              {panels.map((p, i) => (
                <option key={p.id} value={p.id}>
                  {i + 1}. {p.data.action}
                </option>
              ))}
            </select>
          </label>
          <label>
            本次画风
            <select
              value={styleId}
              disabled={!!fixedStyle}
              onChange={(e) => {
                setStyleId(e.target.value);
                setPreview(null);
              }}
            >
              {styles.map((s) => (
                <option key={s.id} value={s.id}>
                  {String(s.data.name)}
                </option>
              ))}
            </select>
          </label>
        </div>
        {panel && (
          <>
            <p>{panel.data.action}</p>
            <h3>明确可见人物，避免把规范冲突当成多画人物</h3>
            {subjects.map((s, i) => (
              <div className="subject-row" key={s.character_id}>
                <strong>
                  {String(
                    people.find((p) => p.id === s.character_id)?.data.name ||
                      s.character_id,
                  )}
                </strong>
                <label>
                  可见性
                  <select
                    value={s.visibility}
                    onChange={(e) => {
                      setSubjects(
                        subjects.map((v, k) =>
                          k === i ? { ...v, visibility: e.target.value } : v,
                        ),
                      );
                      setSubjectDirty(true);
                    }}
                  >
                    {[
                      ["full", "完整人物"],
                      ["face", "脸部"],
                      ["back", "背影"],
                      ["hands", "仅手部"],
                      ["depiction", "画中人物"],
                      ["offscreen", "画外"],
                    ].map(([k, v]) => (
                      <option key={k} value={k}>
                        {v}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  对应服装
                  <select
                    value={s.outfit_id || ""}
                    onChange={(e) => {
                      setSubjects(
                        subjects.map((v, k) =>
                          k === i
                            ? { ...v, outfit_id: e.target.value || null }
                            : v,
                        ),
                      );
                      setSubjectDirty(true);
                    }}
                  >
                    <option value="">未指定</option>
                    {outfits
                      .filter((o) => o.data.character_id === s.character_id)
                      .map((o) => (
                        <option value={o.id} key={o.id}>
                          {String(o.data.name)}
                        </option>
                      ))}
                  </select>
                </label>
              </div>
            ))}
            <div className="actions">
              <button
                onClick={() => {
                  const mentioned = people.filter((p) =>
                    panel.data.action.includes(String(p.data.name)),
                  );
                  setSubjects([
                    ...subjects,
                    ...mentioned
                      .filter(
                        (p) => !subjects.some((s) => s.character_id === p.id),
                      )
                      .map((p) => ({
                        character_id: p.id,
                        outfit_id: null,
                        visibility: "full",
                        position: "",
                      })),
                  ]);
                  setSubjectDirty(true);
                }}
              >
                补入动作中提到的人物（待确认）
              </button>
              <button
                disabled={busy}
                onClick={() =>
                  run(async () => {
                    const data = {
                      ...panel.data,
                      characters: Array.from(
                        new Set([
                          ...panel.data.characters,
                          ...subjects.map((s) => s.character_id),
                        ]),
                      ),
                      outfit_ids: Array.from(
                        new Set([
                          ...panel.data.outfit_ids,
                          ...subjects.flatMap((s) =>
                            s.outfit_id ? [s.outfit_id] : [],
                          ),
                        ]),
                      ),
                      visible_subjects: subjects,
                    };
                    const updated = await request(
                      `/production/documents/${panel.id}`,
                      json({ expected_revision: subjectRevision, data }, "PUT"),
                    );
                    setSubjectRevision(updated.revision);
                    setSubjectDirty(false);
                    await reload();
                    setNotice(
                      "可见人物已保存为新修订，请在漫画生产中确认分镜。",
                    );
                  })
                }
              >
                保存人物与服装预期
              </button>
            </div>
            <h3>选择已确认的用途参考（最多四张）</h3>
            <div className="reference-picker">
              {assets
                .filter((a) => a.profile?.confirmed)
                .map((a) => (
                  <label key={a.id}>
                    <input
                      type="checkbox"
                      checked={chosen.includes(a.id)}
                      onChange={(e) => {
                        setChosen(
                          e.target.checked
                            ? [...chosen, a.id]
                            : chosen.filter((id) => id !== a.id),
                        );
                        setPreview(null);
                      }}
                    />
                    <img
                      src={API + "/assets/" + a.id}
                      alt={roles[a.profile!.role] + "参考"}
                    />
                    <span>
                      {a.owner_data.name || a.kind} · {roles[a.profile!.role]}
                    </span>
                  </label>
                ))}
            </div>
            <button
              disabled={
                busy || bindingList.length < 1 || bindingList.length > 4
              }
              onClick={() =>
                run(async () => {
                  setPreview(
                    await request(
                      `/consistency/projects/${project}/bindings/preview?panel_id=${panel.id}&style_id=${styleId}`,
                      json(bindingList),
                    ),
                  );
                })
              }
            >
              预览最终参考槽位
            </button>
            {preview && (
              <div className="binding-preview">
                {preview.references.map((r) => (
                  <p key={r.id}>
                    image_{r.slot} · {roles[r.role]} · {r.id.slice(0, 8)}
                  </p>
                ))}
                <pre>{preview.condition_prompt}</pre>
                <button
                  className="primary"
                  disabled={busy || dirty}
                  onClick={() =>
                    run(async () => {
                      await request(
                        `/production/panels/${panel.id}/generate`,
                        json({
                          expected_revision: panel.revision,
                          style_id: styleId,
                          reference_bindings: bindingList,
                          seed: 46000,
                        }),
                      );
                      setNotice("显式绑定的单格任务已排队，其他画格不变。");
                    })
                  }
                >
                  按这些绑定生成此格
                </button>
              </div>
            )}
          </>
        )}
      </section>
      <section className="surface">
        <div className="section-heading">
          <h2>版本审核与证据区域</h2>
          <span className="tag">以当前资料审查 · 历史输入保留</span>
        </div>
        <label>
          审核的图片版本
          <select
            value={outputId}
            onChange={(e) => {
              setOutputId(e.target.value);
              setUseRegion(false);
            }}
          >
            <option value="">选择已有画格输出</option>
            {panelOutputs.map((o, i) => (
              <option key={o.id} value={o.id}>
                {panelOutputs.length - i} ·{" "}
                {o.adopted ? "当前采用" : "历史候选"} · {o.id.slice(0, 8)}
              </option>
            ))}
          </select>
        </label>
        {output && (
          <>
            <RegionPicker
              src={API + "/assets/" + output.asset_id}
              box={region}
              onChange={(b) => {
                setRegion(b);
                setUseRegion(true);
              }}
              label="审核目标区域"
            />
            <label>
              区域对应对象
              <input
                value={regionName}
                onChange={(e) => setRegionName(e.target.value)}
              />
            </label>
            <label className="inline-check">
              <input
                type="checkbox"
                checked={useRegion}
                onChange={(e) => setUseRegion(e.target.checked)}
              />
              将该区域作为服装细节证据
            </label>
            <div className="review-categories">
              {Object.entries(categories).map(([key, label]) => (
                <label className="inline-check" key={key}>
                  <input
                    type="checkbox"
                    checked={requested.includes(key)}
                    onChange={(e) =>
                      setRequested(
                        e.target.checked
                          ? [...requested, key]
                          : requested.filter((v) => v !== key),
                      )
                    }
                  />
                  {label}
                </label>
              ))}
            </div>
            <button
              className="primary"
              disabled={
                busy || !policy.data.model || !requested.length || dirty
              }
              onClick={() =>
                run(async () => {
                  await request(
                    `/review/outputs/${output.id}/run`,
                    json({
                      categories: requested,
                      regions: useRegion ? { [regionName]: region } : {},
                    }),
                  );
                  setNotice(
                    "本地审核已排队；完成后刷新报告，不会把未判断项当成通过。",
                  );
                })
              }
            >
              <ScanEye size={16} />
              运行本地辅助审核
            </button>
          </>
        )}
      </section>
      <section className="surface">
        <div className="section-heading">
          <h2>审核报告与人工处理</h2>
          <span>{reports.length} 份</span>
        </div>
        {!reports.length && (
          <p className="hint">暂无报告。任务完成后刷新查看。</p>
        )}
        {reports.map((r) => (
          <article className="review-report" key={r.id}>
            <div className="section-heading">
              <h3>{statuses[r.status] || r.status}</h3>
              <span
                className={
                  "state " +
                  (r.stale ? "" : r.status === "pass" ? "online" : "")
                }
              >
                {r.stale
                  ? "资料已变化 · 待复核"
                  : "版本 " + r.output_id.slice(0, 8)}
              </span>
            </div>
            <details>
              <summary>展开图片证据对照</summary>
              <div className="review-evidence">
                {[
                  {
                    label: "本次审核图片",
                    asset_id: outputs.find((o) => o.id === r.output_id)
                      ?.asset_id,
                  },
                  ...r.data.context.references.map((a) => ({
                    label: "输入参考 " + a.id.slice(0, 8),
                    asset_id: a.id,
                  })),
                  ...r.data.context.neighbors.slice(0, 1).map((a) => ({
                    label: "相邻采用图 " + a.id.slice(0, 8),
                    asset_id: a.asset_id,
                  })),
                ]
                  .filter((a) => a.asset_id)
                  .map((a, index) => (
                    <figure key={index}>
                      <img src={API + "/assets/" + a.asset_id} alt={a.label} />
                      <figcaption>{a.label}</figcaption>
                    </figure>
                  ))}
              </div>
            </details>
            {r.data.issues.map((i, index) => (
              <div className="review-issue" key={index}>
                <strong>
                  {categories[i.category] || i.category} ·{" "}
                  {statuses[i.status] || i.status}
                </strong>
                <p>预期：{i.expected}</p>
                <p>观察：{i.observed}</p>
                <p className="hint">建议：{i.suggestion}</p>
                <small>证据：{i.evidence_ids.join(" / ")}</small>
              </div>
            ))}
            <p className="hint">
              {r.data.elapsed_seconds} 秒 ·
              小样本协议辅助判断，接受报告不等于证明图像客观正确。
            </p>
            <label>
              人工处理说明
              <textarea
                rows={2}
                maxLength={2000}
                value={decisionNotes[r.id] || ""}
                onChange={(e) =>
                  setDecisionNotes({ ...decisionNotes, [r.id]: e.target.value })
                }
              />
            </label>
            {decisions
              .filter((d) => d.report_id === r.id)
              .map((d, index) => (
                <p className="hint" key={index}>
                  已记录：{d.decision} {d.note}
                </p>
              ))}
            <div className="actions">
              {[
                ["accept", "接受报告"],
                ["reject", "驳回报告"],
                ["manual_review", "标为人工复核"],
              ].map(([decision, label]) => (
                <button
                  key={decision}
                  disabled={busy || (r.stale && decision === "accept")}
                  onClick={() =>
                    run(async () => {
                      await request(
                        `/review/reports/${r.id}/decision`,
                        json({ decision, note: decisionNotes[r.id] || "" }),
                      );
                      await reload();
                      setNotice("人工处理已记录。");
                    })
                  }
                >
                  {label}
                </button>
              ))}
              <button
                disabled={busy || r.stale || r.status !== "fail"}
                onClick={() =>
                  run(async () => {
                    await request(`/review/reports/${r.id}/repair`, json({}));
                    setNotice(
                      "受限修复已排队：新版需要人工选择，不会覆盖原图。",
                    );
                  })
                }
              >
                按建议修复一次
              </button>
            </div>
          </article>
        ))}
      </section>
    </div>
  );
}
