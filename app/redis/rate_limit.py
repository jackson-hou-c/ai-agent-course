from redis.asyncio import Redis

from app.core.config import settings
from app.redis.keys import rate_limit_key


async def check_rate_limit(
    redis: Redis,
    user_id: str,
    api_name: str,
) -> tuple[bool, int, int]:
    key = rate_limit_key(user_id=user_id, api_name=api_name)

    current = await redis.incr(key)

    if current == 1:
        await redis.expire(key, settings.rate_limit_window_seconds)

    ttl = await redis.ttl(key)

    allowed = current <= settings.rate_limit_max_requests

    return allowed, current, ttl


# 用户第一次请求
#  ↓
# INCR key 得到 1
#  ↓
# 设置过期时间 60 秒
#  ↓
# 后续请求继续 INCR
#  ↓
# 超过 20 次就拒绝