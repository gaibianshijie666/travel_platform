"""只校验业务端编译出的聚合 SQL。系统不提供提交原始 SQL 的接口。"""

from sqlglot import exp, parse

from app.core.common import BusinessError

ALLOWED = {
    "travel_order": {"id", "app_user_id", "city", "hotel_id", "created_at", "paid_at", "amount"},
    "hotel": {"id", "name", "city"},
    "order_refund": {"order_id", "amount", "applied_at", "processed_at", "status"},
}


def validate(sql: str, dialect: str, *, purchases: bool = False) -> None:
    parsed = parse(sql, read=dialect)
    if len(parsed) != 1 or not isinstance(parsed[0], exp.Select):
        raise BusinessError("只允许单条统计查询。")
    query = parsed[0]
    if purchases:
        sub = query.find(exp.Subquery)
        if (
            not sub
            or sub.alias != "purchases"
            or not isinstance(sub.this, exp.Select)
            or not sub.this.args.get("group")
        ):
            raise BusinessError("复购统计必须按用户分组。")
    if (
        len(list(query.find_all(exp.Select))) != (2 if purchases else 1)
        or query.args.get("into")
        or query.args.get("locks")
    ):
        raise BusinessError("不支持该查询结构。")
    for table in query.find_all(exp.Table):
        if table.db or table.catalog or table.name not in ALLOWED or table.alias:
            raise BusinessError("统计表不在授权范围内。")
    for column in query.find_all(exp.Column):
        if purchases and column.table == "purchases" and column.name in {"dim0", "dim1", "dim2", "orders_paid"}:
            continue
        if column.name not in ALLOWED.get(column.table, set()):
            raise BusinessError("统计字段不在授权范围内。")
    if query.find(exp.Star) or not query.find(exp.AggFunc):
        raise BusinessError("只提供汇总统计，不返回个人明细。")
    limit = query.args.get("limit")
    if not limit or not limit.expression.is_int or not 0 < int(limit.expression.this) <= 200:
        raise BusinessError("统计最多返回 200 行。")
