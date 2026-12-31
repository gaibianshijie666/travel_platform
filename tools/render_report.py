"""将可复核的本次实验、样例及线上调用汇总为离线 HTML。"""

import json
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs"
evaluation = json.loads((DOC / "evaluation.json").read_text(encoding="utf-8"))
questions = json.loads(
    (ROOT / "backend/evaluation/questions.json").read_text(encoding="utf-8")
)
model = json.loads((DOC / "deepseek-check.json").read_text(encoding="utf-8"))


def fmt(value: object) -> str:
    return escape(str(value))


def table(header: list[str], rows: list[list[str]]) -> str:
    head = "".join(f"<th>{fmt(field)}</th>" for field in header)
    body = "".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows
    )
    return f'<div class="table"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def badge(ok: bool) -> str:
    return '<span class="ok">命中</span>' if ok else '<span class="bad">未命中</span>'


vector_label = "BGE-M3" if evaluation["embedding"].startswith("bge-m3-") else "特征向量"
modes = {"keyword": "关键词", "vector": vector_label, "hybrid": "混合检索"}
n = len(evaluation["retrieval"])
bars = ""
for code, name in modes.items():
    hits = evaluation["top3_hits"][code]
    bars += f'<div class="bar"><span>{name}</span><div><i style="width:{100 * hits / n:.2f}%"></i></div><b>{hits} / {n}</b></div>'

topics = []
for sample in evaluation["retrieval"]:
    evidence = ""
    for k, label in modes.items():
        evidence += (
            f"<b>{label}</b><ol>"
            + "".join(f"<li>{fmt(x)}</li>" for x in sample[k]["top3"])
            + "</ol>"
        )
    miss = "miss" if any(not sample[key]["hit"] for key in modes) else "matched"
    topics.append(
        [
            f'<details class="{miss}"><summary>{fmt(sample["question"])}</summary><p>预期命中《{fmt(sample["target"])}》</p>{evidence}</details>',
            *[badge(sample[k]["hit"]) for k in modes],
        ]
    )
claims = [
    [fmt(r["question"]), fmt(r["phrase"]), fmt(r["citation"] or "缺失")]
    for r in evaluation["claims"]
]
checks = []
for row, (question, gold) in zip(
    evaluation["reports"], questions["reports"], strict=True
):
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
no_thinking = sum(
    c["ok"] and not c["thinking"] and c.get("reasoning_tokens") == 0 for c in calls
)
pictures = {
    "traveler": "旅行助理",
    "hotels": "找酒店",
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
<nav><a href="#knowledge">检索</a><a href="#reports">问数</a><a href="#business">办理</a><a href="#model">模型</a><a href="#screen">界面</a></nav></div></header>
<main class="wrap" id="top">
<div class="hero">
<h1>旅游智能助理平台<br>实验与验收记录</h1>
<p>对照同一批条款、订单和退款记录，验证每轮答复用到了哪些条件，以及确认后实际发生的变化。</p></div>
<p class="meta">业务时钟 {fmt(evaluation["frozen_time"])}　随机种子 {evaluation["seed"]}　{evaluation["orders"]} 笔模拟订单　{evaluation["documents"]} 份资料　{evaluation["chunks"]} 个片段</p>
<section id="knowledge">
<h2>普通房和特价房能否用同一条规则？</h2>
<div class="pair"><article><b>XY1001　普通房</b><h3>18:00 前可免费取消</h3><p>截至入住前一天北京时间 18 点，可退回剩余已付金额。截止后需人工核对首晚费用。</p></article>
<article><b>XY1002　限时特价房</b><h3>预订后不可退</h3><p>同一家酒店、相同入住日，特价房适用独立条款，自助可退金额为零。</p></article></div>
<h3>前三个片段命中预期条款的比例</h3>
<p>同一组 {n} 道题，使用相同的范围、房型与生效日期。目标标题出现在前三名即算命中。本次编码器为 {fmt(evaluation['embedding'])}，混合检索使用 RRF，常数为 60。</p>
<div class="bars">{bars}</div>
<p>新增的 80 道题按地点与路线模板构造。混合检索遇到地点手册时会保留语义首选并优先展示不同文档。展开下表可以核对每种方法返回的标题。仅凭这套小样本不能判断各方法在其他资料上的优劣。</p>
<details class="block"><summary>检查 {n} 道题的召回结果</summary>
<label><input type="checkbox" id="miss"> 只看发生漏检的题</label>
<div id="recall">{table(["点击题目看前三条", "关键词", vector_label, "混合"], topics)}</div></details>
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
    "\n".join(line.rstrip() for line in template.replace("{{report}}", body).splitlines())+"\n", encoding="utf-8"
)
