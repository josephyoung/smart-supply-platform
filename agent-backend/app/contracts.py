"""Response contracts. Public item types intentionally omit owner-only fields."""

from datetime import date as Date
from datetime import datetime, time
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class Items[T](BaseModel):
    items: list[T]


class Page[T](Items[T]):
    total: int


class Series(BaseModel):
    series: str
    count: int


class FX(BaseModel):
    day: Date
    rate: str | None
    version: int
    adopted: datetime | None = None
    origin: Literal["manual", "auto"] | None = None
    source_url: str | None = None
    source_day: Date | None = None
    published_at: datetime | None = None
    run_id: UUID | None = None


class CrossRate(BaseModel):
    day: Date
    currency: str
    usd_per_unit: Decimal
    source: str
    origin: Literal["manual", "auto"] = "manual"
    run_id: UUID | None = None


class AgentPrompt(BaseModel):
    kind: Literal["fx", "market", "news"]
    instruction: str
    version: int
    updated: datetime


class FXSchedule(BaseModel):
    enabled: bool
    at_local: time
    retry_minutes: int
    max_retries: int
    version: int
    due: datetime | None
    misses: int
    last_day: Date | None


class Rule(BaseModel):
    region: str
    label: str
    configured: bool
    instruction: str
    version: int
    interval_minutes: int
    valid_hours: int
    enabled: bool
    due: datetime


class Reference(BaseModel):
    sku: str
    region: str
    label: str
    mode: Literal["manual", "auto", "clear"]
    status: Literal[
        "manual",
        "cleared",
        "expired",
        "fresh",
        "missing",
        "failed",
        "unconfigured",
        "awaiting_collection",
        "queued",
        "running",
    ]
    reference_usd: str | None
    reference_cny: str | None
    original_amount: str | None
    original_currency: str | None
    cross_rate: CrossRate | None
    conversion_status: str | None
    adopted_rate: str | None
    fx_version: int
    rule_version: int
    merchant: str | None
    source_url: str | None
    source_quoted_at: Date | None
    collected_at: datetime | None
    refresh_status: str | None


class MarketSample(BaseModel):
    """附带条件的公开参考样本，和当前单件采购价分开返回。"""

    basis: str
    unit: str
    merchant: str
    source_url: str
    source_quoted_at: Date | None
    original_amount: str
    original_amount_max: str | None
    original_currency: str
    reference_usd: str | None
    reference_usd_max: str | None
    reference_cny: str | None
    reference_cny_max: str | None
    conversion_status: str
    cross_rate: CrossRate | None


class OwnerReference(Reference):
    market_sample: MarketSample | None = None
    version: int
    evidence: dict
    failure: dict | None


class Observation(BaseModel):
    id: int
    sku: str
    region: str
    rule_version: int
    state: str
    evidence: dict
    collected_at: datetime
    expires: datetime


class Product(BaseModel):
    sku: str
    name: str
    series: str
    intro: str
    unit: str
    specs: dict[str, str]
    image: str | None
    active: bool
    domestic: int | None
    overseas: int | None
    domestic_location: str | None
    overseas_location: str | None
    version: int
    updated: datetime
    platform_price_cny: str | None


class Card(Product):
    global_reference_min_usd: str | None
    reference_count: int
    starting_at: bool


class Detail(Card):
    references: list[Reference]
    fx: FX


class Catalog(Page[Card]):
    day: Date
    updated_at: datetime | None
    fx: FX


class OwnerProduct(Product):
    owner_floor_cny: str | None


class Inventory(Page[OwnerProduct]):
    day: Date


class Preview(BaseModel):
    id: UUID | None
    changes: list[dict]
    errors: list[dict]
    can_apply: bool


class Applied(BaseModel):
    id: UUID
    count: int
    applied: bool


class Markdown(BaseModel):
    html: str
    images: list[str]


class Imported(Markdown):
    markdown: str


class Media(BaseModel):
    id: UUID
    name: str
    mime: str
    created: datetime
    url: str
    thumbnail: str
    markdown: str


class MediaLibrary(Page[Media]):
    default: str


class Use(BaseModel):
    owner: str
    owner_id: str
    title: str


class Deleted(BaseModel):
    deleted: bool


class Section(Imported):
    id: int
    section: str
    title: str
    icon: str | None
    cover: str | None
    sort: int
    version: int
    date: Date | None
    type: str | None
    place: str | None


class Board(BaseModel):
    intro: Section
    strengths: list[Section]
    credentials: list[Section]
    exhibitions: list[Section]
    overview: Section
    counts: dict[str, int]


class CategoryName(BaseModel):
    id: str
    name: str


class Category(CategoryName):
    description: str
    sort: int
    enabled: bool
    version: int


class Stats(Category):
    total: int
    published_count: int


class Migrated(Deleted):
    migrated: int


class Summary(BaseModel):
    id: int
    title: str
    category_id: str | None
    category_name: str
    tags: list[str]
    source_name: str
    url: str | None
    published_at: datetime | None
    published_on: Date | None = Field(None, description="仅能核实日期时的来源发布日期，不补零点")
    collected_at: datetime | None = Field(None, description="首次入库时间")
    alt: str | None
    summary: str
    cover: str
    body_image: str
    image_fallbacks: list[str]


class Article(Summary):
    markdown: str
    html: str


class Managed(Summary):
    publication_note: str | None = None
    visible: bool
    version: int
    updated: datetime
    source_id: str
    external_id: str
    category_enabled: bool | None


class Editor(Managed, Article):
    original_markdown: str


class Ingested(Editor):
    added: bool


class Source(BaseModel):
    id: str
    name: str
    kind: str
    url: str | None
    instruction: str
    enabled: bool
    interval_minutes: int
    backfill_days: int
    version: int
    due: datetime


class Submitted(BaseModel):
    job_id: UUID
    job_ids: list[UUID]


class Run(BaseModel):
    id: UUID
    prompt_version: int
    prompt_override: str | None = None
    news_backfill_days: int | None = None
    kind: str
    target: str
    version: int
    sku: str | None
    preview: bool
    state: str
    created: datetime
    started: datetime | None
    finished: datetime | None
    attempts: int
    result: dict[str, Any]


class Service(BaseModel):
    name: str
    enabled: bool
    message: str
