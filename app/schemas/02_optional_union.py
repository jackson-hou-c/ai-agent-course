def get_username(id:int)-> str|None:
    if id == 1:
        return "hou"
    return None

result = get_username(1)
print(result)


# Optional 不是“可不传”的意思

from pydantic import BaseModel

class UserA(BaseModel):
    name: str|None
    age: int|None = 18

user = UserA(name="hou")
print(user.age)

# Union 多类型--老写法value: Union[int, str]
def parse(info:str|int)->str:
    return str(info)

print(parse(222))
print(parse("3232"))