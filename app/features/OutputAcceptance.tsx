"use client";
import { useState } from "react";
import { request, json } from "../lib/api";
const checks = [
  ["identity", "人物身份、人数及服装"],
  ["style", "画风、颜色与项目规范"],
  ["props", "道具数量、开合状态，无重复道具"],
  ["scene", "时间地点、回忆切换与动作连续性"],
  ["text", "指定文字准确，无额外文字或伪文字"],
  ["anatomy", "手部、肢体、构图与关键内容无遮挡"],
] as const;
export default function OutputAcceptance({
  id,
  sha,
  accepted,
  previousNote = "",
  disabled,
  onDone,
}: {
  id: string;
  sha: string;
  accepted: boolean;
  previousNote?: string;
  disabled: boolean;
  onDone: () => Promise<void>;
}) {
  const [note, setNote] = useState(previousNote);
  const [selected, setSelected] = useState<string[]>(
    accepted ? checks.map((v) => v[0]) : [],
  );
  const [pending, setPending] = useState(false),
    [error, setError] = useState("");
  async function save(decision: "accept" | "reject") {
    setPending(true);
    setError("");
    try {
      await request(
        `/production/outputs/${id}/acceptance`,
        json({ expected_output_sha256: sha, decision, checks: selected, note }),
      );
      await onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : "画面验收保存失败");
    } finally {
      setPending(false);
    }
  }
  return (
    <fieldset className="output-acceptance" disabled={pending || disabled}>
      <legend>通用画面验收 · {accepted ? "已通过" : "待逐项核对"}</legend>
      <p className="hint">
        先放大实看此版本。生成成功和提示词符合不代表画面正确；未通过不能采用或导出。含指定文字时，先完成逐字验收。
      </p>
      {checks.map(([key, label]) => (
        <label className="check" key={key}>
          <input
            type="checkbox"
            checked={selected.includes(key)}
            onChange={(e) =>
              setSelected((old) =>
                e.target.checked ? [...old, key] : old.filter((v) => v !== key),
              )
            }
          />
          {label}
        </label>
      ))}
      {previousNote && <p className="hint">已存说明：{previousNote}</p>}
      <label>
        画面验收说明
        <textarea
          aria-label="画面验收说明"
          maxLength={1000}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="未通过时写清错误与修改要求；下一次手动生成将读取此反馈。"
        />
      </label>
      {error && (
        <p role="alert" className="message error">
          {error}
        </p>
      )}
      <div className="actions">
        <button
          type="button"
          disabled={selected.length !== checks.length}
          onClick={() => save("accept")}
        >
          通过画面验收
        </button>
        <button type="button" onClick={() => save("reject")}>
          画面不通过
        </button>
      </div>
    </fieldset>
  );
}
