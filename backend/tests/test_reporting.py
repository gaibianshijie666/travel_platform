from datetime import datetime, time, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.common import BusinessError, today
from app.core.db import SessionLocal, reporting
from app.engines.nl2sql.engine import GROUPS, METRICS
from app.engines.nl2sql.sql_guard import validate


def test_calendar_clarification_and_followups(api) -> None:
    first = api.chat("上月退款最多的酒店", "operator")
    assert "退款订单数" in first["answer"] and first["suggestions"] and "analysis" not in first
    sid = first["session_id"]
    by_hotel = api.chat("按退款到账金额", "operator", sid=sid)["analysis"]
    assert by_hotel["plan"]["group"] == "hotel" and by_hotel["plan"]["metric"] == "refunded"
    previous = today().replace(day=1) - timedelta(days=1)
    assert by_hotel["plan"]["end"] == previous.isoformat()
    before = api.chat("再往前一个月呢", "operator", sid=sid)["analysis"]
    assert before["plan"]["end"] == (previous.replace(day=1) - timedelta(days=1)).isoformat()
    assert before["plan"]["group"] == "hotel" and before["plan"]["metric"] == "refunded"
    daily = api.chat("按天看趋势", "operator", sid=sid)["analysis"]
    assert daily["total"] == before["total"] and daily["chart_type"] == "line"
    assert len(daily["rows"]) == int(daily["plan"]["end"][-2:])


def test_cross_month_per_order_and_drilldown(api) -> None:
    first = today().replace(day=1)
    prev = first - timedelta(days=1)
    cross = api.order("XY3001")
    assert sum(r["amount"] for r in cross["refunds"]) == 150
    for r in cross["refunds"]:
        assert r["applied_at"][:10] == prev.isoformat()
        assert r["processed_at"][:10] == first.isoformat()
    for metric, day, hit in (
        ("applications", prev, True),
        ("applications", first, False),
        ("refunded", prev, False),
        ("refunded", first, True),
        ("refund_orders", first, True),
    ):
        params = {"date_from": day, "date_to": day, "metric": metric, "hotel_id": cross["order"]["hotel_id"]}
        rows = api.get("business/orders", "operator", order_no="XY3001", **params)
        assert rows["total"] == int(hit)
    api.get("business/orders", "traveler", 403, **params)


def test_all_metric_totals_vs_handwritten_sql(api) -> None:
    bounds = {
        "lo": datetime.combine(today().replace(day=1), time()),
        "hi": datetime.combine(today() + timedelta(days=1), time()),
    }
    bounds = {k: v.isoformat(sep=" ") for k, v in bounds.items()}
    expected = {}
    with SessionLocal() as db:
        for name, expr, key in (
            ("orders", "COUNT(*)", "created_at"),
            ("users", "COUNT(DISTINCT app_user_id)", "created_at"),
            ("hotels", "COUNT(DISTINCT hotel_id)", "created_at"),
            ("revenue", "SUM(amount)", "paid_at"),
        ):
            expected[name] = (
                db.scalar(text(f"SELECT {expr} FROM travel_order WHERE {key}>=:lo AND {key}<:hi"), bounds) or 0
            )
        for name, expr, key in (
            ("applications", "COUNT(*)", "applied_at"),
            ("applied_amount", "SUM(amount)", "applied_at"),
            ("refund_orders", "COUNT(DISTINCT order_id)", "processed_at"),
            ("refunded", "SUM(amount)", "processed_at"),
        ):
            stmt = f"SELECT {expr} FROM order_refund WHERE {key}>=:lo AND {key}<:hi"
            if key == "processed_at":
                stmt += " AND status='refunded'"
            expected[name] = db.scalar(text(stmt), bounds) or 0
        expected["avg_order"] = round(
            db.scalar(text("SELECT AVG(amount) FROM travel_order WHERE paid_at>=:lo AND paid_at<:hi"), bounds),
            2,
        )
        expected["refund_rate"] = round(
            db.scalar(
                text(
                    "SELECT 100.0*COUNT(DISTINCT r.order_id)/COUNT(DISTINCT o.id) FROM travel_order o LEFT JOIN order_refund r ON r.order_id=o.id AND r.status='refunded' WHERE o.paid_at>=:lo AND o.paid_at<:hi"
                ),
                bounds,
            ),
            2,
        )
        expected["repurchase"] = round(
            db.scalar(
                text(
                    "SELECT AVG(n>1)*100 FROM (SELECT COUNT(*) n FROM travel_order WHERE paid_at>=:lo AND paid_at<:hi GROUP BY app_user_id)"
                ),
                bounds,
            ),
            2,
        )
    board = api.get("stats/overview", "operator")
    assert {k: v["value"] for k, v in board["metrics"].items()} == expected


@pytest.mark.parametrize("metric", list(METRICS))
def test_each_metric_all_dimensions(api, metric) -> None:
    totals = []
    for group in GROUPS:
        analysis = api.get("stats/overview", "operator", metric=metric, group=group)["analysis"]
        totals.append(analysis["total"])
        assert "LIMIT 200" in analysis["sql"]
        if metric not in {"users", "hotels", "refund_orders", "avg_order", "repurchase", "refund_rate"}:
            assert sum(row["value"] for row in analysis["rows"]) == analysis["total"]
    assert len(set(totals)) == 1


def test_reports_are_city_scoped_and_group_homonyms_separately(api) -> None:
    result = api.post("askdata", {"question": "本月订单量按酒店分组"}, "operator")
    names = {r["label"] for r in result["rows"]}
    assert {"大理 · 听澜小筑", "成都 · 听澜小筑"}.issubset(names)
    assert result["chart_type"] == "bar"
    api.post("askdata", {"question": "听澜小筑本月订单量"}, "operator", 400)
    scoped = api.get("stats/overview", "dali", group="hotel")
    assert all(row["label"].startswith("大理") for row in scoped["analysis"]["rows"])
    api.get("stats/overview", "dali", 400, hotel_id=4)
    api.get("stats/overview", "operator", 400, metric="invalid")
    api.get("stats/overview", "operator", 400, start="2026-12-01", end="2026-11-30")


def test_only_audited_aggregates_and_readonly_session() -> None:
    for sql in [
        "SELECT id FROM travel_order LIMIT 1",
        "SELECT COUNT(user.id) FROM user LIMIT 1",
        "SELECT COUNT(travel_order.order_no) FROM travel_order LIMIT 10",
        "SELECT COUNT(travel_order.id) FROM travel_order LIMIT 201",
        "SELECT * FROM hotel",
    ]:
        with pytest.raises(BusinessError):
            validate(sql, "sqlite")
    with reporting() as db:
        assert db.scalar(text("PRAGMA query_only")) == 1
        with pytest.raises(SQLAlchemyError):
            db.execute(text("UPDATE hotel SET name=name WHERE 0"))


def test_date_amount_and_same_group_followup(api) -> None:
    start = today().replace(day=1).isoformat()
    first = api.chat(f"{start} 至 {today()} 大理听澜小筑的退款到账金额，按日统计", "operator")
    next_turn = api.chat("按酒店分组呢", "operator", sid=first["session_id"])["analysis"]
    assert next_turn["total"] == first["analysis"]["total"]
    assert next_turn["plan"] == {**first["analysis"]["plan"], "group": "hotel"}
    assert next_turn["scope"] == "大理 · 听澜小筑"
    assert next_turn["total"] >= 150
