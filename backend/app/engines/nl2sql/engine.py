"""把受限的指标计划编译为参数化 SQL。看板和对话都在本模块获取统计结果。"""

from calendar import monthrange
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import case, distinct, func, select
from sqlalchemy.orm import Session

from app.core.common import BusinessError
from app.core.db import reporting
from app.core.permissions import PermissionDenied, check_permission
from app.engines.nl2sql.sql_guard import validate
from app.models import Hotel, User
from app.models import OrderRefund as R
from app.models import TravelOrder as O


@dataclass(frozen=True)
class Metric:
    name: str
    unit: str
    date_field: str
    definition: str


METRICS = {
    "orders": Metric("订单量", "笔", "created_at", "按下单时间统计，含已取消订单"),
    "revenue": Metric("支付营收", "元", "paid_at", "按支付时间汇总实付房费，未扣除后续退款"),
    "users": Metric("下单用户数", "人", "created_at", "按下单时间统计，旅客在整个时段内去重"),
    "hotels": Metric("成交酒店数", "家", "created_at", "按下单时间统计，酒店编号去重"),
    "avg_order": Metric("平均订单金额", "元", "paid_at", "所选时段支付总额除以支付订单数，不扣后续退款"),
    "refund_rate": Metric(
        "退款率", "%", "paid_at", "所选时段支付的订单中，截至查询时有退款到账的订单占比，含部分退款，按订单去重"
    ),
    "repurchase": Metric(
        "复购率", "%", "paid_at", "所选时段内支付至少两单的用户占支付用户比例，按各分组独立计算"
    ),
    "applications": Metric("退款申请数", "笔", "applied_at", "按申请时间统计所有申请，含处理中和已驳回"),
    "applied_amount": Metric(
        "申请退款金额", "元", "applied_at", "按申请时间汇总全部申请金额，含尚未到账的申请"
    ),
    "refund_orders": Metric("退款订单数", "笔", "processed_at", "按到账时间统计，仅已到账，按订单编号去重"),
    "refunded": Metric("退款到账金额", "元", "processed_at", "按到账时间汇总已到账金额，含部分退款"),
}
GROUPS = {"none": "合计", "day": "按日", "month": "按月", "city": "按城市", "hotel": "按酒店"}


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    metric: Literal[
        "orders",
        "revenue",
        "users",
        "hotels",
        "applications",
        "applied_amount",
        "refund_orders",
        "refunded",
        "avg_order",
        "refund_rate",
        "repurchase",
    ]
    comparison: Literal["", "同比", "环比"] = ""
    group: Literal["none", "day", "month", "city", "hotel"] = "none"
    start: date
    end: date
    city: str = Field(default="", max_length=32)
    hotel_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def valid_dates(self) -> "Plan":
        if self.end < self.start or self.end.year >= 9999 or self.start.year < 1900:
            raise ValueError("日期范围无效")
        if self.group == "day" and (self.end - self.start).days >= 200:
            raise ValueError("按日统计最多 200 天，请缩小范围或改为按月")
        if (
            self.group == "month"
            and (self.end.year - self.start.year) * 12 + self.end.month - self.start.month >= 200
        ):
            raise ValueError("按月统计最多 200 个月")
        return self


def scope(user: User, plan: Plan) -> Plan:
    check_permission(user, "reports:read")
    if user.scope_city and plan.city and plan.city != user.scope_city:
        raise PermissionDenied("该城市不在当前账号的统计范围内。")
    return plan.model_copy(update={"city": user.scope_city or plan.city})


def _compile(plan: Plan, dialect: str):
    field = METRICS[plan.metric].date_field
    stamp = {
        "created_at": O.created_at,
        "paid_at": O.paid_at,
        "applied_at": R.applied_at,
        "processed_at": R.processed_at,
    }[field]
    value = {
        "avg_order": func.avg(O.amount),
        "refund_rate": 100.0 * func.count(distinct(R.order_id)) / func.nullif(func.count(distinct(O.id)), 0),
        "repurchase": func.count(O.id),
        "orders": func.count(O.id),
        "revenue": func.sum(O.amount),
        "users": func.count(distinct(O.app_user_id)),
        "hotels": func.count(distinct(O.hotel_id)),
        "applications": func.count(R.order_id),
        "applied_amount": func.sum(R.amount),
        "refund_orders": func.count(distinct(R.order_id)),
        "refunded": func.sum(R.amount),
    }[plan.metric]
    dims = []
    if plan.group == "day":
        dims = [func.date(stamp)]
    elif plan.group == "month":
        dims = [func.strftime("%Y-%m", stamp) if dialect == "sqlite" else func.date_format(stamp, "%Y-%m")]
    elif plan.group == "city":
        dims = [O.city]
    elif plan.group == "hotel":
        dims = [O.city, Hotel.name, Hotel.id]
    stmt = select(*dims, value.label("value")).select_from(O)
    if field in {"applied_at", "processed_at"}:
        stmt = stmt.join(R, R.order_id == O.id)
    if plan.metric == "refund_rate":
        stmt = stmt.outerjoin(R, (R.order_id == O.id) & (R.status == "refunded"))
    if field == "processed_at":
        stmt = stmt.where(R.status == "refunded")
    if plan.group == "hotel":
        stmt = stmt.join(Hotel, Hotel.id == O.hotel_id)
    if plan.city:
        stmt = stmt.where(O.city == plan.city)
    if plan.hotel_id:
        stmt = stmt.where(O.hotel_id == plan.hotel_id)
    stmt = stmt.where(stamp >= plan.start, stamp < plan.end + timedelta(days=1))
    if plan.metric == "repurchase":
        # 内层先按用户和维度计数，外层只返回组内占比，不向客户端传递用户标识。
        counts = (
            stmt.with_only_columns(
                *[d.label(f"dim{i}") for i, d in enumerate(dims)], func.count(O.id).label("orders_paid")
            )
            .group_by(*dims, O.app_user_id)
            .subquery("purchases")
        )
        dims = [counts.c[f"dim{i}"] for i in range(len(dims))]
        value = 100.0 * func.avg(case((counts.c.orders_paid >= 2, 1.0), else_=0.0))
        stmt = select(*dims, value.label("value")).select_from(counts)
    if dims:
        stmt = stmt.group_by(*dims)
        stmt = stmt.order_by(*dims) if plan.group in {"day", "month"} else stmt.order_by(value.desc(), *dims)
    return stmt.limit(200)


def _query(db: Session, plan: Plan) -> tuple[list[dict], str]:
    dialect = db.get_bind().dialect
    stmt = _compile(plan, dialect.name)
    # 只将可核对的展示副本编译成字面 SQL，执行保留 SQLAlchemy 参数绑定。
    sql = str(stmt.compile(dialect=dialect, compile_kwargs={"literal_binds": True})).replace("%%", "%")
    validate(sql, dialect.name, purchases=plan.metric == "repurchase")
    rows = []
    for row in db.execute(stmt):
        if plan.group == "hotel":
            label = f"{row[0]} · {row[1]}"
        else:
            label = str(row[0]) if plan.group != "none" else "合计"
        numeric = (
            round(float(row[-1] or 0), 2) if METRICS[plan.metric].unit in {"元", "%"} else int(row[-1] or 0)
        )
        rows.append(
            {
                "label": label,
                "value": numeric,
                "no_sample": row[-1] is None and plan.metric in {"avg_order", "refund_rate", "repurchase"},
                **({"hotel_id": row[2]} if plan.group == "hotel" else {}),
            }
        )
    return rows, sql


def run(db: Session, plan: Plan) -> dict:
    metric = METRICS[plan.metric]
    hotel_name = ""
    if plan.hotel_id:
        hotel = db.execute(select(Hotel.name, Hotel.city).where(Hotel.id == plan.hotel_id)).one_or_none()
        if not hotel or (plan.city and plan.city != hotel.city):
            raise BusinessError("没有找到该范围内的酒店。")
        hotel_name = hotel.name
        plan = plan.model_copy(update={"city": hotel.city})
    rows, sql = _query(db, plan)
    if rows and plan.group in {"day", "month"}:
        # 横轴必须连续。缺失日期记为零，避免把两相隔很远的日期误画成相邻两天。
        actual = {r["label"]: r for r in rows}
        cursor = plan.start
        rows = []
        while cursor <= plan.end:
            key = cursor.isoformat() if plan.group == "day" else cursor.strftime("%Y-%m")
            rows.append(actual.get(key, {"label": key, "value": 0}))
            if plan.group == "day":
                cursor += timedelta(days=1)
            else:
                cursor = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
    totals = rows if plan.group == "none" else _query(db, plan.model_copy(update={"group": "none"}))[0]
    total = totals[0]["value"]
    display = f"{total:,.2f}" if metric.unit == "元" else f"{total:,}"
    where = (plan.city or "全部授权城市") + (f" · {hotel_name}" if hotel_name else "")
    summary = f"{plan.start} 至 {plan.end}，{where}的{metric.name}为 {display} {metric.unit}。"
    if rows and plan.group in {"city", "hotel"}:
        best = rows[0]
        best_value = f"{best['value']:,.2f}" if metric.unit == "元" else f"{best['value']:,}"
        summary += f"其中{best['label']}最高，为 {best_value} {metric.unit}。"
    comparison = None
    no_sample = totals[0].get("no_sample", False)
    if no_sample:
        summary = f"{plan.start} 至 {plan.end}，{where}无支付样本，无法计算{metric.name}。"
    if plan.comparison:
        prior = reference_period(plan)
        baseline, prior_sql = _query(db, prior)
        previous = baseline[0]["value"]
        delta = round(total - previous, 2)
        growth = round(delta * 100 / previous, 2) if previous else None
        change = (
            f"{delta:+.2f} 个百分点"
            if metric.unit == "%"
            else f"{growth:+.2f}%"
            if previous
            else "基期为零，无法计算增幅"
        )
        if baseline[0].get("no_sample") or no_sample:
            delta = growth = None
            change = "缺少支付样本，无法对照"
        if plan.group in {"city", "hotel"}:
            groups, group_sql = _query(db, prior.model_copy(update={"group": plan.group}))
            prior_sql += "\n" + group_sql
            key = "hotel_id" if plan.group == "hotel" else "label"
            by_group = {g[key]: g["value"] for g in groups}
            for row in rows:
                row["baseline"] = by_group.get(row[key])
                prev = row["baseline"]
                if prev is None:
                    row["change"] = "无基期记录"
                elif metric.unit == "%":
                    row["change"] = f"{row['value'] - prev:+.2f} 个百分点"
                else:
                    row["change"] = f"{(row['value'] - prev) * 100 / prev:+.2f}%" if prev else "基期为零"
        comparison = dict(
            start=prior.start,
            end=prior.end,
            total=None if baseline[0].get("no_sample") else previous,
            delta=delta,
            growth=growth,
            change=change,
            sql=prior_sql,
        )
        reference = "无样本" if comparison["total"] is None else f"{previous} {metric.unit}"
        summary += f" {plan.comparison}基期（{prior.start} 至 {prior.end}）为 {reference}，{change}。"

    return {
        "comparison": comparison,
        "no_sample": no_sample,
        "summary": summary,
        "plan": plan.model_dump(mode="json"),
        "metric": asdict(metric),
        "scope": where,
        "total": total,
        "rows": rows,
        "sql": sql,
        "group_label": GROUPS[plan.group],
        "chart_type": "line" if plan.group in {"day", "month"} else "bar" if plan.group != "none" else "",
    }


def reference_period(plan: Plan) -> Plan:
    start, end = plan.start, plan.end

    def shift(day, months):
        year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
        return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))

    if plan.comparison == "同比":
        lo, hi = shift(start, 12), shift(end, 12)
    elif start.day == 1 and start.month == end.month and start.year == end.year:
        lo = shift(start, 1)
        hi = start - timedelta(days=1) if end.day == monthrange(end.year, end.month)[1] else shift(end, 1)
    else:
        hi = start - timedelta(days=1)
        lo = hi - (end - start)
    return plan.model_copy(update=dict(start=lo, end=hi, group="none", comparison=""))


def execute(user: User, plan: Plan, extras: list[str] | None = None) -> dict:
    effective = scope(user, plan)
    with reporting() as db:
        primary = run(db, effective)
        if extras:
            primary["additional"] = [run(db, effective.model_copy(update={"metric": m})) for m in extras]
            primary["summary"] += "\n" + "\n".join(a["summary"] for a in primary["additional"])
        return primary


def overview(user: User, plan: Plan) -> dict:
    effective = scope(user, plan)
    with reporting() as db:
        trend = run(db, effective)
        metrics = {}
        for key, data in METRICS.items():
            rows, _ = _query(db, effective.model_copy(update={"metric": key, "group": "none"}))
            metrics[key] = {**asdict(data), "value": rows[0]["value"], "no_sample": rows[0]["no_sample"]}
        return {"metrics": metrics, "analysis": trend}
