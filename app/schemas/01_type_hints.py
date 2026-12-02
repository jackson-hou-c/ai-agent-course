
# Python 的 Type Hint 默认只是类型提示，不是运行时强校验。
def add(a:int,b:int)-> int:
    return a+ b


result = add("2","3")
print(result)

from typing import Any

tags:list[str] = ["aa","ss"]
user:dict[str,Any]={
    "name":"hou",
    "age":10
}

print(tags)
print(user)