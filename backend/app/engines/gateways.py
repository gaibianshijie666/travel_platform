"""微信 Native / 支付宝当面付。第三方状态通过 SDK 验签的主动查询核对。"""

import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from app.config import settings
from app.core.common import BEIJING


@dataclass(frozen=True)
class Ticket:
    channel: str
    ref: str
    amount: Decimal
    original: str = ""
    total: Decimal | None = None
    transaction_id: str = ""


def channels():
    if settings.demo_enabled or settings.payment_mode != "live":
        return []
    allowed = set(x.strip() for x in settings.payment_channels.split(","))
    result = []
    if "wechat" in allowed and all(
        [
            settings.wx_app_id,
            settings.wx_mch_id,
            settings.wx_cert_serial,
            settings.wx_public_key_id,
            settings.wx_api_v3_key,
            settings.wx_notify_url.startswith("https://"),
            Path(settings.wx_private_key_file).is_file(),
            Path(settings.wx_public_key_file).is_file(),
        ]
    ):
        result.append("wechat")
    if "alipay" in allowed and all(
        [
            settings.alipay_app_id,
            Path(settings.alipay_private_key_file).is_file(),
            Path(settings.alipay_public_key_file).is_file(),
        ]
    ):
        result.append("alipay")
    return result


def _pem(path):
    return Path(path).read_text(encoding="utf-8").strip()


def client(channel):
    if channel not in channels():
        raise ValueError("channel not configured")
    if channel == "wechat":
        from wechatpayv3 import WeChatPay, WeChatPayType

        return WeChatPay(
            wechatpay_type=WeChatPayType.NATIVE,
            mchid=settings.wx_mch_id,
            private_key=_pem(settings.wx_private_key_file),
            cert_serial_no=settings.wx_cert_serial,
            appid=settings.wx_app_id,
            apiv3_key=settings.wx_api_v3_key,
            notify_url=settings.wx_notify_url,
            public_key=_pem(settings.wx_public_key_file),
            public_key_id=settings.wx_public_key_id,
            timeout=12,
        )
    from alipay import AliPay

    return AliPay(
        appid=settings.alipay_app_id,
        app_private_key_string=_pem(settings.alipay_private_key_file),
        alipay_public_key_string=_pem(settings.alipay_public_key_file),
        debug=settings.alipay_sandbox,
    )


def _wx(result):
    code, raw = result
    if code not in (200, 204):
        raise ValueError("WeChat response not confirmed")
    return json.loads(raw) if raw else {}


def _ali(response, ref):
    if response.get("code") != "10000" or response.get("out_trade_no") != ref:
        raise ValueError("Alipay response not confirmed")
    return response


def submit(t: Ticket, expires):
    gateway = client(t.channel)
    if t.channel == "wechat":
        if t.original:
            _wx(
                gateway.refund(
                    out_refund_no=t.ref,
                    transaction_id=t.transaction_id,
                    amount={"refund": int(t.amount * 100), "total": int(t.total * 100), "currency": "CNY"},
                    notify_url=settings.wx_notify_url,
                )
            )
            return ""
        return _wx(
            gateway.pay(
                description="行屿旅行酒店预订",
                out_trade_no=t.ref,
                time_expire=expires.replace(tzinfo=BEIJING).isoformat(),
                amount={"total": int(t.amount * 100), "currency": "CNY"},
            )
        )["code_url"]
    if t.original:
        _ali(
            gateway.api_alipay_trade_refund(
                out_trade_no=t.original, refund_amount=str(t.amount), out_request_no=t.ref
            ),
            t.original,
        )
        return ""
    return _ali(
        gateway.api_alipay_trade_precreate(
            subject="行屿旅行酒店预订",
            out_trade_no=t.ref,
            total_amount=str(t.amount),
            timeout_express="10m",
            notify_url=settings.alipay_notify_url or None,
        ),
        t.ref,
    )["qr_code"]


def close(t: Ticket):
    if t.original:
        raise ValueError("cannot close a refund")
    gateway = client(t.channel)
    if t.channel == "wechat":
        _wx(gateway.close(out_trade_no=t.ref))
    else:
        _ali(gateway.api_alipay_trade_close(out_trade_no=t.ref), t.ref)


def verify_state(t: Ticket, r: dict):
    if t.channel == "wechat":
        if (
            r.get("out_trade_no") != (t.original or t.ref)
            or r.get("mchid", settings.wx_mch_id) != settings.wx_mch_id
        ):
            raise ValueError("mismatched merchant/order")
        if t.original:
            if r.get("out_refund_no") != t.ref or r.get("transaction_id") != t.transaction_id:
                raise ValueError("mismatched refund")
            state = r["status"]
            ident = r.get("refund_id")
        else:
            if r.get("appid") != settings.wx_app_id or r.get("mchid") != settings.wx_mch_id:
                raise ValueError("mismatched app")
            state = r["trade_state"]
            ident = r.get("transaction_id")
            if state in {"CLOSED", "REVOKED", "PAYERROR"}:
                return "closed", ""
        if state != "SUCCESS":
            return "pending", ""
        amount = r["amount"]
        if amount.get("currency", "CNY") != "CNY" or amount["total"] != int((t.total or t.amount) * 100):
            raise ValueError("wrong total")
        if t.original and amount["refund"] != int(t.amount * 100):
            raise ValueError("wrong refund amount")
    else:
        _ali(r, t.original or t.ref)
        if t.original:
            if r.get("out_request_no") != t.ref or r.get("trade_no") != t.transaction_id:
                raise ValueError("mismatched refund")
            if r.get("refund_status") != "REFUND_SUCCESS":
                return "pending", ""
            if Decimal(str(r["refund_amount"])) != t.amount:
                raise ValueError("wrong refund amount")
            ident = t.ref
        else:
            if r["trade_status"] == "TRADE_CLOSED":
                return "closed", ""
            if r["trade_status"] not in ("TRADE_SUCCESS", "TRADE_FINISHED"):
                return "pending", ""
            if Decimal(str(r["total_amount"])) != t.amount:
                raise ValueError("wrong total")
            ident = r.get("trade_no")
    if not ident:
        raise ValueError("missing transaction id")
    return "success", ident


def query(t: Ticket):
    gateway = client(t.channel)
    if t.channel == "wechat":
        response = _wx(
            gateway.query_refund(out_refund_no=t.ref) if t.original else gateway.query(out_trade_no=t.ref)
        )
    elif t.original:
        response = gateway.api_alipay_trade_fastpay_refund_query(out_request_no=t.ref, out_trade_no=t.original)
    else:
        response = gateway.api_alipay_trade_query(out_trade_no=t.ref)
    return verify_state(t, response)
