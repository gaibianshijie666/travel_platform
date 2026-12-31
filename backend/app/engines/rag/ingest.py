"""原文和版本不可变。按标题、空行和句号切分，保留行号。"""

import hashlib
import re
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import ROOT
from app.core.common import BusinessError, today
from app.core.policy import ROOM_KINDS, TERMS
from app.models import Document, Hotel


def _key(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def prepare_document(
    db: Session,
    name: str,
    body: str,
    *,
    source: str = "演示旅行资料",
    city: str = "",
    hotel_id: int | None = None,
    room_kind: str = "",
    valid_from: date | None = None,
    valid_to: date | None = None,
    policy_code: str = "",
) -> Document:
    name = name.strip()
    body = body.replace("\r\n", "\n").replace("\r", "\n").strip()
    start = valid_from or today()
    if not body or not name or len(name) > 150 or not source.strip() or "\x00" in body:
        raise BusinessError("请填写有效的文档标题、来源和正文。")
    if valid_to and valid_to < start:
        raise BusinessError("失效日期不能早于生效日期。")
    if room_kind and room_kind not in ROOM_KINDS:
        raise BusinessError("请选择有效的房型。")
    if hotel_id is not None:
        hotel = db.get(Hotel, hotel_id)
        if not hotel or city and city != hotel.city:
            raise BusinessError("酒店与城市不匹配。")
        city = hotel.city
    if policy_code:
        if policy_code not in TERMS or not room_kind or (room_kind == "special") != (policy_code == "strict"):
            raise BusinessError("特价房仅支持不可退模板，普通房需选择免费退截止时间。")
        name = f"{city}{hotel.name if hotel_id else ''}{ROOM_KINDS[room_kind]}退订规则"
        # 可办理条款由服务统一生成。附注不参与计费，避免自然语言改变交易含义。
        body = f"# {name}\n\n## 退订条款\n{TERMS[policy_code].text}\n\n## 补充说明\n{body}"
    series = _key(f"{'policy' if policy_code else 'knowledge:' + name}|{city}|{hotel_id}|{room_kind}")
    digest = _key(body)
    old = db.scalar(
        select(Document).where(Document.series == series).order_by(Document.version.desc()).limit(1)
    )
    if old and (old.file_hash, old.source, old.valid_from, old.valid_to) == (digest, source, start, valid_to):
        raise BusinessError("相同内容和生效范围的文档已存在。")
    doc = Document(
        series=series,
        name=name,
        source=source.strip(),
        body=body,
        file_hash=digest,
        city=city,
        hotel_id=hotel_id,
        policy_code=policy_code,
        room_kind=room_kind,
        valid_from=start,
        valid_to=valid_to,
        version=old.version + 1 if old else 1,
    )
    return doc


def make_document(db: Session, name: str, body: str, **options) -> Document:
    doc = prepare_document(db, name, body, **options)
    db.add(doc)
    db.flush()
    return doc


def seed_documents(db: Session, directory: Path = ROOT / "seed_docs") -> None:
    city_names = {"chengdu": "成都", "sanya": "三亚", "xian": "西安", "dali": "大理", "lijiang": "丽江"}
    start = date(2020, 1, 1)
    for path in sorted(directory.glob("*.md")):
        body = path.read_text(encoding="utf-8-sig")
        name = body.splitlines()[0].strip("# ")
        make_document(db, name, body, city=city_names.get(path.stem.split("_")[0], ""), valid_from=start)
    for kind, policy in (("standard", "flex18"), ("special", "strict")):
        make_document(
            db,
            "退订规则",
            "仅适用于对应房型。核对已购订单时以成交条款为准。",
            source="行屿模拟酒店合同",
            room_kind=kind,
            valid_from=start,
            policy_code=policy,
        )


def chunks(body: str) -> list[tuple[str, int, str]]:
    headings: list[tuple[int, str]] = []
    current = []
    first_line = 1
    result = []

    def flush() -> None:
        text = "\n".join(current).strip()
        if text:
            path = " / ".join(item[1] for item in headings)
            result.append((path[:512], first_line, text))
        current.clear()

    for line, raw in enumerate(body.splitlines(), 1):
        value = raw.strip()
        match = re.match(r"^(#{1,6})\s+(.+)$", value)
        if match:
            flush()
            level = len(match[1])
            headings = [item for item in headings if item[0] < level] + [(level, match[2].strip())]
            continue
        if not value:
            continue
        if sum(len(x) + 1 for x in current) + len(value) > 680:
            flush()
        while len(value) > 680:
            end = max(value.rfind(mark, 320, 680) for mark in "。！？；") + 1 or 680
            result.append((" / ".join(h[1] for h in headings)[:512], line, value[:end]))
            value = value[end:]
        if not current:
            first_line = line
        current.append(value)
    flush()
    if not result:
        raise BusinessError("文档没有可索引的正文，请在标题下补充条款或段落。")
    return result
