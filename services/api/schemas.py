from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from urllib.parse import urlparse


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class Project(Strict):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default='', max_length=4000)
    reading_direction: Literal['ltr', 'rtl'] = 'ltr'
    archived: bool = False


class Story(Strict):
    title: str = Field(default='故事草稿', min_length=1, max_length=120)
    text: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(default='', max_length=2_000_000)


class Character(Strict):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default='', max_length=4000)
    face_features: str = Field(default='', max_length=2000)
    hairstyle: str = Field(default='', max_length=1000)
    body_shape: str = Field(default='', max_length=1000)
    age_appearance: str = Field(default='', max_length=200)
    personality: str = Field(default='', max_length=2000)
    voice_style: str = Field(default='', max_length=2000)


class Outfit(Strict):
    character_id: str
    name: str = Field(min_length=1, max_length=120)
    clothing: str = Field(default='', max_length=2000)
    accessories: str = Field(default='', max_length=2000)


class Relation(Strict):
    source_id: str
    target_id: str
    description: str = Field(min_length=1, max_length=2000)


class Style(Strict):
    name: str = Field(min_length=1, max_length=120)
    rendering: str = Field(default='', max_length=2000)
    linework: str = Field(default='', max_length=2000)
    color_palette: str = Field(default='', max_length=2000)
    lighting: str = Field(default='', max_length=2000)
    texture: str = Field(default='', max_length=2000)
    composition: str = Field(default='', max_length=2000)
    character_rendering: str = Field(default='', max_length=2000)
    background_rendering: str = Field(default='', max_length=2000)
    negative_constraints: str = Field(default='', max_length=2000)


class Connection(Strict):
    ollama_url: str = 'http://127.0.0.1:11434'
    comfy_url: str = 'http://127.0.0.1:8188'
    model: str = Field(default='', max_length=200)
    @field_validator('ollama_url', 'comfy_url')
    @classmethod
    def local_only(cls, value):
        p = urlparse(value)
        if p.scheme != 'http' or p.hostname not in ('127.0.0.1', 'localhost', '::1') or p.username or p.password or p.path not in ('', '/') or p.query or p.fragment:
            raise ValueError('仅允许本机 HTTP 回环地址，不允许路径、凭据或查询参数')
        try:
            _ = p.port
        except ValueError as e:
            raise ValueError('端口无效') from e
        return value.rstrip('/')


class Write(Strict):
    data: dict
    expected_revision: int = Field(default=0, ge=0)


class Toggle(Strict):
    expected_revision: int = Field(ge=1)
    locked: bool


class Probe(Strict):
    schema_version: Literal['1']
    summary: str = Field(min_length=1, max_length=300)
    character_names: list[str] = Field(max_length=20)


class JobInput(Strict):
    text: str = Field(min_length=1, max_length=5000)


SCHEMAS = {'project': Project, 'story': Story, 'character': Character, 'outfit': Outfit, 'relation': Relation, 'style': Style}
