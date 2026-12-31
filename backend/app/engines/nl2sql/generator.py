"""中文问数 → 指标、维度、时间和范围。保留可解释的追问条件，不接受模型 SQL。"""

import json
import re
from calendar import monthrange
from datetime import date, timedelta

from pydantic import ValidationError
from sqlalchemy import select

from app.config import settings
from app.core import llm
from app.core.common import BusinessError, redact, today
from app.core.db import SessionLocal
from app.engines.nl2sql.engine import GROUPS, METRICS, Plan, execute
from app.models import Hotel, User

CLARIFY = (
    "你要看退款申请数、申请退款金额、退款订单数，还是退款到账金额？前两项按申请时间，后两项按到账时间统计。"
)
PATTERN = re.compile(
    r"退款率|退单率|复购率|回购率|客单价|平均订单|订单均价|同比|环比|增长率|营收|销售额|收入|营业额|订单量|订单数|多少.*订单|用户数|人数|酒店数|统计|趋势|分组|排名|排行|退款最多|"
    r"退款最少|退款金额|退款额|退款申请数|退款笔数|多少.*退款|到账金额|申请金额|退款订单|下单量|按酒店|各城市|各酒店"
)


def _month(day: date, delta: int) -> tuple[date, date]:
    n = (day.year * 12 + day.month - 1) + delta
    year, month = n // 12, n % 12 + 1
    return date(year, month, 1), date(year, month, monthrange(year, month)[1])


def _time(q: str, previous: dict) -> tuple[date, date]:
    day = today()
    exact = re.findall(r"(?<!\d)(20\d{2})[-年](\d{1,2})[-月](\d{1,2})日?", q)
    if exact:
        dates = [date(*(int(n) for n in match)) for match in exact]
        return dates[0], dates[-1]
    if m := re.search(r"(?:最近|近|过去)([一二三四六]|[1-9]|1[0-2])个?月", q):
        n = {"一": 1, "二": 2, "三": 3, "四": 4, "六": 6}.get(m[1]) or int(m[1])
        return _month(day, 1 - n)[0], day
    if m := re.search(r"(?:(20\d{2})年)?(\d{1,2})月份?", q):
        return _month(date(int(m[1] or day.year), int(m[2]), 1), 0)
    if m := re.search(r"(20\d{2})年", q):
        return date(int(m[1]), 1, 1), date(int(m[1]), 12, 31)
    if re.search(r"再往前|再前|前一[个]?月|再上一个月", q):
        return _month(date.fromisoformat(previous.get("start", day.isoformat())), -1)
    if "上上月" in q or "上上个月" in q:
        return _month(day, -2)
    if re.search("本月|这个月|当月", q):
        return day.replace(day=1), day
    if re.search("上个?月", q):
        return _month(day, -1)
    if "今天" in q or "今日" in q:
        return day, day
    if "昨天" in q or "昨日" in q:
        return day - timedelta(days=1), day - timedelta(days=1)
    if "今年" in q:
        return day.replace(month=1, day=1), day
    if "去年" in q:
        return date(day.year - 1, 1, 1), date(day.year - 1, 12, 31)
    if "上周" in q:
        end = day - timedelta(days=day.weekday() + 1)
        return end - timedelta(days=6), end
    if "本周" in q or "这周" in q:
        return day - timedelta(days=day.weekday()), day
    if m := re.search(r"(?:近|过去|最近)(\d{1,3}|一周|三十|十四|一|三|七)(?:天|日)?", q):
        n = {"一周": 7, "一": 1, "三": 3, "七": 7, "三十": 30, "十四": 14}.get(m[1])
        return day - timedelta(days=(n or int(m[1])) - 1), day
    if previous.get("start"):
        return date.fromisoformat(previous["start"]), date.fromisoformat(previous["end"])
    return day.replace(day=1), day


def _metric(q: str, previous: dict) -> str:
    prior = previous.get("metric", "")
    if re.search("退款率|退单率", q):
        return "refund_rate"
    if re.search("复购率|回购率", q):
        return "repurchase"
    if re.search("平均订单|订单均价|客单价|平均每单", q):
        return "avg_order"
    if re.search("退|到账|申请", q) or prior in (
        "refund_orders",
        "refunded",
        "applications",
        "applied_amount",
        "clarify",
    ):
        if re.search("到账金额|实退|实际退|到账多少|退了多少钱|已退金额|退款额|退款金额|按金额|退了多少元", q):
            return "applied_amount" if "申请" in q and "到账" not in q else "refunded"
        if "申请" in q and "到账" not in q:
            return "applied_amount" if "金额" in q else "applications"
        if "按申请" in q:
            return "applications"
        if re.search("退款订单|按订单数|退款单量|订单去重|已退款.*笔|到账订单", q):
            return "refund_orders"
        if "到账" in q:
            return "refunded"
        if re.search("退款|退了多少|退最多", q):
            return "clarify"
    if re.search("营业额|营收|销售额|收入|支付金额|交易额", q):
        return "revenue"
    if re.search("用户|人数|旅客数", q):
        return "users"
    if re.search("酒店数|多少家酒店", q):
        return "hotels"
    if re.search("订单|下单|成交量", q):
        return "orders"
    return prior


def _group(q: str, previous: dict) -> str:
    if re.search("不分|总计|合计|只看总", q):
        return "none"
    if re.search("按月|每月|各月|逐月|月度", q):
        return "month"
    if re.search("按日|按天|每天|每日|逐日|趋势|走势", q):
        return "day"
    if re.search("按城市|哪些城市|各城市|各个城市|哪个城市|城市分|城市排|的城市|城市对比", q):
        return "city"
    if re.search(
        "按酒店|哪些酒店|各酒店|各个酒店|哪个酒店|哪家酒店|酒店分|酒店排|的酒店|酒店对比|酒店中|最多酒店", q
    ):
        return "hotel"
    return previous.get("group", "none")


def _model_plan(question: str, previous: dict) -> dict:
    schema = Plan.model_json_schema()
    messages = [
        {
            "role": "system",
            "content": f"今天是{today()}。把经营统计问题转成 JSON 计划。"
            "禁止生成 SQL，禁止臆造酒店编号。只有延续上轮查询才保留前一轮的条件。"
            f"指标为 { {k: v.name for k, v in METRICS.items()} }，分组为 {GROUPS}。"
            "日期用 YYYY-MM-DD。无法匹配则返回空对象。",
        },
        {
            "role": "user",
            "content": json.dumps({"previous": previous, "question": redact(question)}, ensure_ascii=False),
        },
    ]
    try:
        return Plan.model_validate_json(llm.chat(messages, json_schema=schema, temperature=0)).model_dump(
            mode="json"
        )
    except (llm.LLMError, ValueError, TypeError):
        return {}


def answer_data(user: User, question: str, previous: dict | None = None) -> dict:
    from app.core.permissions import check_permission

    check_permission(user, "reports:read")
    previous = dict(previous or {})
    q = re.sub(r"\s+", "", question)
    # 对各项指标独立解析，时间与权限范围只解析一次。
    parts = re.split(r"以及|和|与|、|及|同时看|[,，]", q)
    metrics = list(dict.fromkeys(m for part in parts if (m := _metric(part, {})) in METRICS))
    metric = metrics[0] if len(metrics) > 1 else _metric(q, previous)
    comparison = (
        "同比" if "同比" in q or "去年同期" in q else "环比" if re.search("环比|比上个?月|较上个?月", q) else ""
    )
    if not comparison and not metrics and "不比较" not in q:
        comparison = previous.get("comparison", "")
    if not metric and settings.model_available:
        resolved = _model_plan(q, previous)
        if resolved:
            return execute(user, Plan.model_validate(resolved))
    try:
        start, end = _time(
            q.replace("去年同期", "").replace("比上个月", "").replace("比上月", "").replace("较上月", ""),
            previous,
        )
    except (ValueError, OverflowError) as exc:
        raise BusinessError("没有识别出有效的日期，请用年、月、日说明统计范围。") from exc
    with SessionLocal() as db:
        hotels = list(db.scalars(select(Hotel)))
    cities = {h.city for h in hotels if h.city in q}
    if any(
        name in q and name not in cities
        for name in (
            "北京",
            "上海",
            "广州",
            "重庆",
            "深圳",
            "郑州",
            "南京",
            "杭州",
            "苏州",
            "昆明",
            "青岛",
            "厦门",
        )
    ):
        raise BusinessError("该城市不在当前演示数据范围内。")
    if len(cities) > 1:
        raise BusinessError("请选择一个城市，或输入“全部城市按城市分组”。")
    city = next(iter(cities), previous.get("city", ""))
    hotel_id = previous.get("hotel_id")
    if cities and city != previous.get("city") or "所有酒店" in q or "全部酒店" in q:
        hotel_id = None
    if "全部城市" in q or "所有城市" in q or "不限城市" in q:
        city, hotel_id = "", None
    named = [h for h in hotels if h.name in q]
    mentioned = [h for h in named if not city or city == h.city]
    if named and not mentioned:
        raise BusinessError("指定城市没有该酒店，请核对名称与城市。")
    if len(mentioned) > 1:
        raise BusinessError("有同名酒店，请补充所在城市。")
    if mentioned:
        city, hotel_id = mentioned[0].city, mentioned[0].id
    plan = {
        "metric": metric,
        "comparison": comparison,
        "group": _group(q, previous),
        "city": city,
        "hotel_id": hotel_id,
        "start": start.isoformat(),
        "end": end.isoformat(),
    }
    if metric == "clarify" or not metric:
        return {
            "summary": CLARIFY if metric == "clarify" else "你想统计订单量、营收、用户、酒店还是退款？",
            "plan": plan,
            "clarify": True,
            "rows": [],
        }
    try:
        typed = Plan.model_validate(plan)
    except ValidationError as exc:
        raise BusinessError("请核对时间范围。按日最多可查 200 天，较长时段请改用按月分组。") from exc
    extras = metrics[1:] if metrics else previous.get("extras", [])
    return execute(user, typed, [m for m in extras if m in METRICS and m != typed.metric])
