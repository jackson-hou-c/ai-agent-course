import asyncio


async def generate_numbers():
    for i in range(5):
        await asyncio.sleep(0.5)
        yield i


async def main():
    async for num in generate_numbers():
        print(num)


asyncio.run(main())