export type Rect = { x: number; y: number; w: number; h: number };
export type Point = { x: number; y: number };
export type Region = {
  id: string;
  output_id: string;
  rect: Rect;
  kind: "face" | "prop";
};
export type Frame = {
  polygon?: Point[] | null;
  id: string;
  panel_id: string;
  source_revision: number;
  output_id: string;
  asset_sha256: string;
  rect: Rect;
  fit: "contain" | "cover";
  crop: Rect;
  locked: boolean;
  face_checked: boolean;
  regions: Region[];
};
export type Balloon = {
  placement?: "panel" | "page";
  id: string;
  panel_id: string;
  text: string;
  speaker_id: string | null;
  shape: "ellipse" | "circle" | "box" | "thought";
  kind: "speech" | "thought" | "narration";
  rect: Rect;
  tail: Point | null;
  font_id: string;
  font_sha256: string;
  font_size: number;
  line_height: number;
  locked: boolean;
  placed: boolean;
  source_anchor: Record<string, string | number>;
};
export type SFX = {
  placement?: "panel" | "page";
  id: string;
  panel_id: string;
  text: string;
  rect: Rect;
  font_id: string;
  font_sha256: string;
  font_size: number;
  rotation: number;
};
export type Breakout = {
  id: string;
  panel_id: string;
  asset_id: string;
  asset_sha256: string;
  rect: Rect;
  z_index: number;
  face_checked: boolean;
  protected_regions: Rect[];
};
export type Composition = {
  breakouts?: Breakout[];
  schema_version: "4";
  page_id: string;
  source_page_revision: number;
  title: string;
  paper_width: number;
  paper_height: number;
  reading_direction: "ltr" | "rtl";
  margin: number;
  gutter: number;
  border: number;
  template:
    "grid" | "strips" | "hero-first" | "hero-last" | "diagonal" | "webtoon";
  layout_profile?: "print" | "mobile";
  frames: Frame[];
  balloons: Balloon[];
  sfx: SFX[];
  warnings_acknowledged: boolean;
};
export type Doc = { id: string; revision: number; data: Composition };
export type Font = {
  id: string;
  name: string;
  display_name?: string;
  face: number;
  sha256: string;
};
export type Output = {
  id: string;
  panel_id: string;
  asset_id: string;
  panel_revision: number;
  adopted: number;
  metadata: { output_sha256: string; inputs: { seed: number } };
};
export type Asset = { id: string; width: number; height: number };
export type Panel = {
  id: string;
  revision: number;
  data: {
    characters: string[];
    dialogue: { text: string; speaker_id: string; kind: Balloon["kind"] }[];
    action: string;
  };
};
export type Selection = {
  kind: "frame" | "balloon" | "sfx" | "region" | "breakout";
  id: string;
} | null;
export type Check = { id: string; message: string };
export type Checks = { errors: Check[]; warnings: Check[] };
export function bounded(r: Rect): Rect {
  const w = Math.max(0.01, Math.min(1, Number.isFinite(r.w) ? r.w : 0.1)),
    h = Math.max(0.01, Math.min(1, Number.isFinite(r.h) ? r.h : 0.1));
  return {
    x: Math.max(0, Math.min(1 - w, Number.isFinite(r.x) ? r.x : 0)),
    y: Math.max(0, Math.min(1 - h, Number.isFinite(r.y) ? r.y : 0)),
    w,
    h,
  };
}
export function selectedFrame(d: Composition, s: Selection) {
  if (!s) return undefined;
  if (s.kind === "frame") return d.frames.find((f) => f.id === s.id);
  if (s.kind === "region")
    return d.frames.find((f) => f.regions.some((r) => r.id === s.id));
  const item =
    s.kind === "balloon"
      ? d.balloons.find((b) => b.id === s.id)
      : s.kind === "breakout"
        ? d.breakouts?.find((v) => v.id === s.id)
        : d.sfx.find((v) => v.id === s.id);
  return d.frames.find((f) => f.panel_id === item?.panel_id);
}
export function imageMapping(f: Frame, d: Composition, asset?: Asset) {
  const fw = f.rect.w * 1000,
    fh = (f.rect.h * 1000 * d.paper_height) / d.paper_width;
  const iw = asset?.width || 1,
    ih = asset?.height || 1;
  const crop = {
    x: f.crop.x * iw,
    y: f.crop.y * ih,
    w: f.crop.w * iw,
    h: f.crop.h * ih,
  };
  const scale = (f.fit === "contain" ? Math.min : Math.max)(
    fw / crop.w,
    fh / crop.h,
  );
  return {
    fw,
    fh,
    iw,
    ih,
    crop,
    scale,
    dx: (fw - crop.w * scale) / 2,
    dy: (fh - crop.h * scale) / 2,
  };
}
