"""各分支返回可持久化的正文、证据和交互数据。"""

import contextlib
import re
from datetime import date, timedelta

from app.config import settings
from app.core import llm
from app.core.common import BusinessError, money, redact, today
from app.core.db import SessionLocal, transaction
from app.core.permissions import current
from app.core.policy import policy_citation
from app.engines import web as live
from app.engines.biz import engine as actions
from app.engines.biz import service
from app.engines.nl2sql.generator import answer_data
from app.engines.rag.answer import answer_question
from app.models import Document
from app.orchestrator import language as lang


def reply(answer: str, ctx: dict, **payload) -> dict:
    return {"answer": answer, "context": ctx, "payload": payload}


def _kind(q: str) -> str:
    return (
        "special"
        if re.search("特价|打折房|便宜房", q)
        else "standard"
        if re.search("普通房|标准房|正常房", q)
        else ""
    )


def _hotel_filters(q: str, ctx: dict, hint: dict) -> dict:
    prior = ctx.get("hotel_filters", {}) if ctx.get("last") == "hotel" else {}
    default_city = prior.get("city", ctx.get("city", ""))
    city, hotel_id = lang.catalog(q, default_city)
    if not city and isinstance(hint.get("city"), str) and hint["city"] in q:
        city = hint["city"]
    day = lang.checkin(q)
    if not day and hint.get("day"):
        with contextlib.suppress(TypeError, ValueError):
            day = date.fromisoformat(hint["day"])
    if not day:
        day = date.fromisoformat(prior["day"]) if prior.get("day") else today() + timedelta(days=3)
    budget = prior.get("max_price")
    price = lang.PRICE.search(q)
    if re.search("预算不限|不限预算|不限价格|价格不限|取消预算", q):
        budget = None
    elif price:
        budget = float(money(price[1] or price[2]))
    elif hint.get("max_price") and re.search(r"预算|元|块|不超|以内|以下|百|千", q):
        budget = float(money(hint["max_price"]))
    free = prior.get("free_cancel", False)
    if re.search("不用可退|不限退|不可退也|取消可退|取消免费|不用免费|不限房型", q):
        free = False
    elif re.search("可退|能退|可以退|免费取消|免费退|可取消", q) or hint.get("free_cancel") is True:
        free = True
    if m := re.search(r"([一二三四五1-5])星", q):
        star = int(m[1]) if m[1].isdigit() else "一二三四五".index(m[1]) + 1
    else:
        star = 0 if "不限星" in q else prior.get("star_level", 0)
    room_kind = "" if "不限房型" in q else _kind(q) or prior.get("room_kind", "")
    if free and not _kind(q):
        room_kind = ""
    keyword = next((k for k in ("亲子", "湖景", "海景", "江景", "庭院", "早餐", "地铁") if k in q), "")
    if not keyword and "不限" not in q:
        keyword = prior.get("keyword", "")
    return {
        "city": city,
        "day": day.isoformat(),
        "max_price": budget,
        "free_cancel": free,
        "star_level": star,
        "room_kind": room_kind,
        "hotel_id": hotel_id
        or (prior.get("hotel_id") if city == default_city and "不限酒店" not in q else None),
        "keyword": keyword,
    }


def hotel(state: dict) -> dict:
    ctx, q = dict(state["context"]), state["message"]
    selected = lang.choices(q)
    if lang.BOOK.search(q) and selected is not None and ctx.get("last") == "hotel":
        rooms = ctx.get("room_choices", [])
        if selected >= len(rooms):
            return reply("请从上次展示的房型中选择一项。", ctx)
        card = actions.prepare(
            state["uid"],
            "book_room",
            room_id=rooms[selected],
            day=date.fromisoformat(ctx["hotel_filters"]["day"]),
            session_id=state["sid"],
            turn_id=state["tid"],
        )
        return reply("请核对房型、日期和费用，确认后才会生成模拟订单。", ctx, action=card)
    filters = _hotel_filters(q, ctx, state.get("hint", {}))
    ctx.update(last="hotel", hotel_filters=filters, city=filters["city"], room_choices=[])
    if not filters["city"]:
        return reply("想去哪个城市？我可以按入住日期、每晚预算和退订条件筛选酒店。", ctx)
    with SessionLocal() as db:
        cards = service.search_hotels(
            db,
            **{k: v for k, v in filters.items() if k not in ("day", "hotel_id")},
            day=date.fromisoformat(filters["day"]),
        )
    if filters["hotel_id"]:
        cards = [c for c in cards if c["hotel_id"] == filters["hotel_id"]]
    ctx["room_choices"] = [c["room_id"] for c in cards[:6]]
    parts = [filters["city"], filters["day"] + " 入住", "一间一晚"]
    if filters["max_price"]:
        parts.append(f"¥{filters['max_price']:g} 以内")
    if filters["free_cancel"]:
        parts.append("可免费取消")
    if filters["star_level"]:
        parts.append(f"{filters['star_level']} 星及以上")
    if filters["keyword"]:
        parts.append(filters["keyword"])
    answer = "，".join(parts) + "。"
    if cards:
        answer += f"找到 {len(cards)} 种房型，按酒店评分排列。"
    else:
        answer += "没有符合全部条件的房型。可以换个日期或放宽预算。"
    return reply(answer, ctx, rooms=cards[:6], filters=filters)


def _order_query(state: dict, ctx: dict, q: str) -> tuple[dict | None, dict | None]:
    """返回澄清消息或已验证的订单详情。不同话题的城市不作为订单身份依据。"""
    uid = state["uid"]
    numbers = list(dict.fromkeys(x.upper() for x in lang.ORDER_NO.findall(q)))
    if len(numbers) > 1:
        return reply("这条消息提到了多笔订单，请每次只选一笔。", ctx), None
    explicit = numbers[0] if numbers else ""
    choice = lang.choices(q)
    previous = ctx.get("order_choices", []) if ctx.get("last") == "order" else []
    target = None
    if not explicit and choice is not None and previous:
        if choice >= len(previous):
            return reply("没有这项，请从已列出的订单里选一笔。", ctx), None
        target = previous[choice]
    list_all = re.search(r"所有|全部|我的订单|订单列表|我的行程|看下订单|我的预订|查一下订单|查订单|换一笔", q)
    if not target and not explicit and not list_all and ctx.get("last") == "order" and not _kind(q):
        target = ctx.get("order_id")
    with transaction() as db:
        user = current(db, uid, lock=True)
        session = actions.get_session(db, user, state["sid"])
        if not explicit and not target:
            city, hotel_id = lang.catalog(q)
            listing = service.list_orders(
                db, user, city=city, hotel_id=hotel_id, depart_date=lang.checkin(q), room_kind=_kind(q), size=8
            )
            if listing["total"] != 1 or list_all:
                ctx.update(last="order", order_id=None, order_choices=[i["order_id"] for i in listing["items"]])
                actions.invalidate(db, session)
                if not listing["items"]:
                    return reply("没有找到符合条件的订单，请核对城市或订单号。", ctx), None
                prompt = f"找到 {listing['total']} 笔订单。"
                if listing["total"] > 8:
                    prompt += "这里列出最近 8 笔。"
                prompt += "请点选一笔，或回复订单号，我会单独核对。"
                return reply(prompt, ctx, orders=listing["items"]), None
            target = listing["items"][0]["order_id"]
        try:
            order = service.require_order(db, user, order_no=explicit, order_id=target)
        except BusinessError as exc:
            actions.invalidate(db, session)
            ctx.update(last="order", order_id=None, order_choices=[])
            return reply(str(exc), ctx), None
        actions.invalidate(db, session, except_order=order.id)
        ctx.update(last="order", order_id=order.id)
        if order.id not in previous:
            ctx["order_choices"] = [order.id]
        session.context = ctx
        details = service.detail(db, user, order)
        details["citation"] = policy_citation(db.get(Document, order.policy_id))
        return None, details


def order(state: dict) -> dict:
    ctx, q = dict(state["context"]), state["message"]
    clarification, details = _order_query(state, ctx, q)
    if clarification:
        return clarification
    row = details["order"]
    citations = [details["citation"]]
    kind = lang.change_kind(q)
    payload = {"citations": citations, "orders": [row]}
    if kind and row["can_apply"]:
        amount = None
        short = lang.ORDER_NO.sub("", q)
        if kind == "apply_refund":
            if re.search(r"[-负]\s*\d", short):
                raise BusinessError("退款金额应为正数。")
            match = re.search(
                r"(?:退(?:回|款|还)?\s*[¥￥]?\s*|[¥￥])(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*[元块]", short
            )
            if match:
                amount = money(match[1] or match[2])
            elif re.search(r"部分|一半|[一二三四五六七八九十百千万\d]+", short):
                return reply("请用数字明确退款金额，例如“申请退款 100 元”。", ctx, **payload)
        card = actions.prepare(
            state["uid"],
            kind,
            order_id=row["order_id"],
            amount=amount,
            reason="对话申请",
            session_id=state["sid"],
            turn_id=state["tid"],
        )
        return reply(
            "已按预订时的条款试算。[1] 请核对下方费用，确认前订单不会改变。", ctx, action=card, **payload
        )
    policy = row["policy"]
    text = f"{row['hotel_name']}的{row['kind_name']}，入住日为 {row['depart_date']}。"
    if row["blocked"]:
        text += row["blocked"]
    else:
        text += f"{policy['hint']}，当前可退 ¥{row['balance']:.2f}。"
    text += f"\n按预订时的《{policy['policy_name']}》第 {policy['version']} 版核对。[1]"
    if details["refunds"]:
        last = details["refunds"][0]
        text += f"\n最近一笔退款 {last['refund_no']}，¥{last['amount']:.2f}，{last['status_label']}。"
    if not row["blocked"]:
        text += "\n这次仅查询，未提交任何操作。"
    return reply(text, ctx, **payload)


def web(state: dict) -> dict:
    ctx, q = dict(state["context"]), state["message"]
    result = live.search(q, ctx)
    if result.get("citations"):
        if lang.LIVE.search(q):
            ctx["web_question"] = q
        ctx["last"] = "web"
    return reply(result.pop("answer"), ctx, **result)


def knowledge(state: dict) -> dict:
    ctx, q = dict(state["context"]), state["message"]
    prior = ctx.get("knowledge", {}) if ctx.get("last") == "knowledge" else {}
    city, hotel_id = lang.catalog(q, ctx.get("city", ""))
    if city != prior.get("city"):
        prior = {}
    kind = _kind(q) or prior.get("room_kind", "")
    hotel_id = hotel_id or prior.get("hotel_id")
    question = q
    if city and city not in q:
        question = city + " " + q
    if (
        prior.get("topic")
        and re.search("那|呢|换成|再说|还有|怎么样", q)
        and not re.search("美食|路线|旅游|景点|攻略|入住时间", q)
    ):
        question = prior["topic"] + " " + question
    is_policy = bool(re.search("退订|退款|取消|可退|能退|免费退", question))
    arrival = lang.checkin(q) if is_policy and "入住" in q else None
    if not arrival and is_policy and prior.get("arrival"):
        arrival = date.fromisoformat(prior["arrival"])
    ctx.update(
        last="knowledge",
        city=city,
        knowledge={
            "city": city,
            "hotel_id": hotel_id,
            "room_kind": kind,
            "arrival": arrival.isoformat() if arrival else None,
            "topic": "退订政策" if lang.POLICY.search(question) and re.search("退|取消", question) else "",
        },
    )
    with SessionLocal() as db:
        result = answer_question(
            db,
            question,
            city=city,
            hotel_id=hotel_id,
            room_kind=kind,
            on_date=lang.checkin(q) if re.search("生效|查询日期", q) else None,
            checkin=arrival,
        )
    return reply(result.pop("answer"), ctx, **result)


def data(state: dict) -> dict:
    ctx = dict(state["context"])
    with SessionLocal() as db:
        user = current(db, state["uid"])
    previous = ctx.get("plan") if ctx.get("last") == "data" else None
    result = answer_data(user, state["message"], previous)
    ctx.update(last="data", plan=result["plan"])
    if result.get("clarify"):
        return reply(
            result["summary"], ctx, suggestions=["退款申请数", "申请退款金额", "退款订单数", "退款到账金额"]
        )
    return reply(result["summary"], ctx, analysis=result)


def casual(state: dict) -> dict:
    ctx = dict(state["context"])
    ctx["last"] = "chitchat"
    if state["intent"] == "clarify":
        return reply(
            "你想找酒店、查订单，还是了解目的地？加上城市、入住日期或订单号，我就能继续。",
            ctx,
            suggestions=["查我的订单", "找大理 400 元以内的酒店", "大理怎么玩"],
        )
    if settings.llm_api_key:
        try:
            stream = llm.chat(
                [
                    {
                        "role": "system",
                        "content": "你是行屿旅行助理。用中文简短回应问候，介绍酒店搜索、资料查询和模拟订单。不要宣称已办理任何业务。",
                    },
                    {"role": "user", "content": redact(state["message"])},
                ],
                stream=True,
            )
            return reply("".join(stream)[:1200], ctx)
        except Exception:
            pass
    return reply(
        "你好，我是行屿。告诉我目的地和预算，我可以帮你挑酒店、找攻略，也能按订单核对退订费用。",
        ctx,
        suggestions=["查我的订单", "找大理 400 元以内的酒店", "大理洱海环湖怎么玩"],
    )
