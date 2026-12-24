"""Build a revision-scoped task from saved configuration. No website selection."""

from typing import NamedTuple
from urllib.parse import urlsplit

from app.agents.runtime import Attachment
from app.domain import news_card
from app.jobs import news_collection
from app.storage.db import db, many, one, today


class Plan(NamedTuple):
    rule: dict
    product: dict | None
    context: dict


def settings(conn, job):
    profile = one(conn, "SELECT * FROM agent_prompt WHERE kind=%s FOR SHARE", (job["kind"],))
    if not profile or profile["version"] != job["prompt_version"]:
        return None
    market = job["kind"] == "market"
    if market:
        row = one(
            conn,
            "SELECT * FROM market_rule WHERE region=%s AND NOT archived FOR SHARE",
            (job["target"],),
        )
        item = one(
            conn,
            """SELECT sku,name,brand,series,unit,specs FROM product
            WHERE sku=%s AND active AND model_revision=%s FOR SHARE""",
            (job["sku"], job["model_revision"]),
        )
        if not item:
            return None
    elif job["kind"] == "fx":
        if job["target"].partition("/")[0] != today().isoformat():
            return None
        row = one(conn, "SELECT * FROM fx_schedule WHERE id FOR UPDATE")
    else:
        row = one(conn, "SELECT * FROM news_source WHERE id=%s FOR SHARE", (job["target"],))
    if not row or (job["kind"] != "fx" and not row["enabled"]) or row["version"] != job["version"]:
        return None
    row["task_instruction"] = job["prompt_override"] or profile["instruction"]
    row["prompt_scan_version"] = profile["scan_version"]
    return (row, item if market else None)


def regional_sites(conn, region):
    """Share domain names across products, never a sibling SKU's prices or product pages."""
    rows = many(
        conn,
        """SELECT DISTINCT o.evidence->'quote'->>'url' AS url
        FROM observation o JOIN product p USING (sku,model_revision)
        WHERE o.region=%s AND o.state='quoted' AND p.active
          AND NOT coalesce(o.evidence->'review'->'pending' ? o.region, false)""",
        (region,),
    )
    return sorted({host for row in rows if row["url"] and (host := urlsplit(row["url"]).hostname)})


def market_context(conn, job, rule, item):
    identity = (job["sku"], job["target"], job["model_revision"])
    # Rule versions can change. Product revisions never share product pages.
    # A changed rule may make a previous supplementary listing relevant.
    sources = many(
        conn,
        """SELECT link.url
        FROM observation o
        CROSS JOIN LATERAL (
            SELECT o.evidence->'quote'->>'url' AS url
            UNION ALL SELECT o.evidence->'sample'->>'url'
            UNION ALL SELECT o.evidence->'listing'->>'url'
            UNION ALL SELECT candidate->>'url'
                FROM jsonb_array_elements(o.evidence->'candidates') candidate
        ) link
        WHERE o.sku=%s AND o.region=%s AND o.model_revision=%s AND link.url IS NOT NULL
        GROUP BY link.url ORDER BY max(o.id) DESC, link.url""",
        identity,
    )
    prior = one(
        conn,
        """SELECT coalesce(result->'unread_urls','[]'::jsonb) ||
            coalesce(result->'read_urls','[]'::jsonb) AS links
        FROM run WHERE kind='market' AND sku=%s AND target=%s AND model_revision=%s AND version=%s
        AND state='failed' AND NOT result ? 'batch_size' AND preview=%s AND prompt_version=%s
        AND prompt_override IS NOT DISTINCT FROM %s
        ORDER BY finished DESC LIMIT 1""",
        (
            *identity,
            job["version"],
            job["preview"],
            job["prompt_version"],
            job["prompt_override"],
        ),
    )
    attempt = job["result"]
    # Batch receipts span several markets. Only Pi's regional selections
    # and that region's own history belong in an individual retry.
    links = [
        (attempt.get("source_check") or {}).get("url"),
        (attempt.get("listing") or {}).get("url"),
        (attempt.get("sample") or {}).get("url"),
        *(candidate["url"] for candidate in attempt.get("candidates", [])),
        *(row["url"] for row in sources),
    ]
    if not attempt.get("batch_size"):
        links.extend(attempt.get("unread_urls", []))
        links.extend(attempt.get("read_urls", []))
    if prior:
        links.extend(prior["links"])
    previous = list(dict.fromkeys(url for url in links if url))
    currencies = many(
        conn, "SELECT DISTINCT currency FROM cross_rate WHERE day<=%s ORDER BY currency", (today(),)
    )
    return {
        "product": item,
        "convertible_currencies": ["USD", "CNY", *(r["currency"] for r in currencies)],
        "region_id": rule["region"],
        "region": rule["label"],
        "instruction": rule["instruction"],
        "previous_links": Attachment(previous),
        "regional_sites": Attachment(regional_sites(conn, job["target"])),
        "review_feedback": attempt.get("reason") if attempt.get("request_followup") else None,
        "retry_reason": "single_region_review"
        if attempt.get("status") == "missing"
        else attempt.get("reason"),
    }


def prepare(job):
    with db() as conn:
        spec = settings(conn, job)
        if not spec:
            return None
        rule, item = spec
        if item:
            context = market_context(conn, job, rule, item)
        elif job["kind"] == "fx":
            day, _, currency = job["target"].partition("/")
            context = {"day": day, "timezone": "Asia/Shanghai"}
            if currency:
                context["cross_currency"] = currency
        else:
            context = {
                **news_collection.window(conn, job, rule),
                "source": rule["name"],
                "kind": rule["kind"],
                "url": rule["url"],
                "instruction": rule["instruction"],
                "themes": news_card.themes(),
                "categories": many(
                    conn, "SELECT id,name,description FROM category WHERE enabled ORDER BY sort,seq"
                ),
            }
        context["task_instruction"] = rule["task_instruction"]
    return Plan(rule, item, context)
