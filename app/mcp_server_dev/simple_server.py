from mcp.server import MCPServer


mcp = MCPServer("Simple MCP Server")


@mcp.tool()
def add(a: int, b: int) -> int:
    """两个数字相加。"""
    return a + b


@mcp.resource("greeting://{name}")
def greeting(name: str) -> str:
    """根据姓名生成问候语。"""
    return f"Hello, {name}!"