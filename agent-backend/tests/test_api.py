import io

import pytest
from PIL import Image

from app.storage.db import db, migrate, today


def read(response):
    assert response.is_success, response.text
    return response.json()


def test_catalogue(api, browser, monkeypatch):
    assert read(api.get("/health/ready"))["status"] == "ready"
    migrate()
    assert len(read(api.get("/v1/services"))["items"]) == 5
    monkeypatch.setenv("SUPPLY_ADMIN_TOKEN", "owner")
    with browser() as anonymous:
        for token in ("other", "owner"):
            assert (
                anonymous.get(
                    "/admin/products", headers={"Authorization": "Bearer " + token}
                ).status_code
                == 401
            )
    assert read(api.get("/v1/products"))["total"] == 10
    p = {
        "sku": "new",
        "brand": "NVIDIA",
        "series": "Future",
        "name": "Next X",
        "owner_floor_cny": "100.00",
        "domestic": 0,
    }
    item = read(api.post("/admin/products", json=p))
    assert item["version"] == 1
    assert api.post("/admin/products", json={**p, "sku": "dup", "name": "next x"}).status_code == 409
    assert api.post("/admin/products", json={**p, "name": "test,1"}).status_code == 422
    assert api.get("/v1/products?stock=any").json()["total"] == 0
    row = read(api.get("/v1/products/new"))
    assert row["platform_price_cny"] is None and row["overseas"] is None and row["domestic"] == 0
    assert "owner_floor_cny" not in row and len(row["references"]) == 4
    assert read(api.get("/v1/series"))["items"][-1]["series"] == "Future"
    read(
        api.put(
            "/admin/products/new/platform-price",
            json={"expected_version": 1, "platform_price_cny": "150"},
        )
    )
    read(
        api.patch(
            "/admin/products/new", json={"expected_version": 2, "overseas": 1, "owner_floor_cny": "110"}
        )
    )
    row = read(
        api.get(
            "/v1/products",
            params={"q": "nViDIA X next", "series": "Future", "stock": "overseas", "order": "desc"},
        )
    )
    assert row["total"] == 1 and row["items"][0]["platform_price_cny"] == "150.00"
    assert read(api.get("/v1/products?stock=domestic"))["total"] == 0
    assert read(api.get("/v1/products?order=asc"))["items"][0]["sku"] == "new"


def test_create_product_with_independent_customer_price(api):
    url = "/admin/products"
    product = {
        "name": "一体机",
        "series": "新品",
        "active": True,
        "owner_floor_cny": "80000.00",
        "platform_price_cny": "98000.25",
        "domestic": 5,
        "overseas": 0,
    }
    invalid = api.post(url, json={**product, "platform_price_cny": "1.123"})
    assert invalid.status_code == 422
    assert read(api.get(url, params={"q": "一体机"}))["total"] == 0
    item = read(api.post(url, json=product))
    assert item["version"] == 1
    assert item["owner_floor_cny"] == "80000.00"
    assert item["platform_price_cny"] == "98000.25"
    sku = item["sku"]
    public = read(api.get("/v1/products/" + sku))
    assert "owner_floor_cny" not in public
    assert public["platform_price_cny"] == "98000.25"
    assert public["domestic"] == 5 and public["overseas"] == 0
    changed = read(api.patch(url + "/" + sku, json={"expected_version": 1, "owner_floor_cny": "80700"}))
    assert changed["platform_price_cny"] == "98000.25"
    assert (
        api.patch(url + "/" + sku, json={"expected_version": 2, "platform_price_cny": "9"}).status_code
        == 422
    )
    free = read(api.post(url, json={"name": "样机", "series": "新品", "platform_price_cny": "0"}))
    assert free["owner_floor_cny"] is None and free["platform_price_cny"] == "0.00"


def test_import(api):
    path = "/admin/quote-imports"
    sample = read(api.get(path + "/sample"))["content"]
    assert not read(api.post(path + "/preview", json={"content": sample + "\nunknown,1,1,1"}))[
        "can_apply"
    ]
    assert not read(api.post(path + "/preview", json={"content": sample + "\nH100 SXM,1,1,1"}))[
        "can_apply"
    ]
    assert api.post(path + "/preview", json={"content": "bad"}).status_code == 422
    data = "\ufeff型号,今日底价,国内仓库存,海外仓库存\r\nH100 SXM,108.51,0,\r\nH200 SXM,9,2,4"
    entry = read(api.post(path + "/file", files={"file": ("test.csv", data.encode())}))
    assert entry["changes"][0]["before"]["owner_floor_cny"] is None
    assert entry["can_apply"]
    apply = path + "/" + entry["id"] + "/apply"
    assert read(api.post(apply)) == read(api.post(apply))
    p = read(api.get("/admin/products/h100"))
    assert p["owner_floor_cny"] == "108.51" and p["domestic"] == 0 and p["overseas"] is None
    next_id = read(api.post(path + "/preview", json={"content": sample}))["id"]
    read(api.put("/admin/products/h200/daily-quote", json={"expected_version": 2, "domestic": 5}))
    assert api.post(path + "/" + next_id + "/apply").status_code == 409
    assert read(api.get("/admin/products/h100"))["owner_floor_cny"] == "108.51"


def test_exchange(api):
    url = "/admin/products/h100/references"
    prices = {"CN_MAINLAND": 23600, "NORTH_AMERICA": 23900, "EUROPE": 24400}
    rows = read(
        api.patch(
            url, json={"changes": {k: {"value": v, "expected_version": 0} for k, v in prices.items()}}
        )
    )
    assert rows[1]["conversion_status"] == "missing_fx"
    fx = f"/admin/fx/{today()}"
    for rate in ("0", "-1", "7.12345"):
        assert api.put(fx, json={"expected_version": 0, "rate": rate}).status_code == 422
    read(api.put(fx, json={"rate": "7.1200", "expected_version": 0}))
    assert read(api.get(url))[1]["reference_cny"] == "170168.00"
    read(api.put(fx, json={"rate": 7, "expected_version": 1}))
    read(
        api.patch(
            "/admin/products/h100", json={"name": "H100 update", "series": "S", "expected_version": 1}
        )
    )
    d = read(api.get("/v1/products/h100"))
    assert d["references"][1]["reference_cny"] == "167300.00"
    assert d["global_reference_min_usd"] == "23600.00" and d["starting_at"]
    read(
        api.patch(
            url,
            json={
                "changes": {
                    k: {"value": None, "expected_version": 1} for k in ("EUROPE", "CN_MAINLAND")
                }
            },
        )
    )
    assert not read(api.get("/v1/products/h100"))["starting_at"]
    assert read(api.get("/admin/runs"))["items"] == []


def test_manual_news_without_external_link(api):
    draft = {
        "source_id": "manual",
        "external_id": "local-draft-1",
        "source_name": "本站",
        "title": "现货入仓",
        "markdown": "入仓记录\n\n![仓库](/assets/warehouse.webp)",
    }
    url = "/admin/news"
    for invalid in [
        {"source_id": "external"},
        {"external_id": None},
        {"external_id": " "},
        {"url": "javascript:alert(1)"},
        {"markdown": "只有文字"},
    ]:
        assert api.post(url, json={**draft, **invalid}).status_code == 422
    first = read(api.post(url, json=draft))
    assert first["added"] and first["url"] is None and not first["visible"]
    public = f"/v1/news/{first['id']}"
    assert api.get(public).status_code == 404
    replay = read(api.post(url, json=draft))
    assert not replay["added"] and replay["id"] == first["id"]
    conflict = read(api.post(url, json={**draft, "title": "重试前修改的稿件"}))
    assert not conflict["added"] and conflict["title"] == draft["title"]
    with db() as conn:
        revisions = conn.execute(
            "SELECT payload FROM source_revision WHERE article_id=%s", (first["id"],)
        ).fetchall()
        assert [row["payload"]["title"] for row in revisions] == [draft["title"]]
    second = read(api.post(url, json={**draft, "external_id": "local-draft-2", "title": "到货"}))
    assert second["added"] and second["id"] != first["id"]
    assert read(api.get(url))["total"] == 2
    read(api.put(f"{url}/{first['id']}/visibility", json={"visible": True, "expected_version": 1}))
    article = read(api.get(public))
    assert article["url"] is None and article["source_name"] == "本站"
    assert article["body_image"] == "/assets/warehouse.webp"


def test_categories_and_news(api):
    cats = "/admin/news-categories"
    url = "/admin/news"
    for name in ("全部", "全部分类", "待分类"):
        assert api.post(cats, json={"name": name}).status_code == 422
    new = read(api.post(cats, json={"name": "X", "sort": 0}))
    cid = new["id"]
    doc = {
        "source_id": "a",
        "url": "https://example.org/1",
        "title": "标题",
        "source_name": "news",
        "category_id": cid,
        "markdown": "## 摘要\n\n摘要\n\n## 正文\n\n![a](../智能供应链平台原型/assets/body-vera.webp)\n\n内容",
        "visible": True,
        "tags": ["#nvidia, NVIDIA", "＃价格"],
    }
    n = read(api.post(url, json=doc))
    assert n["tags"] == ["nvidia", "价格"]
    ident = str(n["id"])
    path = url + "/" + ident
    assert read(api.get("/v1/news/categories")) == read(api.get(cats + "/preview"))
    assert (
        api.patch(
            path, json={"expected_version": 1, "markdown": "![x](assets/missing.webp)"}
        ).status_code
        == 422
    )
    read(api.patch(path, json={"expected_version": 1, "title": "人工稿", "tags": []}))
    read(api.patch(cats + "/" + cid, json={"expected_version": 1, "enabled": False}))
    assert len(read(api.get("/v1/news/categories"))["items"]) == 1
    assert read(api.get("/v1/news"))["total"] == 1
    read(api.put(path + "/visibility", json={"visible": False, "expected_version": 2}))
    assert api.get("/v1/news/" + ident).status_code == 404
    n = read(api.post(url, json=doc))
    assert not n["added"] and n["title"] == "人工稿" and not n["visible"] and not n["tags"]
    assert read(api.get(url, params={"category_id": cid}))["total"] == 1
    assert api.delete(cats + "/" + cid + "?expected_version=2").status_code == 409
    assert read(api.delete(cats + "/" + cid + "?expected_version=2&target_id=compute"))["migrated"] == 1
    assert read(api.get(path))["category_id"] == "compute"
    for i in (2, 3):
        read(
            api.post(
                url,
                json={
                    **doc,
                    "category_id": None,
                    "url": f"https://example.org/{i}",
                    "published_at": "2026-12-01T00:00:00Z",
                },
            )
        )
    for order in ("asc", "desc"):
        assert [r["id"] for r in read(api.get(url + "?order=" + order))["items"]] == [2, 3, 1]


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "GIF", "WEBP"])
def test_media(api, fmt):
    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, format=fmt)

    def upload():
        return read(api.post("/admin/media", files={"file": ("duplicate.png", buf.getvalue())}))

    img = upload()
    assert img["id"] != upload()["id"]
    assert api.get(img["url"]).content == buf.getvalue()
    assert api.post("/admin/media", files={"file": ("fake.png", b"broken")}).status_code == 422
    intro = "/admin/company/intro"
    strength = "/admin/company/strengths/items"
    read(api.put(intro, json={"expected_version": 1, "markdown": img["markdown"]}))
    item = read(
        api.post(
            strength,
            json={"title": "服务", "markdown": img["markdown"] + "\n\n段落\n\n![b](assets/rack.webp)"},
        )
    )
    view = read(api.get(f"/v1/company/strengths/{item['id']}"))
    assert view["cover"] == img["url"] and view["html"].count("<img") == 1 and "段落" in view["html"]
    path = "/admin/media/" + img["id"]
    assert len(read(api.get(path + "/uses"))["items"]) == 2
    assert api.delete(path).status_code == 409
    read(api.put(intro, json={"expected_version": 2, "markdown": "简介"}))
    read(api.delete(strength + f"/{item['id']}?expected_version=1"))
    assert (
        api.request("DELETE", path, json={"section": "intro", "markdown": img["markdown"]}).status_code
        == 409
    )
    read(api.delete(path))
    assert api.get(img["url"]).status_code == 404


def test_company(api):
    text = "正文 <script>x</script>\n\n![a](assets/exhibit.webp)"
    uploaded = read(api.post("/admin/markdown/import", files={"file": ("a.markdown", text.encode())}))
    assert "<script>" not in uploaded["html"]
    path = "/admin/company/exhibitions/items"
    for i, t in enumerate(["国内展会", "线上活动", "海外展会"]):
        event = read(
            api.post(
                path,
                json={
                    "title": t,
                    "type": t,
                    "date": f"2027-10-0{i + 1}",
                    "place": "城市",
                    "markdown": text,
                },
            )
        )
        assert read(api.get("/v1/company/exhibitions/" + str(event["id"])))["title"] == t
    assert read(api.get("/v1/company"))["exhibitions"][0]["type"] == "海外展会"
    assert len(read(api.get("/v1/company/exhibitions", params={"type": "线上活动"}))["items"]) == 2
    assert api.post(path, json={"title": "bad", "markdown": "md"}).status_code == 422
    read(api.put("/admin/company/overview", json={"expected_version": 1, "markdown": text}))
    item = read(api.post("/admin/company/credentials/items", json={"title": "资格", "markdown": text}))
    read(
        api.patch(
            "/admin/company/credentials/items/" + str(item["id"]),
            json={"expected_version": 1, "title": "新"},
        )
    )
    assert read(api.get("/v1/company"))["counts"]["credentials"] == 7


def test_fx_periods(api):
    with db() as conn:
        conn.execute("""INSERT INTO fx(day,version,rate) VALUES
            ('2023-12-31',1,6), ('2024-01-01',1,7), ('2024-02-01',1,7.1),
            ('2024-02-29',1,7.2), ('2024-02-29',2,7.3), ('2025-01-01',1,8)""")
    url = "/admin/fx/2024-02-29/history"

    def rates(period):
        return [r["rate"] for r in read(api.get(url, params={"period": period}))]

    assert rates("day") == ["7.3000", "7.2000"]
    assert rates("month") == ["7.3000", "7.1000"]
    assert rates("year") == ["7.3000", "7.0000"]


def test_company_defaults(api):
    board = read(api.get("/v1/company"))
    assert board["counts"] == {"strengths": 3, "credentials": 6, "exhibitions": 4}
    assert "科研院所" in board["intro"]["markdown"]
    assert "主营产品" in board["overview"]["markdown"]
    assert board["strengths"][0]["cover"] == "/assets/inspection.webp"
    assert board["exhibitions"][0]["title"] == "算力基础设施展"


def test_company_seed_preserves_existing_board(api):
    with db() as conn:
        conn.execute("DELETE FROM company WHERE section NOT IN ('intro','overview')")
        conn.execute("UPDATE company SET markdown = '自有内容' WHERE section = 'intro'")
        conn.execute("DELETE FROM migration WHERE name = '008_company.sql'")
    migrate()
    board = read(api.get("/v1/company"))
    assert board["intro"]["markdown"] == "自有内容"
    assert board["strengths"] == []
