import asyncio
import httpx


async def fetch_url(url: str) -> int:
    async with httpx.AsyncClient() as client:
        response = await client.get(url)
        return response.status_code


async def main():
    status_code = await fetch_url("https://example.com")
    print(status_code)


asyncio.run(main())

# async with 打开 HTTP 客户端
# await client.get 发送请求
# 自动关闭连接