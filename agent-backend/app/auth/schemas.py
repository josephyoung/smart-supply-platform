"""Public console contracts. Credential fields never appear in response models."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, SecretStr, StringConstraints, model_validator

from app.storage.db import Form, Text, Version

Label = Annotated[
    str,
    StringConstraints(
        strict=True, strip_whitespace=True, min_length=1, max_length=128, pattern=r"^[^\x00-\x1f\x7f]+$"
    ),
]
Username = Annotated[Label, Field(description="登录名，去除首尾空格，区分大小写，创建后不可改名")]
Search = Annotated[Text, StringConstraints(pattern=r"^[^\x00]+$")]
Expected = Annotated[Version, Field(description="最近读取的 version，过期时返回 409 stale_version")]
Created = Annotated[datetime, Field(description="创建时间，带时区的 ISO 8601")]
LastLogin = Annotated[datetime | None, Field(description="最近一次成功登录时间，从未登录为 null")]
IP = Annotated[str | None, Field(description="客户 IP，仅采信指定代理转发的信息，无法判定时为 null")]
Password = Annotated[SecretStr, Field(min_length=1, max_length=512, description="原密码，原样校验")]
NewPassword = Annotated[
    SecretStr, Field(min_length=15, max_length=512, description="新密码，15 至 512 个字符")
]
RoleIds = list[Annotated[int, Field(gt=0, le=9223372036854775807)]]
Codes = list[Annotated[str, StringConstraints(min_length=1, max_length=80, pattern=r"^[^\x00]+$")]]
Description = Annotated[str, StringConstraints(max_length=500, pattern=r"^[^\x00]*$")]


class Login(Form):
    username: Username
    password: Password


class Name(BaseModel):
    username: str = Field(description="登录时使用的账号名")


class ChangePassword(Form):
    current_password: Password
    new_password: NewPassword


class ResetPassword(Form):
    expected_version: Expected
    new_password: NewPassword


class CreateUser(Form):
    username: Username
    display_name: Label = Field(description="管理员显示名称")
    password: NewPassword
    enabled: bool = Field(True, description="创建后是否立即启用")
    role_ids: RoleIds = Field(default_factory=list, description="非空时另外需要 users.assign_roles")


class EditUser(Form):
    expected_version: Expected
    display_name: Label | None = Field(None, description="新显示名称，省略保留原值")
    enabled: bool | None = Field(None, description="是否启用，省略保留原状态")

    @model_validator(mode="after")
    def not_empty(self):
        if self.display_name is None and self.enabled is None:
            raise ValueError("missing_changes")
        return self


class SetRoles(Form):
    expected_version: Expected
    role_ids: RoleIds = Field(description="完整角色 ID 列表，空数组解除全部角色")


class RoleSummary(BaseModel):
    id: int = Field(description="角色 ID")
    code: str = Field(description="稳定的角色代码")
    name: str = Field(description="角色名称")
    enabled: bool = Field(description="是否已启用")


class Profile(Name):
    id: int = Field(description="当前管理员 ID")
    display_name: str = Field(description="管理员显示名称")
    roles: list[RoleSummary] = Field(description="当前生效的角色")
    permissions: list[str] = Field(description="启用角色的去重权限并集，前端按此控制菜单和操作")
    last_login_at: LastLogin
    created_at: Created


class User(Name):
    id: int = Field(description="管理员 ID")
    display_name: str = Field(description="管理员显示名称")
    enabled: bool = Field(description="是否已启用")
    roles: list[RoleSummary] = Field(description="账号关联的全部角色，含停用角色")
    active_sessions: int = Field(description="未撤销且未过期的会话数")
    last_login_at: LastLogin
    last_login_ip: str | None = Field(description="最近一次成功登录的 IP")
    created_at: Created
    updated_at: datetime = Field(description="最近修改时间")
    password_changed_at: datetime = Field(description="密码最近设置时间")
    version: int = Field(description="记录版本，修改时作为 expected_version 传回")


class CreateRole(Form):
    code: str = Field(description="角色代码，创建后不可修改", pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    name: Label = Field(description="唯一角色名称")
    description: Description = Field("", description="角色用途")
    enabled: bool = Field(True, description="创建后是否立即启用")
    permissions: Codes = Field(
        default_factory=list, description="权限代码，非空时需要 roles.assign_permissions"
    )


class EditRole(Form):
    expected_version: Expected
    name: Label | None = Field(None, description="新角色名称")
    description: Description | None = Field(None, description="角色用途，空字符串表示清除")
    enabled: bool | None = Field(None, description="是否启用，省略保留原状态")

    @model_validator(mode="after")
    def not_empty(self):
        if self.name is None and self.description is None and self.enabled is None:
            raise ValueError("missing_changes")
        return self


class SetPermissions(Form):
    expected_version: Expected
    permissions: Codes = Field(description="完整权限代码列表，空数组清空权限")


class Role(RoleSummary):
    description: str = Field(description="角色用途")
    is_system: bool = Field(description="内置角色标识，内置角色不可删除")
    user_count: int = Field(description="关联管理员总数，包含停用账号")
    permissions: list[str] = Field(description="角色配置的权限代码，停用时不生效")
    version: int = Field(description="记录版本，修改时作为 expected_version 传回")
    created_at: Created
    updated_at: datetime = Field(description="最近修改时间")


class Permission(BaseModel):
    code: str = Field(description="提交授权时使用的权限代码")
    name: str = Field(description="权限名称")
    description: str = Field(description="权限覆盖的业务操作")
    sort_order: int = Field(description="显示顺序，升序")


class Module(BaseModel):
    module: str = Field(description="权限分组名称")
    items: list[Permission] = Field(description="组内可配置权限")


class Online(Name):
    id: UUID = Field(description="会话记录标识，仅用于管理，无法用于登录")
    user_id: int = Field(description="登录的管理员 ID")
    created_at: Created
    expires_at: datetime = Field(description="固定到期时间")
    last_active_at: datetime = Field(description="最近活动时间，最多每五分钟更新一次")
    ip_address: IP
    user_agent: str = Field(description="客户端上报的浏览器标识，最多 512 个字符")
    current: bool = Field(description="是否为本次调用所用会话")


class LoginEvent(Name):
    id: int = Field(description="登录日志 ID")
    user_id: int | None = Field(description="匹配到的管理员 ID，无法关联时为 null")
    event: Literal["login", "logout"] = Field(description="登录尝试或有效会话退出")
    ip_address: IP
    user_agent: str = Field(description="客户端上报的浏览器标识，最多 512 个字符")
    success: bool = Field(description="操作是否成功")
    failure_reason: str | None = Field(description="失败原因代码，成功时为 null")
    created_at: Created


class Operation(BaseModel):
    id: int = Field(description="操作日志 ID")
    user_id: int | None = Field(description="操作者 ID，未认证或 CLI 操作为 null")
    username: str | None = Field(description="操作账号，命令行操作为 [CLI]")
    module: str = Field(description="模块代码，如 products")
    action: str = Field(description="操作代码，如 products.create")
    resource_type: str = Field(description="资源类别")
    resource_id: str | None = Field(description="可识别的记录标识，无单一目标时可为 null")
    method: str = Field(description="HTTP 方法或 CLI")
    path: str = Field(description="路径模板或维护命令，不含查询串")
    result: Literal["success", "denied", "failed"] = Field(description="成功、访问被拒或执行失败")
    status_code: int = Field(description="响应状态码")
    ip_address: IP
    request_id: UUID = Field(description="关联响应 X-Request-ID 的请求标识")
    created_at: Created


class Error(BaseModel):
    detail: str = Field(description="稳定的错误代码")
