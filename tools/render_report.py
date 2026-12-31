"""将可复核的本次实验、样例及线上调用汇总为离线 HTML。"""

import json
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs"
evaluation = json.loads((DOC / "evaluation.json").read_text(encoding="utf-8"))
questions = json.loads((ROOT / "backend/evaluation/questions.json").read_text(encoding="utf-8"))
model = json.loads((DOC / "deepseek-check.json").read_text(encoding="utf-8"))


def fmt(value: object) -> str:
    return escape(str(value))


def table(header: list[str], rows: list[list[str]]) -> str:
    head = "".join(f"<th>{fmt(field)}</th>" for field in header)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<div class="table"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def badge(ok: bool) -> str:
    return '<span class="ok">命中</span>' if ok else '<span class="bad">未命中</span>'


vector_label = "BGE-M3" if evaluation["embedding"].startswith("bge-m3-") else "特征向量"
modes = {
    "keyword": "BM25",
    "vector": vector_label,
    "fusion": "融合",
    "hybrid": "精排后" if evaluation.get("reranker") else "最终结果",
}
rank_table = table(
    ["方法", "首条命中", "前三命中"],
    [
        [label, str(evaluation["top1_hits"][key]), str(evaluation["top3_hits"][key])]
        for key, label in modes.items()
    ],
)
n = len(evaluation["retrieval"])
bars = ""
for code, name in modes.items():
    hits = evaluation["top3_hits"][code]
    bars += f'<div class="bar"><span>{name}</span><div><i style="width:{100 * hits / n:.2f}%"></i></div><b>{hits} / {n}</b></div>'

topics = []
for sample in evaluation["retrieval"]:
    evidence = ""
    for k, label in modes.items():
        evidence += f"<b>{label}</b><ol>" + "".join(f"<li>{fmt(x)}</li>" for x in sample[k]["top3"]) + "</ol>"
    miss = "miss" if any(not sample[key]["hit"] for key in modes) else "matched"
    topics.append(
        [
            f'<details class="{miss}"><summary>{fmt(sample["question"])}</summary><p>预期命中《{fmt(sample["target"])}》</p>{evidence}</details>',
            *[badge(sample[k]["hit"]) for k in modes],
        ]
    )
claims = [[fmt(r["question"]), fmt(r["phrase"]), fmt(r["citation"] or "缺失")] for r in evaluation["claims"]]
checks = []
for row, (question, gold) in zip(evaluation["reports"], questions["reports"], strict=True):
    assert question == row["question"]
    checks.append(
        [
            f"<details><summary>{fmt(question)}</summary><b>对照 SQL</b><pre>{fmt(gold)}</pre><b>系统执行</b><pre>{fmt(row['sql'])}</pre></details>",
            fmt(row["expected"]),
            fmt(row["actual"]),
            "一致" if row["correct"] else "有差异",
        ]
    )
cases = {
    "normal": "正常确认",
    "status_changed": "确认前订单已完成",
    "duplicate": "重复确认",
    "rejected": "主动撤回",
    "unauthorized": "其他账号尝试确认",
}
outcomes = {
    "succeeded": "执行成功",
    "invalidated": "条件变化，已失效",
    "rejected": "已撤回",
    "denied": "已拒绝",
}
states = {"cancelled": "已取消", "completed": "已完成", "paid": "已支付"}
flows = [
    [
        cases[r["case"]],
        outcomes[r["result"]],
        states[r["status"]],
        str(r["refunds"]),
        "<small>" + " → ".join(r["events"]) + "</small>",
    ]
    for r in evaluation["confirmations"]
]
calls = [c for row in model for c in row["model_calls"]]
run_table = []
for entry in model:
    run_table.append(
        [
            f"<details><summary>{fmt(entry['question'])}</summary><p>{fmt(entry['excerpt'])}</p></details>",
            str(len(entry["model_calls"])),
            f"{entry['first_token_ms']} ms",
            f"{entry['elapsed_ms']} ms",
            str(entry["references"]),
        ]
    )
follow = evaluation["followup"]
total_tokens = sum(c["input_tokens"] + c["output_tokens"] for c in calls)
no_thinking = sum(c["ok"] and not c["thinking"] and c.get("reasoning_tokens") == 0 for c in calls)


def performance_section():
    run = json.loads((DOC / "performance.json").read_text(encoding="utf8"))
    before = json.loads((DOC / "performance-before.json").read_text(encoding="utf8"))
    publication = json.loads((DOC / "index-performance.json").read_text(encoding="utf8"))
    names = {
        "hotels": "酒店筛选",
        "orders": "订单列表",
        "itinerary": "行程规划",
        "overview": "经营看板",
        "knowledge": "知识检索",
        "chat_sse": "订单对话",
    }
    results = run["results"]
    ok = sum(x["success"] for x in results.values())
    total = sum(x["requests"] for x in results.values())
    warmup_errors = sum(sum(x["warmup_errors"].values()) for x in results.values())
    rows = []
    for key, label in names.items():
        item = results[key]
        latency = item["latency_ms"] or {}
        rows.append(
            [
                label,
                f"{item['success']}/{item['requests']}",
                f"{item['error_pct']}%",
                fmt(item["success_per_s"]),
                *[fmt(latency.get(p, "—")) for p in ("p50", "p95", "p99")],
            ]
        )
    metrics = table(["场景", "成功数", "错误率", "成功请求/秒", "P50", "P95", "P99"], rows)
    chat_rows = []
    for label, run_data in [("调整前", before), ("调整后", run)]:
        chat = run_data["results"]["chat_sse"]
        for part, key in [("首字", "first_token_ms"), ("完整响应", "latency_ms")]:
            times = chat[key] or {}
            chat_rows.append([label + " · " + part, *[fmt(times.get(p, "—")) for p in ("p50", "p95", "p99")]])
    chats = table(["订单对话", "P50", "P95", "P99"], chat_rows)
    changes = []
    for old, new in zip(publication["before"], publication["after"], strict=True):
        changes.append(
            [
                "新增一段" if old["operation"] == "upload" else "手动全量重建",
                *[
                    fmt(v)
                    for v in (
                        old["elapsed_ms"],
                        new["elapsed_ms"],
                        old["write_ms"],
                        new["write_ms"],
                        new["reused"],
                    )
                ],
            ]
        )
    index_table = table(["操作", "原总耗时", "现总耗时", "原写事务", "现写事务", "复用片段"], changes)
    return f"""
<section id="performance"><h2>本机并发与知识库发布（P2 基线）</h2><p class="note">下列数据来自加入精排与新功能之前的 P2 性能实验，不能代表当前完整语义检索耗时。</p>
<p>六项共 {ok} / {total} 次成功，预热错误 {warmup_errors} 次。单进程回环 HTTP，{run["concurrency"]} 个并发客户端，每项先预热 {run["warmup_per_scenario"]} 次，再测 {run["samples_per_scenario"]} 次。下表延迟单位为毫秒。</p>
<p class="meta">{fmt(run["environment"]["os"])} · Python {fmt(run["environment"]["python"])} · SQLite · {fmt(run["fixture"]["store"])} · {fmt(run["fixture"]["embedding"])}</p>
{metrics}
<p class="note">逐场景执行，百分位按成功请求的最近秩计算。固定问题走本地业务与知识检索，未计入在线模型、外部底图、广域网和浏览器绘制。此结果只反映本机小样本。</p>
<h3>SQLite 写入排队前后</h3>
{chats}
<p>订单咨询包含登记、业务核对、保存回复及首字计时。同进程写入先排队，再领取数据库连接，减少同时争抢 SQLite 写锁的请求。请同时比较中位和尾部耗时；首字从发起请求到客户端读到首个有效文本片段。</p>
<h3>上传新资料时复用旧向量</h3>
{index_table}
<p>两版分别测一次，起始 520 个片段，上传后 521 个。写事务从取得 SQLite 写锁到提交前计时。手动重建会重新计算全部向量，推理阶段已移到写事务外。总耗时受本机负载影响。</p>
<p class="note">原始记录　<a href="performance-before.json">排队调整前</a>　<a href="performance.json">调整后</a>　<a href="index-performance.json">发布耗时</a></p>
</section>
"""


pictures = {
    "traveler": "旅行助理",
    "commercial-guest": "个人中心",
    "commercial-merchant": "商家工作台",
    "commercial-system": "系统监控",
    "draft": "对话草稿",
    "graph": "地点图谱",
    "road": "驾车路线",
    "trip": "行程规划",
    "trip-mobile": "手机路线",
    "hotels": "找酒店",
    "inventory": "酒店管理",
    "inventory-mobile": "区域运营",
    "orders": "我的订单",
    "stats": "经营看板",
    "knowledge": "知识库",
    "mobile": "手机宽度",
    "login": "登录",
}
screens = "".join(
    f'<button type="button" data-src="screens/{k}.png" aria-pressed="{str(i == 0).lower()}">{v}</button>'
    for i, (k, v) in enumerate(pictures.items())
)
body = f"""
<header><div class="wrap between"><a class="brand" href="#top"><img alt="" src="../frontend/public/favicon.svg">行屿旅行</a>
<nav><a href="#knowledge">检索</a><a href="#reports">问数</a><a href="#business">办理</a><a href="#performance">性能</a><a href="#model">模型</a><a href="#screen">界面</a></nav></div></header>
<main class="wrap" id="top">
<div class="hero">
<h1>旅游智能助理平台<br>实验与验收记录</h1>
<p>对照同一批条款、订单和退款记录，验证每轮答复用到了哪些条件，以及确认后实际发生的变化。</p></div>
<section><h2>H5 模拟支付版验收</h2><p>后端 158 项、浏览器 25 组、Web 通信 3 项和移动端 6 项单测通过。上一轮临时 MySQL 已验证商家隔离、领券核销、退款和对账。</p>
<p>移动端以 H5 运行。支付及退款只进行模拟，外部支付路由关闭，短信采用测试替身。下方检索、性能和模型记录来自此前分阶段实验。</p>
<a href="商业版使用说明.md">演示指南</a>　<a href="支付短信与部署.md">渠道配置与限制</a>　<a href="../mobile/README.md">移动端工程</a></section>
<p class="meta">业务时钟 {fmt(evaluation["frozen_time"])}　随机种子 {evaluation["seed"]}　{evaluation["orders"]} 笔模拟订单　{evaluation["documents"]} 份资料　{evaluation["chunks"]} 个片段</p>
<section id="knowledge">
<h2>普通房和特价房能否用同一条规则？</h2>
<div class="pair"><article><b>XY1001　普通房</b><h3>18:00 前可免费取消</h3><p>截至入住前一天北京时间 18 点，可退回剩余已付金额。截止后需人工核对首晚费用。</p></article>
<article><b>XY1002　限时特价房</b><h3>预订后不可退</h3><p>同一家酒店、相同入住日，特价房适用独立条款，自助可退金额为零。</p></article></div>
<h3>前三个片段命中预期条款的比例</h3>
<p>同一组 {n} 道题，使用相同的范围、房型与生效日期。目标标题出现在前三名即算命中。本次编码器为 {fmt(evaluation["embedding"])}，混合检索使用 RRF，常数为 60。</p>
<p>本次精排模型为 {fmt(evaluation.get("reranker") or "未启用")}，最多检查 {evaluation.get("rerank_candidates", 0)} 个候选。下表为命中题数，最终排序保留合同优先级，并为向量首选提供保护。</p>
{rank_table}
<p class="note">精排前后，首条命中从 {evaluation["top1_hits"]["fusion"]} 题变为 {evaluation["top1_hits"]["hybrid"]} 题，前三条命中从 {evaluation["top3_hits"]["fusion"]} 题变为 {evaluation["top3_hits"]["hybrid"]} 题。这套题参与过排序调整，结果用于回归，不能当作独立测试集的准确率。</p>
<div class="bars">{bars}</div>
<p>新增的 80 道题按地点与路线模板构造。混合检索遇到地点手册时会保留语义首选并优先展示不同文档。展开下表可以核对每种方法返回的标题。仅凭这套小样本不能判断各方法在其他资料上的优劣。</p>
<details class="block"><summary>检查 {n} 道题的召回结果</summary>
<label><input type="checkbox" id="miss"> 只看发生漏检的题</label>
<div id="recall">{table(["点击题目看前三条", *modes.values()], topics)}</div></details>
<details class="block"><summary>核对条款与地点引文　{evaluation["supported"]} / {len(claims)} 个目标短句有原文依据</summary>
<p>短句须同时出现在答复和所引片段中。新增 60 道地点时长题来自规划目录，用于一致性回归，不是独立事实核查。</p>
{table(["问题", "目标短句", "引用位置"], claims)}</details>
</section>
<section id="reports"><h2>同一笔退款，应该记在哪个月？</h2>
<p>XY3001 月底先后提交 120 元和 30 元的申请，次月首日两笔均模拟到账。</p>
<div class="timeline"><article><b>11 月 30 日提交</b><h3>2 笔申请</h3><span>申请金额 150 元</span></article><span aria-hidden="true">→</span><article><b>12 月 1 日到账</b><h3>1 笔退款订单</h3><span>2 笔流水，合计到账 150 元</span></article></div>
<p>本月到账合计 <strong>{follow["total"]:,.2f} 元</strong>，按酒店分为 {follow["hotel_rows"]} 组，分组合计 {follow["sum"]:,.2f} 元。每家酒店的结果均与手写查询一致。</p>
<details class="block"><summary>查看 {evaluation["correct"]} / {len(checks)} 项问数对照及 SQL</summary>{table(["点击问题比较 SQL", "对照值", "执行值", "结果"], checks)}</details>
</section>
<section id="business"><h2>确认仍然有效吗？</h2><p>每个场景先恢复同一快照。试算后订单仍为已支付，只有确认时满足条件才允许变更。</p>
{table(["场景", "执行回执", "订单状态", "新增退款", "相关审计事件"], flows)}
<p class="note">重复确认复用首次回执。越权请求未改变原订单，表中仅列该确认卡实际产生的事件。</p>
</section>
{performance_section()}
<section id="model"><h2>DeepSeek V4.1 Flash 联调</h2>
<p>三轮对话共调用 {len(calls)} 次，{no_thinking} 次返回思考 token 为 0。请求的输入、输出 token 合计 {total_tokens}。模型标识为 <code>deepseek-flash</code>，请求明确关闭思考。</p>
{table(["点击问题查看答复节选", "调用次数", "首段就绪", "请求总耗时", "引用数"], run_table)}
<p class="note">这是三条独立的线上样例。首段耗时按后端准备发送时刻记录，未计真实终端的网络与绘制。固定题集离线运行，结果不代表该大模型的通用准确率。</p></section>
<section id="screen"><h2>界面实测</h2><div class="shots">{screens}</div>
<figure><img id="shot" alt="旅行助理" src="screens/traveler.png"></figure>
<p>Windows 11 和 Chromium 下验证了桌面和手机宽度的浏览器界面。测试使用模拟酒店与订单，不包含真实支付渠道。</p>
</section>
<footer><a href="evaluation.json">实验原始结果</a><a href="deepseek-check.json">模型请求记录</a><a href="../backend/evaluation/questions.json">固定题集</a><a href="复验说明.md">复验步骤</a><a href="http://127.0.0.1:8835/">打开本机应用</a></footer>
</main>
"""
template = Path(__file__).with_name("report_template.html").read_text(encoding="utf-8")
(DOC / "实验与验收.html").write_text(
    "\n".join(line.rstrip() for line in template.replace("{{report}}", body).splitlines()) + "\n",
    encoding="utf-8",
)
