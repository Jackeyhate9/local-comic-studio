from typing import Literal,Annotated
from pydantic import Field, model_validator
from .schemas import Strict
from .review_schemas import ReferenceBinding,VisibleSubject


class Evidence(Strict):
    chunk_id: str
    quote: str = Field(min_length=1, max_length=300)


class Candidate(Strict):
    key: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=120)
    aliases: list[str] = Field(max_length=12)
    description: str = Field(max_length=2000)
    personality: str = Field(max_length=1000)
    voice_style: str = Field(max_length=1000)
    appearance: str = Field(max_length=1500)
    face_features: str = Field(max_length=1000)
    hairstyle: str = Field(max_length=500)
    body_shape: str = Field(max_length=500)
    age_appearance: str = Field(max_length=200)
    clothing: str = Field(max_length=1000)
    accessories: str = Field(max_length=1000)
    unknowns: list[str] = Field(max_length=20)
    evidence: list[Evidence] = Field(min_length=1, max_length=10)


class Scene(Strict):
    key: str
    title: str = Field(min_length=1, max_length=120)
    location: str = Field(max_length=300)
    time: str = Field(max_length=300)
    character_keys: list[str] = Field(max_length=20)
    events: list[str] = Field(min_length=1, max_length=20)
    emotion: str = Field(max_length=500)
    evidence: list[Evidence] = Field(min_length=1, max_length=10)


class Chapter(Strict):
    title: str = Field(min_length=1, max_length=120)
    summary: str = Field(max_length=2000)
    scene_keys: list[str] = Field(min_length=1, max_length=40)


class Bible(Strict):
    schema_version: Literal['2']
    background: str = Field(max_length=3000)
    summary: str = Field(max_length=3000)
    characters: list[Candidate] = Field(min_length=1, max_length=40)
    chapters: list[Chapter] = Field(min_length=1, max_length=30)
    scenes: list[Scene] = Field(min_length=1, max_length=60)
    relationships: list[str] = Field(max_length=60)
    timeline: list[str] = Field(max_length=80)
    unknowns: list[str] = Field(max_length=40)

    @model_validator(mode='after')
    def references(self):
        people = {c.key for c in self.characters}
        scenes = {s.key for s in self.scenes}
        if len(people) != len(self.characters) or len(scenes) != len(self.scenes):
            raise ValueError('人物或场景 key 重复')
        if any(set(s.character_keys) - people for s in self.scenes) or any(set(c.scene_keys) - scenes for c in self.chapters):
            raise ValueError('存在未知人物或场景 key')
        return self


class Dialogue(Strict):
    speaker_id: str
    text: str = Field(min_length=1, max_length=40)
    kind: Literal['speech', 'thought', 'narration']


class ImageText(Strict):
    text: str = Field(min_length=1, max_length=32)
    placement: str = Field(min_length=1, max_length=500)
    typography: str = Field(default='', max_length=300)


class ImageTextDecision(Strict):
    decision: Literal['accept', 'reject']
    observed: list[Annotated[str,Field(max_length=64)]] = Field(max_length=8)
    preservation_confirmed: bool = False
    note: str = Field(default='', max_length=1000)


class Panel(Strict):
    visual_requirements: list[Annotated[str,Field(min_length=1,max_length=300)]] = Field(default_factory=list,max_length=12)
    image_aspect: Literal["portrait","square","landscape"] = "portrait"
    panel_id: str
    page_id: str
    scene_id: str
    characters: list[str] = Field(max_length=6)
    outfit_ids: list[str] = Field(max_length=6)
    location: str = Field(max_length=300)
    time: str = Field(max_length=300)
    camera_shot: Literal['wide', 'medium', 'close_up', 'detail']
    camera_angle: str = Field(max_length=300)
    composition: str = Field(max_length=1200)
    character_pose: str = Field(max_length=1200)
    facial_expression: str = Field(max_length=600)
    action: str = Field(max_length=1200)
    background: str = Field(max_length=1200)
    lighting: str = Field(max_length=600)
    dialogue: list[Dialogue] = Field(max_length=4)
    emotional_intensity: int = Field(ge=0, le=10)
    image_prompt: str = Field(min_length=1, max_length=6000)
    image_text: list[ImageText] = Field(default_factory=list, max_length=8)
    negative_prompt: str = Field(max_length=2000)
    reference_assets: list[str] = Field(max_length=8)
    narrative_purpose: str = Field(max_length=500)
    continuity: str = Field(max_length=1600)
    size_hint: Literal['normal', 'large', 'wide']
    source_evidence: list[Evidence] = Field(min_length=1, max_length=5)
    visible_subjects:list[VisibleSubject]=Field(default_factory=list)


class PagePlan(Strict):
    schema_version: Literal['2']
    title: str = Field(max_length=120)
    panels: list[Panel] = Field(min_length=1, max_length=16)


class AnalyzeRequest(Strict):
    story_id: str
    expected_revision: int = Field(ge=1)
    bypass: bool = False


class CandidateDecision(Strict):
    key: str
    action: Literal['create', 'link', 'ignore']
    character_id: str | None = None


class ApplyCandidates(Strict):
    expected_revision: int = Field(ge=1)
    decisions: list[CandidateDecision] = Field(min_length=1, max_length=40)


class StoryboardRequest(Strict):
    analysis_id: str
    expected_revision: int = Field(ge=1)
    style_id: str
    panels: int = Field(default=4, ge=1, le=16)
    scene_keys: list[str] = Field(default_factory=list, max_length=6)
    bypass: bool = False


class EditDocument(Strict):
    expected_revision: int = Field(ge=1)
    data: dict


class GenerateRequest(Strict):
    expected_revision: int = Field(ge=1)
    style_id: str
    asset_ids: list[str] = Field(default_factory=list, max_length=4)
    reference_bindings:list[ReferenceBinding]=Field(default_factory=list,max_length=4)
    seed: int = Field(default=42, ge=0, le=2**53-1)
    workflow_id: str = 'qwen-local'
    bypass: bool = False
    edit_output_id: str | None = Field(default=None,max_length=100)

    @model_validator(mode='after')
    def reference_mode(self):
        if self.asset_ids and self.reference_bindings:raise ValueError('旧参考列表与显式用途绑定不能混用')
        if not self.asset_ids and not self.reference_bindings and not self.edit_output_id:raise ValueError('请选择参考资产或当前画面修改参考')
        return self


class WorkflowImport(Strict):
    name: str = Field(min_length=1, max_length=120)
    graph: dict
    mapping: dict[str, str]
