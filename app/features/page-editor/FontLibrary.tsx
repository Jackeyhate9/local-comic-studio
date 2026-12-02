"use client";
import { useEffect, useState } from "react";
import { request, json } from "../../lib/api";
import type { Font } from "./pageTypes";
type CatalogFont = {
  id: string;
  display_name: string;
  source: string;
  license: string;
  installed_ids: string[];
};
export default function FontLibrary({
  fonts,
  defaultFont,
  dirty,
  onFonts,
  onApply,
}: {
  fonts: Font[];
  defaultFont: string;
  dirty: boolean;
  onFonts: (f: Font[]) => void;
  onApply: (id: string) => Promise<void>;
}) {
  const [catalog, setCatalog] = useState<CatalogFont[]>([]),
    [remote, setRemote] = useState("");
  const [selected, setSelected] = useState(""),
    [sync, setSync] = useState(true);
  const [pending, setPending] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const refresh = async () => {
    const result = await request("/layout/fonts/catalog");
    setCatalog(result.fonts);
    setRemote((v) => v || result.fonts[0]?.id || "");
  };
  useEffect(() => {
    refresh().catch((e) => setError(e.message));
  }, []);
  async function act(download: boolean) {
    setPending(true);
    setError("");
    setNotice("");
    try {
      let id = selected || defaultFont || fonts[0]?.id;
      if (download) {
        const result = await request(
          "/layout/fonts/download",
          json({ catalog_id: remote }),
        );
        onFonts(result.fonts);
        id = result.font.id;
        setSelected(id);
        await refresh();
        setNotice("字体已下载到工作台，可离线使用。");
      }
      if (!download || sync) {
        if (!id) throw new Error("请先选择字体");
        await onApply(id);
        setNotice(
          "已同步到本项目全部对白气泡；各气泡字号保持不变，请复核排版。",
        );
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "字体操作失败");
    } finally {
      setPending(false);
    }
  }
  return (
    <section
      className="surface font-library"
      aria-label="对白字体库"
      aria-busy={pending}
    >
      <h2>对白字体</h2>
      <p className="hint">
        同步范围为本项目全部漫画页的气泡；保留各气泡字号和拟声词字体。新建排版也使用此字体。单个气泡的字体与字号仍可在检查器中单独修改。
      </p>
      <fieldset disabled={pending}>
        <div className="fields">
          <label>
            已可用字体
            <select
              aria-label="项目对白字体"
              value={selected || defaultFont || fonts[0]?.id || ""}
              onChange={(e) => setSelected(e.target.value)}
            >
              {fonts.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.display_name || f.name}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            disabled={dirty || !fonts.length}
            onClick={() => act(false)}
          >
            同步本项目全部气泡字体
          </button>
        </div>
        <details>
          <summary>下载更多中文字体</summary>
          <p className="hint">
            点击后联网从 Google Fonts
            官方仓库下载字体与授权文件，保存在工作台目录，不安装到
            Windows。离线时已有字体继续可用。
          </p>
          <label>
            可下载字体
            <select
              aria-label="可下载字体"
              value={remote}
              onChange={(e) => setRemote(e.target.value)}
            >
              {catalog.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.display_name} · {f.license}
                  {f.installed_ids.length ? " · 已下载，可更新" : ""}
                </option>
              ))}
            </select>
          </label>
          {catalog.find((f) => f.id === remote) && (
            <a
              href={catalog.find((f) => f.id === remote)!.source}
              target="_blank"
              rel="noreferrer"
            >
              查看字体来源与授权
            </a>
          )}
          <label className="check">
            <input
              type="checkbox"
              checked={sync}
              onChange={(e) => setSync(e.target.checked)}
            />
            下载后同步到本项目全部气泡
          </label>
          <button
            type="button"
            disabled={!remote || (sync && dirty)}
            onClick={() => act(true)}
          >
            {pending ? "正在处理字体…" : "下载字体"}
          </button>
        </details>
      </fieldset>
      {dirty && (
        <p className="hint">请先保存当前排版草稿，再同步整个项目的字体。</p>
      )}
      {error && (
        <p role="alert" className="message error">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="message success">
          {notice}
        </p>
      )}
    </section>
  );
}
