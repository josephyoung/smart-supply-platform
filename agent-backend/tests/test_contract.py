from app.main import app
from app.storage.db import today


def test_supporting_routes(api):
    assert api.get("/health/live").is_success
    assert api.get("/openapi.json").json()["paths"] == app.openapi()["paths"]
    assert api.get("/admin/products").json()["total"] == 10
    assert len(api.get("/v1/products/h100/references").json()) == 4
    assert api.get("/admin/fx/" + str(today())).json()["version"] == 0
    api.put(
        "/admin/fx/" + str(today()), json={"rate": "7.125", "expected_version": 0}
    ).raise_for_status()
    assert api.get("/admin/fx/" + str(today()) + "/history").json()[0]["rate"] == "7.1250"
    assert len(api.get("/admin/market-rules").json()["items"]) == 4
    assert api.get("/admin/products/h100/references/EUROPE/history").json() == []
    assert api.get("/admin/media").json()["total"] == 0
    assert api.get("/admin/company").json()["counts"]["strengths"] == 3
    assert api.get("/admin/company/intro").json()["section"] == "intro"
    assert api.get("/admin/company/strengths").json()["total"] == 3
    item = api.post("/admin/company/strengths/items", json={"title": "优势", "markdown": "内容"}).json()
    assert api.get("/admin/company/strengths/items/" + str(item["id"])).json()["title"] == "优势"
    assert api.post("/admin/markdown/preview", json={"markdown": "![image](assets/rack.webp)"}).json()[
        "images"
    ]
    assert api.get("/assets/rack.webp").headers["content-type"] == "image/webp"
    assert len(api.get("/admin/news-categories").json()["items"]) == 4
    source = api.get("/admin/news-sources").json()["items"][0]
    url = "/admin/news-sources/" + source["id"]
    assert api.patch(url, json={"expected_version": 1, "enabled": False}).json()["version"] == 2
    api.delete(url + "?expected_version=2").raise_for_status()
    assert not api.get("/admin/news-sources").json()["items"]


def test_no_migration_target_and_disabled_classifier(api):
    for group in api.get("/admin/news-categories").json()["items"]:
        if group["id"] != "customs":
            api.patch(
                "/admin/news-categories/" + group["id"], json={"expected_version": 1, "enabled": False}
            ).raise_for_status()
    story = {
        "source_id": "demo",
        "url": "https://example.org/x",
        "title": "海关",
        "source_name": "来源",
        "category_id": "customs",
        "markdown": "摘要\n\n正文\n\n![x](assets/rack.webp)",
    }
    api.post("/admin/news", json=story).raise_for_status()
    assert (
        api.delete("/admin/news-categories/customs?expected_version=1").json()["detail"]["code"]
        == "no_enabled_target"
    )
    assert (
        api.patch("/admin/news/1", json={"expected_version": 1, "category_id": "nvidia"}).status_code
        == 409
    )
    api.patch("/admin/news/1", json={"expected_version": 1, "category_id": None}).raise_for_status()
    assert api.get("/admin/news?category_id=unclassified").json()["total"] == 1
