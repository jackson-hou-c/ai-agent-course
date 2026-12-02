import asyncio


async def call_llm():
    print("开始调用大模型")
    await asyncio.sleep(5)
    return "AI 回答"

async def call_backup_model():
    print("调用备用模型")
    await asyncio.sleep(1)
    return "备用模型回答"


async def main():
    try:
        result = await asyncio.wait_for(
            call_llm(),
            timeout=2
        )
        # print(result)
    except asyncio.TimeoutError:
        print("调用大模型超时")
        result = await call_backup_model()

    print(result)


asyncio.run(main())

# AI 场景里的超时降级

# GPT-4o 超时
#  ↓
# 切换 GPT-4o-mini

# Claude 超时
#  ↓
# 切换 DeepSeek

# 远程模型超时
#  ↓
# 切换本地模型

