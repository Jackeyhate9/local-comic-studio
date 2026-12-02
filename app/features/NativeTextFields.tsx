"use client";
import { useState } from "react";
import { request, json } from "../lib/api";

export type ImageText = { text: string; placement: string; typography: string };
export type TextReview = {
  decision: "accept" | "reject";
  observed: string[];
  note: string;
};

export function NativeTextFields({
  value,
  change,
}: {
  value: ImageText[];
  change: (v: ImageText[]) => void;
}) {
  value = Array.isArray(value)
    ? value
        .filter((v) => v && typeof v === "object")
        .map((v) => ({
          text: typeof v.text === "string" ? v.text : "",
          placement: typeof v.placement === "string" ? v.placement : "",
          typography: typeof v.typography === "string" ? v.typography : "",
        }))
    : [];
  return (
    <fieldset className="native-text-fields">
      <legend>画内指定文字</legend>
      <p className="hint">
        书封、招牌等由图像模型直接生成。对白请放在对白栏。最多 8 处，每处 32
        字；字形和大小是生成约束，需要逐字验收。
      </p>
      {value.map((item, index) => (
        <div key={index} className="native-text-entry">
          <div className="fields">
            {(
              [
                ["text", "精确文字", 32],
                ["placement", "文字位置与阅读方向", 500],
                ["typography", "字形与相对大小", 300],
              ] as const
            ).map(([key, label, max]) => (
              <label key={key}>
                {label} {index + 1}
                <input
                  aria-label={`${label} ${index + 1}`}
                  value={item[key]}
                  maxLength={max}
                  onChange={(e) =>
                    change(
                      value.map((v, i) =>
                        i === index ? { ...v, [key]: e.target.value } : v,
                      ),
                    )
                  }
                />
              </label>
            ))}
          </div>
          <button
            type="button"
            onClick={() => change(value.filter((_, i) => i !== index))}
          >
            删除文字 {index + 1}
          </button>
        </div>
      ))}
      <button
        type="button"
        disabled={value.length >= 8}
        onClick={() =>
          change([...value, { text: "", placement: "", typography: "" }])
        }
      >
        添加画内文字
      </button>
    </fieldset>
  );
}

export function LetteringAcceptance({
  outputId,
  spec,
  review,
  busy,
  onDone,
}: {
  outputId: string;
  spec: ImageText[];
  review?: TextReview | null;
  busy: boolean;
  onDone: () => Promise<void>;
}) {
  const [observed, setObserved] = useState<string[]>(spec.map(() => ""));
  const [preserved, setPreserved] = useState(false),
    [note, setNote] = useState("");
  const [pending, setPending] = useState(false),
    [error, setError] = useState("");
  async function submit(decision: "accept" | "reject") {
    setPending(true);
    setError("");
    try {
      await request(
        `/production/outputs/${outputId}/image-text-review`,
        json({ decision, observed, preservation_confirmed: preserved, note }),
      );
      await onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : "验收保存失败");
    } finally {
      setPending(false);
    }
  }
  return (
    <fieldset disabled={busy || pending} className="lettering-acceptance">
      <legend>
        此版本画内文字验收 ·{" "}
        {review
          ? review.decision === "accept"
            ? "已通过"
            : "未通过"
          : "待人工核对"}
      </legend>
      <p className="hint">
        放大查看此版本图片，再按顺序录入实际读到的文字。验收不触发重绘。
      </p>
      {spec.map((item, i) => (
        <label key={i}>
          实际读到的文字 {i + 1}（要求：{item.text}；{item.placement}）
          <input
            aria-label={`实际读到的文字 ${i + 1}`}
            maxLength={32}
            value={observed[i] || ""}
            onChange={(e) =>
              setObserved((v) =>
                spec.map((_, n) => (n === i ? e.target.value : v[n] || "")),
              )
            }
          />
        </label>
      ))}
      <label className="check">
        <input
          type="checkbox"
          checked={preserved}
          onChange={(e) => setPreserved(e.target.checked)}
        />
        已核对人物、手部、封面插画及周围画面未被无意改动
      </label>
      <label>
        验收备注
        <input
          maxLength={1000}
          value={note}
          onChange={(e) => setNote(e.target.value)}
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
          disabled={!preserved || spec.some((s, i) => observed[i] !== s.text)}
          onClick={() => submit("accept")}
        >
          通过文字验收
        </button>
        <button type="button" onClick={() => submit("reject")}>
          文字不通过
        </button>
      </div>
      {review?.note && <p>已存备注：{review.note}</p>}
    </fieldset>
  );
}
