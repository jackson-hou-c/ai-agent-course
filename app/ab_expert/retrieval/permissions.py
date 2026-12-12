"""把可信用户上下文转换为 Elasticsearch 和 SQL 共用的 ACL 主体集合。"""

from app.ab_expert.retrieval.schemas import RequestContext


class PermissionResolver:
    """生成 allowed_principals 列表。

    列表格式与 knowledge_document_acls 和 Elasticsearch 字段一致：
    user:xxx、role:xxx、group:xxx、org:xxx。
    """

    def resolve(self, context: RequestContext) -> list[str]:
        principals = [f"user:{context.user_id}"]
        principals.extend(f"role:{role}" for role in context.roles if role)
        principals.extend(f"group:{group}" for group in context.groups if group)
        principals.extend(f"org:{org}" for org in context.orgs if org)
        return list(dict.fromkeys(principals))
