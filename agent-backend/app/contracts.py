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
    carried_forward: bool = Field(
        default=False, description="沿用最近汇率时为 true，实际日期见 source_day。"
    )
    source_version: int | None = Field(
        default=None, description="沿用时的原记录版本。编辑当日汇率仍使用 version，首次写入为 0。"
    )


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
    sort: int
    archived: bool
    configured: bool
    instruction: str
    version: int
    interval_minutes: int
    valid_hours: int
    enabled: bool
    due: datetime


class HistoricalQuote(BaseModel):
    """待更新的上次成功报价。原币、来源和采集时间保持不变，双币金额按本次查询的采用汇率换算。"""

    merchant: str
    source_url: str
    source_role: str | None
    unit: str | None
    availability: str | None
    condition: str | None
    tax_shipping: str | None
    source_quoted_at: Date | None
    collected_at: datetime
    expires_at: datetime
    original_amount: str
    original_amount_max: str | None
    original_currency: str
    reference_usd: str | None
    reference_usd_max: str | None
    reference_cny: str | None
    reference_cny_max: str | None
    conversion_status: str
    cross_rate: CrossRate | None


class Reference(BaseModel):
    """自动报价过期、暂停采集或后续未取到新报价时，金额与来源仍取自上次成功采集。"""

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
    reference_usd: str | None = Field(description="美元单价，区间报价时为起价。")
    reference_usd_max: str | None = Field(default=None, description="美元区间上限，单价时为空。")
    reference_cny: str | None = Field(description="人民币单价，区间报价时为起价。")
    reference_cny_max: str | None = None
    original_amount: str | None
    original_amount_max: str | None = None
    original_currency: str | None
    cross_rate: CrossRate | None
    conversion_status: str | None
    adopted_rate: str | None
    fx_day: Date | None = Field(
        default=None, description="换算使用的美元汇率日期。各交叉汇率日期见 cross_rate.day。"
    )
    fx_version: int
    rule_version: int = Field(description="区域当前的抓取规则版本。")
    quote_rule_version: int | None = Field(
        default=None,
        description="实际产生所展示自动报价的规则版本。更改指令后，下次采集成功才替换报价。",
    )
    merchant: str | None
    source_role: str | None = None
    availability: str | None = Field(default=None, description="来源商家的供货状态，与平台库存独立。")
    unit: str | None = None
    condition: str | None = None
    tax_shipping: str | None = None
    source_url: str | None
    source_quoted_at: Date | None
    collected_at: datetime | None
    refresh_status: str | None = Field(
        description="刷新进度或最近未更新的原因。queued 排队，running 采集中，failed 失败，missing 本次未找到报价。"
    )
    needs_refresh: bool = Field(
        description="报价已过期或最近刷新未取得新价时为 true。保留金额并标注待更新，采集时间仍为上次成功时间。"
    )
    expires_at: datetime | None = Field(
        default=None, description="报价时效截止时间。到期只改变状态，不清空价格。"
    )
    last_verified: HistoricalQuote | None = Field(
        default=None, description="待更新时返回与主金额字段一致的上次成功报价。"
    )


class MarketSample(BaseModel):
    """补充参考样本，和主参考价分开返回。"""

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
    model_revision: int
    sku: str
    region: str
    rule_version: int
    state: str
    evidence: dict
    collected_at: datetime
    expires: datetime


class Product(BaseModel):
    sku: str
    model_revision: int
    brand: str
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
    platform_price_day: Date | None = Field(
        default=None, description="当前对客价的录入日期。撤销后为空。"
    )


class Card(Product):
    global_reference_min_usd: str | None = Field(
        description="可展示的区域美元参考价最低值，含待更新报价。"
    )
    global_reference_min_needs_refresh: bool = Field(description="最低参考价是否待更新。")
    global_reference_min_collected_at: datetime | None = Field(
        description="最低参考价的原采集时间，手动价或无价时为空。"
    )
    reference_count: int = Field(description="有美元参考价的区域数，含待更新报价。")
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
    owner_floor_day: Date | None = Field(default=None, description="当前底价的录入日期，仅货主可见。")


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
    publication_display: str | None = Field(
        None,
        description="发布时间展示文本。时刻按北京时间 YYYY-MM-DD HH:mm，仅有日期按原文 YYYY-MM-DD，未知为 null。",
    )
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


class CollectionSettings(BaseModel):
    scheduler_enabled: bool
    token_budget: int | None
    version: int


class WorkerStatus(BaseModel):
    queue_only: bool
    last_seen: datetime
    token_budget: int | None
    max_followups: int
    refresh_lead_minutes: int


class CollectionHealth(BaseModel):
    mode: Literal["offline", "queue_only", "scheduled"]
    workers: list[WorkerStatus]
    queued: int
    running: int
    overdue_regions: list[str]
    interval_exceeds_validity: list[str]
    overdue_sources: int
    fx_due: bool


class AgentUsage(BaseModel):
    day: Date
    metered_groups: int
    budget_reached_groups: int
    task_records_without_meter: int
    unreported_calls: int
    usage: dict[str, int] | None
    by_skill: dict[str, dict[str, int]]


class Submitted(BaseModel):
    job_id: UUID
    job_ids: list[UUID]


class Run(BaseModel):
    id: UUID
    model_revision: int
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
