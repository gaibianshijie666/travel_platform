"""条款和报价共用同一份结构化规则。自由上传的文本不能修改交易规则。"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.common import BusinessError, now
from app.models import Document, Hotel, Room


@dataclass(frozen=True)
class Terms:
    label: str
    hour: int | None
    text: str


TERMS = {
    "flex18": Terms(
        "前一天 18 点前免费退",
        18,
        "入住前一天北京时间 18:00 前可免费取消，退回剩余已付金额。特价房除外。自 18:00 起停止自助退订，需人工核对首晚房费，不能承诺全额退款。",
    ),
    "flex12": Terms(
        "前一天 12 点前免费退",
        12,
        "入住前一天北京时间 12:00 前可免费取消，退回剩余已付金额。特价房除外。自 12:00 起停止自助退订，需人工核对首晚房费，不能承诺全额退款。",
    ),
    "strict": Terms(
        "预订后不可退",
        None,
        "限时特价房一经预订不可取消、不可退款，不适用普通房免费取消条款。未入住收取全额房费，自助可退金额为 0 元。",
    ),
}

ROOM_KINDS = {"standard": "普通房", "special": "特价房"}


def effective(db: Session, day: date, *, policies_only: bool = False) -> list[Document]:
    """先限定生效区间，再在同一系列中取最新生效版本。历史订单不走这里。"""
    stmt = select(Document).where(
        Document.valid_from <= day, or_(Document.valid_to.is_(None), Document.valid_to >= day)
    )
    if policies_only:
        stmt = stmt.where(Document.policy_code != "")
    latest = {}
    for doc in db.scalars(stmt.order_by(Document.version.desc(), Document.id.desc())):
        latest.setdefault(doc.series, doc)
    return list(latest.values())


def select_policy(docs: list[Document], hotel: Hotel, room: Room) -> Document:
    candidates = [
        d
        for d in docs
        if d.policy_code
        and d.hotel_id in (None, hotel.id)
        and d.city in ("", hotel.city)
        and d.room_kind == room.policy_kind
    ]
    if not candidates:
        raise BusinessError("没有适用的退订条款，请联系酒店核实。")
    return max(candidates, key=lambda d: (d.hotel_id is not None, bool(d.city), d.valid_from, d.version, d.id))


def evaluate(doc: Document, day: date, at: datetime | None = None) -> dict:
    rule = TERMS.get(doc.policy_code)
    if not rule:
        raise BusinessError("订单缺少可校验的条款，请联系人工核实。")
    deadline = None
    if rule.hour is not None:
        deadline = datetime.combine(day - timedelta(days=1), time(rule.hour))
    allowed = deadline is not None and (at or now()) < deadline
    if allowed:
        hint = f"{deadline:%Y-%m-%d %H:%M} 前免费取消（北京时间）"
    elif deadline is None:
        hint = "特价房预订后不可取消或退款，可退金额为 0 元。"
    else:
        hint = f"已过免费取消窗口（{deadline:%Y-%m-%d %H:%M}），请联系人工核对首晚房费。"
    return {
        "policy_id": doc.id,
        "version": doc.version,
        "policy_name": doc.name,
        "policy_code": doc.policy_code,
        "deadline": deadline.isoformat() if deadline else None,
        "free_cancel": allowed,
        "hint": hint,
        "clause": rule.text,
        "source": doc.source,
    }


def policy_citation(doc: Document) -> dict:
    return {
        "index": 1,
        "document_id": doc.id,
        "document_name": doc.name,
        "version": doc.version,
        "source": doc.source,
        "heading_path": f"{doc.name} / 退订条款",
        "line": 4,
        "snippet": TERMS[doc.policy_code].text,
    }
