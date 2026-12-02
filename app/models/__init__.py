from app.models.conversation import Conversation
from app.models.message import Message
from app.models.user import User


__all__ = [
    "Conversation",
    "Message",
    "User",
]

# 这里我们把模型统一导出。
# 后面创建表的时候，需要确保这些模型都被导入。
# 否则 SQLAlchemy 不知道有这些表。
# 这是很多新手容易踩的坑。