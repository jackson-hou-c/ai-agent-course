"""Repository 与服务层使用的领域异常定义。"""


class RepositoryError(Exception):
    """Repository 层异常基类。"""


class DuplicateEntityError(RepositoryError):
    """幂等写入与已有数据冲突时抛出。"""


class ActiveDutyConflictError(RepositoryError):
    """当前有效值班记录无法安全替换时抛出。"""
