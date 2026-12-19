"""跨模块共享的数据元信息模型。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class DataProvenance(BaseModel):
    """金融数据的来源和可用性记录。"""

    model_config = ConfigDict(extra="forbid")

    event_time: datetime | None = None
    published_at: datetime | None = None
    fetched_at: datetime
    available_at: datetime | None = None
    source: str = Field(min_length=1)
    version: str = Field(min_length=1)
    quality_status: str = Field(min_length=1)
