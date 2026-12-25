"""Each administrative operation is registered by its exact method and route template."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Policy:
    action: str
    requires: tuple[str, ...]
    conditional: str = ""


def rule(action: str, *codes: str, when: str = "") -> Policy:
    return Policy(action, codes, when)


# Paths are relative to /admin. Field-dependent checks use validated request models.
POLICIES = {
    "GET /account": rule("account.view"),
    "PUT /account/password": rule("account.change_password"),
    "GET /products": rule("products.list", "products.read"),
    "GET /products/{sku}": rule("products.detail", "products.read"),
    "POST /products": rule(
        "products.create", "products.write", when="附带底价或对客价还需 products.price"
    ),
    "PATCH /products/{sku}": rule(
        "products.edit", "products.write", when="编辑底价还需 products.price"
    ),
    "PUT /products/{sku}/daily-quote": rule(
        "products.quote", "products.write", when="编辑底价还需 products.price"
    ),
    "PUT /products/{sku}/platform-price": rule("products.retail", "products.price"),
    "GET /quote-imports/sample": rule("products.sample", "products.read"),
    "POST /quote-imports/preview": rule("products.preview", "products.import", "products.read"),
    "POST /quote-imports/file": rule("products.upload", "products.import", "products.read"),
    "POST /quote-imports/{ident}/apply": rule(
        "products.apply", "products.import", "products.write", "products.price"
    ),
    "GET /fx/{day}": rule("fx.view", "fx.read"),
    "PUT /fx/{day}": rule("fx.update", "fx.write"),
    "GET /fx/{day}/history": rule("fx.history", "fx.read"),
    "PUT /fx/{day}/cross/{currency}": rule("fx.cross", "fx.write"),
    "GET /market-rules": rule("market.rules", "market.read"),
    "POST /market-rules": rule("market.create_region", "market.rules", "collection.schedule"),
    "DELETE /market-rules/{region}": rule(
        "market.archive_region", "market.rules", "collection.schedule"
    ),
    "PATCH /market-rules": rule(
        "market.edit_regions",
        "market.rules",
        when="提交启停、归档、间隔或有效期还需 collection.schedule",
    ),
    "GET /products/{sku}/references": rule("market.view", "market.read"),
    "PATCH /products/{sku}/references": rule("market.edit", "market.write"),
    "GET /products/{sku}/references/{region}/history": rule("market.history", "market.read"),
    "GET /news": rule("news.list", "news.read"),
    "GET /news/{ident}": rule("news.detail", "news.read"),
    "POST /news": rule("news.create", "news.write", when="直接发布还需 news.publish"),
    "PATCH /news/{ident}": rule("news.edit", "news.write", when="编辑已上架资讯还需 news.publish"),
    "PUT /news/{ident}/visibility": rule("news.publish", "news.publish"),
    "GET /news-categories": rule("news.categories", "news.read"),
    "GET /news-categories/preview": rule("news.navigation", "news.read"),
    "POST /news-categories": rule("news.create_category", "news.categories"),
    "PATCH /news-categories/{ident}": rule("news.edit_category", "news.categories"),
    "DELETE /news-categories/{ident}": rule("news.delete_category", "news.categories"),
    "GET /news-sources": rule("news.sources", "news.read"),
    "POST /news-sources": rule("news.create_source", "news.sources", "collection.schedule"),
    "PATCH /news-sources/{ident}": rule(
        "news.edit_source", "news.sources", when="提交启停或间隔还需 collection.schedule"
    ),
    "DELETE /news-sources/{ident}": rule("news.delete_source", "news.sources", "collection.schedule"),
    "GET /company": rule("company.view", "company.read"),
    "GET /company/{section}": rule("company.section", "company.read"),
    "GET /company/{section}/items/{ident}": rule("company.detail", "company.read"),
    "PUT /company/{section}": rule("company.update", "company.write"),
    "POST /company/{section}/items": rule("company.create", "company.write"),
    "PATCH /company/{section}/items/{ident}": rule("company.edit", "company.write"),
    "DELETE /company/{section}/items/{ident}": rule("company.delete", "company.write"),
    "GET /media": rule("media.list", "media.read"),
    "GET /media/{ident}/uses": rule("media.uses", "media.read"),
    "POST /media": rule("media.upload", "media.upload"),
    "DELETE /media/{ident}": rule("media.delete", "media.delete"),
    "POST /markdown/preview": rule("media.preview_markdown", "media.read"),
    "POST /markdown/import": rule("media.import_markdown", "media.upload"),
    "GET /collection-settings": rule("collection.settings", "collection.settings"),
    "PATCH /collection-settings": rule("collection.configure", "collection.settings"),
    "GET /collection-health": rule("collection.health", "collection.read"),
    "GET /agent-usage": rule("collection.usage", "collection.usage"),
    "GET /agent-prompts": rule("collection.prompts", "collection.prompts"),
    "GET /agent-prompts/{kind}": rule("collection.prompt", "collection.prompts"),
    "PATCH /agent-prompts/{kind}": rule("collection.edit_prompt", "collection.prompts"),
    "GET /fx-schedule": rule("collection.schedule", "collection.read"),
    "PATCH /fx-schedule": rule("collection.edit_schedule", "collection.schedule"),
    "POST /fx-runs": rule(
        "collection.fx", "collection.run", when="临时覆盖提示词还需 collection.prompts"
    ),
    "POST /market-runs": rule(
        "collection.market", "collection.run", when="临时覆盖提示词还需 collection.prompts"
    ),
    "POST /news-runs": rule(
        "collection.news", "collection.run", when="临时覆盖提示词还需 collection.prompts"
    ),
    "GET /runs": rule(
        "collection.list",
        "collection.read",
        when="查看临时提示词需 collection.prompts，用量需 collection.usage",
    ),
    "GET /runs/{ident}": rule(
        "collection.detail",
        "collection.read",
        when="查看临时提示词需 collection.prompts，用量需 collection.usage",
    ),
    "POST /runs/{ident}/retry": rule(
        "collection.retry",
        "collection.retry",
        "collection.run",
        when="继承临时提示词还需 collection.prompts",
    ),
    "GET /users": rule("users.list", "users.read"),
    "GET /users/{id}": rule("users.detail", "users.read"),
    "POST /users": rule("users.create", "users.create", when="分配非空角色还需 users.assign_roles"),
    "PATCH /users/{id}": rule("users.update", "users.update"),
    "PUT /users/{id}/password": rule("users.reset_password", "users.reset_password"),
    "PUT /users/{id}/roles": rule("users.assign_roles", "users.assign_roles"),
    "DELETE /users/{id}/sessions": rule("users.revoke_sessions", "users.revoke_sessions"),
    "GET /roles": rule("roles.list", "roles.read"),
    "GET /roles/{id}": rule("roles.detail", "roles.read"),
    "POST /roles": rule(
        "roles.create", "roles.write", when="分配非空权限还需 roles.assign_permissions"
    ),
    "PATCH /roles/{id}": rule("roles.update", "roles.write"),
    "DELETE /roles/{id}": rule("roles.delete", "roles.write"),
    "PUT /roles/{id}/permissions": rule("roles.assign_permissions", "roles.assign_permissions"),
    "GET /permissions": rule("roles.catalog", "roles.read"),
    "GET /sessions": rule("sessions.list", "sessions.read"),
    "DELETE /sessions/{id}": rule("sessions.revoke", "sessions.revoke"),
    "GET /logs/login": rule("audit.login", "audit.login.read"),
    "GET /logs/operations": rule("audit.operations", "audit.operation.read"),
    "GET /logs/operations/{id}": rule("audit.detail", "audit.operation.read"),
}
