"""把受限的指标计划编译为参数化 SQL。看板和对话都在本模块获取统计结果。"""

from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import distinct, func, select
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
        "orders", "revenue", "users", "hotels", "applications", "applied_amount", "refund_orders", "refunded"
    ]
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
    if field == "processed_at":
        stmt = stmt.where(R.status == "refunded")
    if plan.group == "hotel":
        stmt = stmt.join(Hotel, Hotel.id == O.hotel_id)
    if plan.city:
        stmt = stmt.where(O.city == plan.city)
    if plan.hotel_id:
        stmt = stmt.where(O.hotel_id == plan.hotel_id)
    stmt = stmt.where(stamp >= plan.start, stamp < plan.end + timedelta(days=1))
    if dims:
        stmt = stmt.group_by(*dims)
        stmt = stmt.order_by(*dims) if plan.group in {"day", "month"} else stmt.order_by(value.desc(), *dims)
    return stmt.limit(200)


def _query(db: Session, plan: Plan) -> tuple[list[dict], str]:
    dialect = db.get_bind().dialect
    stmt = _compile(plan, dialect.name)
    # 只将可核对的展示副本编译成字面 SQL，执行保留 SQLAlchemy 参数绑定。
    sql = str(stmt.compile(dialect=dialect, compile_kwargs={"literal_binds": True})).replace("%%", "%")
    validate(sql, dialect.name)
    rows = []
    for row in db.execute(stmt):
        if plan.group == "hotel":
            label = f"{row[0]} · {row[1]}"
        else:
            label = str(row[0]) if plan.group != "none" else "合计"
        numeric = round(float(row[-1] or 0), 2) if METRICS[plan.metric].unit == "元" else int(row[-1] or 0)
        rows.append(
            {"label": label, "value": numeric, **({"hotel_id": row[2]} if plan.group == "hotel" else {})}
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
    return {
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


def execute(user: User, plan: Plan) -> dict:
    effective = scope(user, plan)
    with reporting() as db:
        return run(db, effective)


def overview(user: User, plan: Plan) -> dict:
    effective = scope(user, plan)
    with reporting() as db:
        trend = run(db, effective)
        metrics = {}
        for key, data in METRICS.items():
            rows, _ = _query(db, effective.model_copy(update={"metric": key, "group": "none"}))
            metrics[key] = {**asdict(data), "value": rows[0]["value"]}
        return {"metrics": metrics, "analysis": trend}
