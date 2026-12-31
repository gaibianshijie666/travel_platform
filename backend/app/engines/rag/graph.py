"""按生效版本从当前索引构建地点关系图。图边与节点事实保留原段落证据。"""

import re
from collections import defaultdict, deque
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.common import today
from app.core.policy import effective
from app.engines.places import PLACES, THEMES
from app.models import Chunk, KnowledgeIndex

PLACES_BY_CITY = {city: [p["name"] for p in places] for city, places in PLACES.items()}
REGIONS = {name: c for c, names in PLACES_BY_CITY.items() for name in names}
LINK_QUERY = re.compile("附近|周边|顺路|接着去|接下来去|备选|替代|同一条路线|同一线路|相邻|沿途|知识图谱")
TOPICS = {
    "美食": "美食|小吃|好吃|吃饭",
    "摄影": "摄影|拍照|拍摄",
    "亲子": "亲子|带娃|孩子|儿童",
    "自然": "自然|山水",
    "人文": "人文|历史",
    "慢游": "慢游|散步|慢逛",
}


def anchor(query: str) -> str:
    return next((name for name in sorted(REGIONS, key=len, reverse=True) if name in query), "")


def relation_query(query: str) -> bool:
    return bool(
        LINK_QUERY.search(query)
        and anchor(query)
        and not re.search("订单|退订|退款|酒店|房型|预订|住宿", query)
    )


def _evidence(doc, chunk):
    return {
        "document_id": doc.id,
        "document_name": doc.name,
        "version": doc.version,
        "source": doc.source,
        "chunk_id": chunk.id,
        "heading_path": chunk.heading_path,
        "line": chunk.line,
        "snippet": chunk.content,
    }


def _graph(db: Session, city: str, on_date: date | None):
    index = db.get(KnowledgeIndex, 1)
    nodes = {}
    edges = defaultdict(list)
    if not index or not index.generation:
        return nodes, edges
    docs = {
        d.id: d
        for d in effective(db, on_date or today())
        if d.city == city and not (d.policy_code or d.room_kind or d.hotel_id)
    }
    names = PLACES_BY_CITY[city]
    chunks = db.scalars(
        select(Chunk)
        .where(Chunk.generation == index.generation, Chunk.document_id.in_(docs))
        .order_by(Chunk.id)
    )
    for part in chunks:
        doc = docs[part.document_id]
        title = part.heading_path.split(" / ")[-1]
        subject = doc.name.removesuffix("游览手记")
        evidence = _evidence(doc, part)
        if title == "看点" and subject in names and subject in part.content:
            tags = [t for t in THEMES if t in part.content.partition("。")[0]]
            nodes[subject] = (tags, evidence)
        elif title in ("附近顺路", "备选地点") and subject in names and subject in part.content:
            for other in names:
                if other != subject and other in part.content:
                    edges[subject].append((other, title, evidence))
        elif "→" in part.content:
            # 允许同城上传资料声明明确的有向边，不从相邻词或模型猜测关系。
            for line in part.content.splitlines():
                points = [p.strip() for p in line.split("。")[0].split("→")]
                for left, right in zip(points, points[1:], strict=False):
                    if left in names and right in names and left != right:
                        edges[left].append((right, "同线下一站", evidence))
    return nodes, edges


def explore(
    db: Session, start: str, topic: str = "", relation: str = "", on_date: date | None = None, limit: int = 5
) -> dict:
    city = REGIONS[start]
    nodes, edges = _graph(db, city, on_date)
    visited = {start}
    queue = deque([(start, [])])
    refs = []
    numbers = {}
    results = []

    def cite(evidence):
        key = evidence["chunk_id"]
        if key not in numbers:
            numbers[key] = len(refs) + 1
            refs.append({**evidence, "index": numbers[key]})
        return numbers[key]

    while queue and len(results) < limit:
        place, path = queue.popleft()
        for target, label, proof in edges[place]:
            if target in visited or target not in nodes or (relation and label != relation):
                continue
            trail = [*path, (target, label, proof)]
            visited.add(target)
            tags, fact = nodes[target]
            if len(trail) < 2:
                queue.append((target, trail))
            if topic and topic not in tags:
                continue
            results.append(
                {
                    "place": target,
                    "tags": tags,
                    "description": fact["snippet"],
                    "fact": cite(fact),
                    "path": [{"to": dest, "relation": rel, "ref": cite(src)} for dest, rel, src in trail],
                }
            )
            if len(results) >= limit:
                break
    return {
        "city": city,
        "start": start,
        "topic": topic,
        "relation": relation,
        "paths": results,
        "citations": refs,
        "nodes": len(nodes),
        "edges": sum(len(v) for v in edges.values()),
    }


def answer(db: Session, query: str, city: str, on_date: date | None):
    start = anchor(query)
    if not start or (city and REGIONS[start] != city):
        return None
    topic = next((t for t, p in TOPICS.items() if re.search(p, query.replace(start, ""))), "")
    relation = (
        "备选地点"
        if re.search("备选|替代", query)
        else "同线下一站"
        if re.search("同一条路线|同一线路|沿途", query)
        else "附近顺路"
        if re.search("附近|周边", query)
        else ""
    )
    graph = explore(db, start, topic, relation, on_date, limit=3)
    refs = graph.pop("citations")
    if not graph["paths"]:
        return {
            "answer": f"在{start}附近的两步关联中，暂未找到符合条件的地点。可以放宽兴趣或换个起点。",
            "citations": [],
            "graph": graph,
        }
    lines = []
    for item in graph["paths"]:
        path = start + "".join(f" → {step['to']} [{step['ref']}]" for step in item["path"])
        lines.append(f"{path}\n{item['description']} [{item['fact']}]")
    return {
        "answer": "\n\n".join(lines),
        "citations": refs,
        "graph": graph,
        "note": "按当前生效资料查找最多两步关联，实际通行请核对地图。",
    }
