"""值班设置、查询和权限校验业务逻辑。"""

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.ab_expert.repositories import DutyRepository
from app.ab_expert.schemas.duty import DutyCurrentData, DutyMemberView, DutyScope
from app.core.exceptions import AppException, ErrorCode
from app.models.ab_expert.business import DutyMember


@dataclass(frozen=True)
class DutyActor:
    """执行值班操作的用户上下文。

    tenant_id 由服务端配置注入，不能由普通请求参数覆盖。
    """

    tenant_id: str
    user_id: str
    username: str
    is_admin: bool


class DutyService:
    """负责当前值班解析和有效值班替换。"""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.repository = DutyRepository(session)

    async def resolve_current(
        self,
        *,
        tenant_id: str,
        channel_id: str,
    ) -> DutyCurrentData:
        """优先返回群值班，群值班不存在时回退到全局值班。

        未配置值班是正常业务状态，因此返回 NOT_CONFIGURED，而不是 404。
        """
        duty = await self.repository.resolve_current(
            tenant_id=tenant_id,
            channel_id=channel_id,
        )
        if duty is None:
            return DutyCurrentData(status="NOT_CONFIGURED", duty=None)
        return DutyCurrentData(status="ACTIVE", duty=self._to_view(duty))

    async def set_duty(
        self,
        *,
        actor: DutyActor,
        target_ldap: str,
        scope: DutyScope,
        channel_id: str | None,
    ) -> DutyCurrentData:
        """停用旧值班并写入新的有效记录。

        普通用户只能把自己设置为群值班；设置他人需要管理员权限。
        全局值班也仅允许管理员设置，避免普通用户影响整个工作区。
        """
        normalized_ldap = target_ldap.strip()
        if not normalized_ldap:
            raise AppException(
                message="值班人 LDAP 不能为空",
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
            )

        if scope == "channel" and not channel_id:
            raise AppException(
                message="设置群值班时必须提供 channel_id",
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
            )
        if scope == "global" and channel_id:
            raise AppException(
                message="设置全局值班时不能提供 channel_id",
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
            )
        if scope == "global" and not actor.is_admin:
            raise AppException(
                message="只有管理员可以设置全局值班",
                code=ErrorCode.FORBIDDEN,
                status_code=403,
            )
        if normalized_ldap != actor.username and not actor.is_admin:
            raise AppException(
                message="普通用户只能将自己设置为值班人",
                code=ErrorCode.FORBIDDEN,
                status_code=403,
            )

        source = "self" if normalized_ldap == actor.username else "admin"

        async with self.session.begin():
            duty = await self.repository.replace_active(
                tenant_id=actor.tenant_id,
                channel_id=channel_id if scope == "channel" else None,
                duty_ldap=normalized_ldap,
                set_by=actor.username,
                source=source,
            )

        return DutyCurrentData(status="ACTIVE", duty=self._to_view(duty))

    def _to_view(self, duty: DutyMember) -> DutyMemberView:
        return DutyMemberView(
            id=duty.id,
            duty_ldap=duty.duty_ldap,
            set_by=duty.set_by,
            source=duty.source,
            scope="global" if duty.channel_id is None else "channel",
            channel_id=duty.channel_id,
            created_at=duty.created_at,
        )
