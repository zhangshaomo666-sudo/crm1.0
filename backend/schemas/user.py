from pydantic import BaseModel, ConfigDict

class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: str
    name: str
    job_title: str
    role: str
    department_id: str


class CurrentUserRead(UserRead):
    permissions: dict[str, bool]


class DirectoryUserRead(UserRead):
    actions: list[str]
