"""根据规划器的同一份地点资料生成可溯源的城市小册，保留同名人工版本。"""

from datetime import date

from sqlalchemy import select

from app.engines.places import PLACES, distance
from app.engines.rag.ingest import prepare_document
from app.models import Document

SOURCE = "行屿路线手册 · 演示估算，非官方报价"
ROUTES = {
    "大理": ["古城与三塔", "海西看水", "喜洲到海东", "下关慢游"],
    "丽江": ["古城与黑龙潭", "东巴与束河", "白沙手艺", "拉市海到东巴谷"],
    "成都": ["三国与街巷", "茶馆与城市记忆", "草堂与巴蜀", "熊猫与锦江"],
    "西安": ["钟鼓与巷食", "城墙与碑帖", "曲江看唐风", "临潼访秦"],
    "三亚": ["市区山海", "天涯西线", "雨林与舞台", "海棠湾亲子"],
}
IDEAS = {
    "自然": "先观察地貌和植被，再选一小段步道，遇雨缩短户外段",
    "人文": "先了解年代与用途，再找一处能体现当地工艺的细节",
    "摄影": "试着分别拍一张环境全景和一张局部特写，避免挡住通行",
    "美食": "小份分食，先问当日价格、配料和口味，再决定是否追加",
    "亲子": "请孩子选一个最感兴趣的细节，结束时用自己的话讲一遍",
    "慢游": "只选一段主要路线，中途安排坐下休息的时间",
}


def guides():
    for city, places in PLACES.items():
        for p in places:
            near = sorted((x for x in places if x != p), key=lambda x: distance(x, p))
            alternative = next(x for x in near if set(x["tags"]) & set(p["tags"]))
            label = p["name"]
            yield (
                city,
                label + "游览手记",
                {
                    "看点": f"{city}的{label}适合{'和'.join(p['tags'])}。{p['idea']}。",
                    "游览时长": f"{label}建议安排{p['minutes']}分钟，不含排队和到达时间。{p['tip']}。",
                    "体验建议": f"{label}的{p['tags'][0]}体验：{IDEAS[p['tags'][0]]}。",
                    "活动预算": f"{label}每人活动预留{p['cost']}元，双人约{p['cost'] * 2}元。此为规划假设，实际门票与交通另核。",
                    "附近顺路": f"从{label}到{near[0]['name']}直线约{distance(p, near[0])}公里，到{near[1]['name']}约{distance(p, near[1])}公里，实际按道路规划。",
                    "备选地点": f"若{label}不便前往，可考虑{alternative['name']}，{alternative['idea']}，预计{alternative['minutes']}分钟。",
                },
            )
        for i, title in enumerate(ROUTES[city]):
            groups = [(0, 1, 2), (3, 4, 5), (6, 7, 8), (9, 10, 11)]
            if city == "大理":
                groups = [(0, 1, 3), (4, 5, 11), (6, 7, 8), (9, 10, 2)]
            a, b, c = (places[j] for j in groups[i])
            yield (
                city,
                city + title + "一日参考",
                {
                    "游览顺序": f"{a['name']} → {b['name']} → {c['name']}。两段直线合计约{distance(a, b) + distance(b, c):.1f}公里，先核对绕行与预约时间。",
                    "第一站": f"{a['name']}：{a['idea']}。{a['tip']}。",
                    "第二站": f"{b['name']}：{b['idea']}。{b['tip']}。",
                    "第三站": f"{c['name']}：{c['idea']}。{c['tip']}。",
                    "行程取舍": f"三站活动共{sum(x['minutes'] for x in (a, b, c))}分钟，单人活动预留{sum(x['cost'] for x in (a, b, c))}元。若时间有限，优先{a['name']}和{b['name']}。",
                },
            )


def missing(db):
    existing = set(db.execute(select(Document.city, Document.name)))
    return [(city, name, sections) for city, name, sections in guides() if (city, name) not in existing]


def prepare(db):
    for city, name, sections in missing(db):
        body = "# " + name + "\n" + "\n".join(f"## {heading}\n{text}" for heading, text in sections.items())
        yield prepare_document(db, name, body, city=city, source=SOURCE, valid_from=date(2020, 1, 1))
