"""值班设置与查询接口的数据模型。"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

DutyScope = Literal["channel", "global"]


class SetDutyRequest(BaseModel):
    """设置值班接口的请求体。

    channel 范围必须提供 channel_id；global 范围只允许管理员设置，
    具体权限校验由 DutyService 负责。
    """

    target_ldap: str = Field(..., min_length=1, max_length=255)
    scope: DutyScope = Field(default="channel")
    channel_id: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def validate_scope(self) -> "SetDutyRequest":
        if self.scope == "channel" and not self.channel_id:
            raise ValueError("设置群值班时必须提供 channel_id")
        if self.scope == "global" and self.channel_id:
            raise ValueError("设置全局值班时不能提供 channel_id")
        return self


class DutyMemberView(BaseModel):
    """返回给调用方的值班记录，不包含内部审计字段。"""

    id: UUID
    duty_ldap: str
    set_by: str
    source: str
    scope: DutyScope
    channel_id: str | None
    created_at: datetime


class DutyCurrentData(BaseModel):
    """当前值班查询结果。

    status=NOT_CONFIGURED 是正常业务结果，不应转换成 404。
    """

    status: Literal["ACTIVE", "NOT_CONFIGURED"]
    duty: DutyMemberView | None = None
