"""Administrative accounts and roles. All mutations are serialized by the RBAC transaction lock."""

from collections import defaultdict
from typing import Annotated

from fastapi import HTTPException, Path, Query

from app.auth import accounts
from app.auth import schemas as res
from app.auth.dependencies import Current, admin_router
from app.auth.sessions import revoke_all
from app.contracts import Items, Page
from app.storage.db import DB, Limit, Offset, Version, many, one

admin = admin_router(forms=True)
Id = Annotated[int, Path(gt=0, le=9223372036854775807)]


@admin.get("/users", response_model=Page[res.User], summary="分页查找管理员，包含角色和有效会话数")
def users(
    conn: DB,
    q: res.Search | None = None,
    username: res.Search | None = None,
    display_name: res.Search | None = None,
    enabled: bool | None = None,
    role_id: Annotated[int, Query(gt=0, le=9223372036854775807)] | None = None,
    offset: Offset = 0,
    limit: Limit = 50,
):
    filters = {}
    if q:
        filters["strpos(lower(u.username||' '||u.display_name),lower(%s))>0"] = q
    if username:
        filters["strpos(lower(u.username),lower(%s))>0"] = username
    if display_name:
        filters["strpos(lower(u.display_name),lower(%s))>0"] = display_name
    if enabled is not None:
        filters["u.enabled=%s"] = enabled
    if role_id:
        filters["EXISTS(SELECT 1 FROM admin_user_role ur WHERE ur.user_id=u.id AND ur.role_id=%s)"] = (
            role_id
        )
    return accounts.page(
        conn, accounts.USER_SELECT, "admin_user u", filters, offset, limit, "u.id DESC"
    )


@admin.get("/users/{id}", response_model=res.User, summary="查看管理员详情")
def get_user(id: Id, conn: DB):
    return accounts.user(conn, id)


@admin.post("/users", status_code=201, response_model=res.User, summary="创建管理员并分配初始角色")
def create_user(body: res.CreateUser, actor: Current, conn: DB):
    if body.role_ids:
        actor.require("users.assign_roles")
        accounts.check_roles(conn, actor, body.role_ids)
    ident = accounts.create(
        conn, body.username, body.display_name, body.password, body.enabled, body.role_ids
    )
    return accounts.user(conn, ident)


@admin.patch("/users/{id}", response_model=res.User, summary="修改显示名称或启停管理员")
def update_user(id: Id, body: res.EditUser, actor: Current, conn: DB):
    accounts.target(conn, actor, id, body.expected_version)
    accounts.edit_user(conn, id, body.display_name, body.enabled)
    return accounts.user(conn, id)


@admin.put("/users/{id}/password", status_code=204, summary="重置其他管理员密码并撤销其会话")
def reset_password(id: Id, body: res.ResetPassword, actor: Current, conn: DB):
    if id == actor.id:
        raise HTTPException(403, "forbidden")
    accounts.target(conn, actor, id, body.expected_version)
    accounts.reset_password(conn, id, body.new_password)


@admin.put("/users/{id}/roles", response_model=res.User, summary="替换账号的全部角色")
def set_roles(id: Id, body: res.SetRoles, actor: Current, conn: DB):
    accounts.replace_roles(conn, actor, id, body)
    return accounts.user(conn, id)


@admin.delete("/users/{id}/sessions", status_code=204, summary="撤销该账号的全部会话")
def sign_out_user(id: Id, actor: Current, conn: DB):
    accounts.target(conn, actor, id)
    revoke_all(conn, id)


@admin.get("/roles", response_model=Page[res.Role], summary="查询角色、权限和关联管理员数量")
def roles(
    conn: DB,
    q: res.Search | None = None,
    enabled: bool | None = None,
    offset: Offset = 0,
    limit: Limit = 50,
):
    filters = {}
    if q:
        filters["strpos(lower(r.code||' '||r.name),lower(%s))>0"] = q
    if enabled is not None:
        filters["r.enabled=%s"] = enabled
    return accounts.page(conn, accounts.ROLE_SELECT, "admin_role r", filters, offset, limit, "r.id")


@admin.get("/roles/{id}", response_model=res.Role, summary="查询角色详情")
def get_role(id: Id, conn: DB):
    return accounts.role(conn, id)


@admin.post("/roles", response_model=res.Role, status_code=201, summary="创建角色，可同时配置权限")
def create_role(body: res.CreateRole, actor: Current, conn: DB):
    if body.permissions:
        actor.require("roles.assign_permissions")
    row = one(
        conn,
        """INSERT INTO admin_role(code,name,description,enabled) VALUES (%s,%s,%s,%s)
        ON CONFLICT DO NOTHING RETURNING id""",
        (body.code, body.name, body.description, body.enabled),
    )
    if not row:
        raise HTTPException(409, "role_exists")
    if body.permissions:
        accounts.assign_permissions(conn, actor, row["id"], body.permissions)
    return accounts.role(conn, row["id"])


@admin.patch("/roles/{id}", response_model=res.Role, summary="编辑角色信息及启用状态")
def edit_role(id: Id, body: res.EditRole, actor: Current, conn: DB):
    accounts.editable_role(conn, actor, id, body.expected_version)
    conn.execute(
        """UPDATE admin_role SET name=coalesce(%s,name),description=coalesce(%s,description),
        enabled=coalesce(%s,enabled),version=version+1,updated_at=now() WHERE id=%s""",
        (body.name, body.description, body.enabled, id),
    )
    return accounts.role(conn, id)


@admin.delete("/roles/{id}", status_code=204, summary="删除未分配的自定义角色")
def delete_role(id: Id, expected_version: Version, actor: Current, conn: DB):
    row = accounts.editable_role(conn, actor, id, expected_version)
    if row["is_system"]:
        raise HTTPException(409, "system_role_protected")
    if row["user_count"]:
        raise HTTPException(409, "role_in_use")
    conn.execute("DELETE FROM admin_role WHERE id=%s", (id,))


@admin.put("/roles/{id}/permissions", response_model=res.Role, summary="替换角色权限，下一次请求生效")
def set_permissions(id: Id, body: res.SetPermissions, actor: Current, conn: DB):
    accounts.editable_role(conn, actor, id, body.expected_version)
    accounts.assign_permissions(conn, actor, id, body.permissions)
    conn.execute("UPDATE admin_role SET version=version+1,updated_at=now() WHERE id=%s", (id,))
    return accounts.role(conn, id)


@admin.get("/permissions", response_model=Items[res.Module], summary="按业务模块查询可分配的权限")
def permissions(conn: DB):
    groups = defaultdict(list)
    for item in many(
        conn, "SELECT module,code,name,description,sort_order FROM admin_permission ORDER BY sort_order"
    ):
        groups[item.pop("module")].append(item)
    return {"items": [{"module": name, "items": items} for name, items in groups.items()]}
