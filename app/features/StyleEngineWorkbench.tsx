"use client";
import { useEffect, useState } from "react";
import { API, request, json } from "../lib/api";
type Pack = {
  id: string;
  favorite?: boolean;
  data: {
    manifest_sha256?: string;
    manifest: {
      name: string;
      workflow_id: string;
      loras: { filename: string; weight: number }[];
      preview_asset_id?: string | null;
    };
    base_model: string;
    verification: string;
    workflow: { name: string; sha256: string };
    files: unknown[];
    compatibility: string;
  };
};
export default function StyleEngineWorkbench({ project }: { project: string }) {
  const [workflow, setWorkflow] = useState("qwen-local"),
    [options, setOptions] = useState<{
      base_model: string;
      loras: string[];
      workflows: { id: string; name: string }[];
    } | null>(null),
    [packages, setPackages] = useState<Pack[]>([]),
    [binding, setBinding] = useState({
      revision: 0,
      package_id: null as string | null,
    });
  const [filename, setFilename] = useState(""),
    [weight, setWeight] = useState(0.6),
    [steps, setSteps] = useState(8),
    [cfg, setCfg] = useState(1),
    [scheduler, setScheduler] = useState("workflow"),
    [sampler, setSampler] = useState("euler"),
    [description, setDescription] = useState(""),
    [baseSource, setBaseSource] = useState(""),
    [baseLicense, setBaseLicense] = useState("unknown"),
    [name, setName] = useState(""),
    [trigger, setTrigger] = useState(""),
    [positive, setPositive] = useState(""),
    [negative, setNegative] = useState(""),
    [license, setLicense] = useState("unknown"),
    [source, setSource] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const [workflowChoices, setWorkflowChoices] = useState<
    { id: string; name: string }[]
  >([]);
  const [previewAsset, setPreviewAsset] = useState("");
  const [informationOnly, setInformationOnly] = useState(false);
  useEffect(() => {
    const ac = new AbortController();
    request("/health", { signal: ac.signal })
      .then((d) => {
        if (!ac.signal.aborted) setInformationOnly(d.information_only);
      })
      .catch(() => {});
    return () => ac.abort();
  }, []);
  const [useReference, setUseReference] = useState(false);
  async function refresh() {
    const d = await request(`/style-engine/projects/${project}/packages`);
    setPackages(d.items);
    setBinding(d.binding);
  }
  useEffect(() => {
    const ac = new AbortController();
    setOptions(null);
    setError("");
    request(
      `/style-engine/projects/${project}/options?workflow_id=${encodeURIComponent(workflow)}`,
      { signal: ac.signal },
    )
      .then((d) => {
        if (!ac.signal.aborted) {
          setOptions(d);
          setWorkflowChoices(d.workflows);
          setFilename("");
        }
      })
      .catch((e) => {
        if (!ac.signal.aborted) setError(e.message);
      });
    return () => ac.abort();
  }, [project, workflow]);
  useEffect(() => {
    let active = true;
    request(`/style-engine/projects/${project}/packages`)
      .then((d) => {
        if (active) {
          setPackages(d.items);
          setBinding(d.binding);
        }
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, [project]);
  async function act(fn: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await fn();
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "画风包操作失败");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="surface style-engine" aria-label="模型画风引擎">
      <h2>模型画风引擎</h2>
      {binding.package_id &&
        packages
          .filter((p) => p.id === binding.package_id)
          .map((p) => (
            <p key={p.id}>
              <strong>项目当前配置：</strong>
              {p.data.workflow.name} · 底模 {p.data.base_model} ·{" "}
              {p.data.manifest.loras
                .map((l) => `${l.filename} × ${l.weight}`)
                .join("，")}
              。下方表单创建新包，不会自动修改此绑定。
            </p>
          ))}
      {informationOnly && (
        <p role="status">
          信息核对模式：后台 worker 与生产任务已停用，不加载模型。
        </p>
      )}
      <p>
        先选择工作流确定底模，再独立选择 LoRA
        和权重。绑定仅影响后续生成，旧图保留。未知授权不代表可商用。
      </p>
      <p className="hint">
        兼容列表仅检查文件张量，不代表已实际加载、属于画风用途或具备商业授权。选择后不会启动模型。
      </p>
      <div className="fields">
        <h3>创建新画风包</h3>
        <label>
          工作流
          <select
            aria-label="模型画风工作流"
            value={workflow}
            disabled={busy}
            onChange={(e) => setWorkflow(e.target.value)}
          >
            {(workflowChoices.length
              ? workflowChoices
              : [{ id: workflow, name: workflow }]
            ).map((w) => (
              <option key={w.id} value={w.id}>
                {w.name}
              </option>
            ))}
          </select>
        </label>
        <p>底模：{options?.base_model || "读取中"}</p>
        <label>
          Style LoRA
          <select
            aria-label="Style LoRA"
            value={filename}
            disabled={busy || !options}
            onChange={(e) => setFilename(e.target.value)}
          >
            <option value="">选择本地文件，保存时校验兼容性</option>
            {options?.loras.map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </label>
        <label>
          LoRA 权重
          <input
            type="number"
            min={-2}
            max={2}
            step={0.05}
            value={weight}
            onChange={(e) => setWeight(Number(e.target.value))}
          />
        </label>
        <label>
          画风包名称
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={120}
          />
        </label>
        <label>
          触发词
          <input
            value={trigger}
            onChange={(e) => setTrigger(e.target.value)}
            maxLength={500}
          />
        </label>
        <label>
          模型来源
          <input
            value={source}
            onChange={(e) => setSource(e.target.value)}
            maxLength={2000}
          />
        </label>
        <label>
          授权信息
          <input
            value={license}
            onChange={(e) => setLicense(e.target.value)}
            maxLength={2000}
          />
        </label>
        <label>
          固定画风正向提示词
          <textarea
            value={positive}
            onChange={(e) => setPositive(e.target.value)}
            maxLength={4000}
          />
        </label>
        <label>
          负向提示词
          <textarea
            value={negative}
            onChange={(e) => setNegative(e.target.value)}
            maxLength={2000}
          />
        </label>
      </div>
      <div className="fields">
        <label>
          画风描述
          <textarea
            value={description}
            maxLength={2000}
            onChange={(e) => setDescription(e.target.value)}
          />
        </label>
        <label>
          底模来源
          <input
            value={baseSource}
            maxLength={2000}
            onChange={(e) => setBaseSource(e.target.value)}
          />
        </label>
        <label>
          底模授权
          <input
            value={baseLicense}
            maxLength={2000}
            onChange={(e) => setBaseLicense(e.target.value)}
          />
        </label>
      </div>
      <div className="fields">
        <label>
          Sampler
          <input
            value={sampler}
            maxLength={80}
            onChange={(e) => setSampler(e.target.value)}
          />
        </label>
        <label>
          Steps
          <input
            type="number"
            min={1}
            max={60}
            value={steps}
            onChange={(e) => setSteps(Number(e.target.value))}
          />
        </label>
        <label>
          CFG
          <input
            type="number"
            min={0}
            max={20}
            step={0.1}
            value={cfg}
            onChange={(e) => setCfg(Number(e.target.value))}
          />
        </label>
        <label>
          Scheduler
          <select
            value={scheduler}
            onChange={(e) => setScheduler(e.target.value)}
          >
            <option value="workflow">工作流原始 Sigma（步数须一致）</option>
            <option value="normal">normal</option>
            <option value="simple">simple</option>
            <option value="karras">karras</option>
          </select>
        </label>
      </div>
      <label>
        画风预览图片
        <input
          type="file"
          accept="image/png,image/jpeg,image/webp"
          disabled={busy}
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f)
              void act(async () => {
                if (f.size > 12 * 1024 * 1024) throw Error("图片不能超过12MB");
                const entity = await request(
                  `/projects/${project}/entities/style`,
                  json({
                    data: { name: "画风包预览 · " + (name || "未命名") },
                  }),
                );
                const form = new FormData();
                form.append("file", f);
                const asset = await request(`/entities/${entity.id}/assets`, {
                  method: "POST",
                  body: form,
                });
                setPreviewAsset(asset.id);
              });
            e.target.value = "";
          }}
        />
      </label>
      {previewAsset && (
        <img
          src={`${API}/assets/${previewAsset}`}
          alt="待保存画风包预览"
          style={{ maxWidth: 240, width: "100%" }}
        />
      )}
      <label className="check">
        <input
          type="checkbox"
          checked={useReference}
          onChange={(e) => setUseReference(e.target.checked)}
        />
        同时将预览作为生成画风参考（与人物参考独立）
      </label>
      <button
        disabled={busy || !filename || !name}
        onClick={() =>
          act(() =>
            request(
              `/style-engine/projects/${project}/packages`,
              json({
                name,
                description,
                base_source: baseSource,
                base_license: baseLicense,
                workflow_id: workflow,
                loras: [{ filename, weight, trigger, license, source }],
                steps,
                cfg,
                scheduler,
                sampler,
                positive,
                negative,
                preview_asset_id: previewAsset || null,
                reference_asset_ids:
                  useReference && previewAsset ? [previewAsset] : [],
              }),
            ),
          )
        }
      >
        {busy ? "校验中…" : "保存新版本（校验文件与底模）"}
      </button>
      <label>
        导入画风包清单
        <input
          type="file"
          accept=".json"
          disabled={busy}
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f)
              void act(async () => {
                if (f.size > 1024 * 1024) throw Error("清单不能超过 1MB");
                return request(
                  `/style-engine/projects/${project}/packages`,
                  json(JSON.parse(await f.text())),
                );
              });
            e.target.value = "";
          }}
        />
      </label>
      <ul>
        {packages.map((p) => (
          <li key={p.id}>
            <button
              disabled={busy}
              onClick={() =>
                act(() =>
                  request(
                    `/style-engine/projects/${project}/packages/${p.id}/favorite`,
                    json({ favorite: !p.favorite }, "PUT"),
                  ),
                )
              }
            >
              {p.favorite ? "取消收藏" : "收藏"}
            </button>{" "}
            <strong>{p.data.manifest.name}</strong> · {p.data.base_model} ·
            {p.data.manifest.preview_asset_id && (
              <img
                src={`${API}/assets/${p.data.manifest.preview_asset_id}`}
                alt={p.data.manifest.name + "预览"}
                style={{ width: "100%", maxWidth: 240 }}
              />
            )}
            版本 {p.id.slice(0, 8)} · 未验证
            {binding.package_id === p.id ? " · 项目当前包" : ""}
            <p>
              {p.data.manifest.loras
                .map((l) => `${l.filename} × ${l.weight}`)
                .join("，")}
            </p>
            <a
              href={`${API}/style-engine/projects/${project}/packages/${p.id}/export`}
              target="_blank"
              rel="noreferrer"
            >
              导出清单
            </a>{" "}
            <button
              disabled={busy}
              onClick={() =>
                act(() =>
                  request(
                    `/style-engine/projects/${project}/binding`,
                    json(
                      { package_id: p.id, expected_revision: binding.revision },
                      "PUT",
                    ),
                  ),
                )
              }
            >
              固定到项目
            </button>{" "}
            <button
              disabled={busy}
              onClick={() =>
                act(async () => {
                  const m = await request(
                    `/style-engine/projects/${project}/packages/${p.id}/export`,
                  );
                  return request(
                    `/style-engine/projects/${project}/packages`,
                    json({ ...m, name: m.name + " 副本", parent_id: p.id }),
                  );
                })
              }
            >
              复制为新版本
            </button>
            <details>
              <summary>版本与生成清单</summary>
              <pre>
                {JSON.stringify(
                  {
                    manifest: p.data.manifest,
                    base_model: p.data.base_model,
                    workflow: {
                      name: p.data.workflow.name,
                      sha256: p.data.workflow.sha256,
                    },
                    files: p.data.files,
                    compatibility: p.data.compatibility,
                    verification: p.data.verification,
                  },
                  null,
                  2,
                )}
              </pre>
            </details>
          </li>
        ))}
      </ul>
      {binding.package_id && (
        <button
          disabled={busy}
          onClick={() =>
            act(() =>
              request(
                `/style-engine/projects/${project}/binding`,
                json(
                  { package_id: null, expected_revision: binding.revision },
                  "PUT",
                ),
              ),
            )
          }
        >
          解除模型画风包绑定
        </button>
      )}
      {error && (
        <p role="alert" className="message error">
          {error}
        </p>
      )}
    </section>
  );
}
