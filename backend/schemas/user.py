from pydantic import BaseModel, ConfigDict

from backend.models import Role


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: str
    name: str
    job_title: str
    role: Role
    department_id: str


class CurrentUserRead(UserRead):
    permissions: dict[str, bool]
