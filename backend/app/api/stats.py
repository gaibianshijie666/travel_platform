from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import ValidationError

from app.api.deps import require_permission
from app.core.common import BusinessError, today
from app.engines.nl2sql.engine import Plan, overview
from app.models import User

router = APIRouter(prefix="/stats", tags=["经营看板"])


@router.get("/overview")
def dashboard(
    start: date | None = None,
    end: date | None = None,
    city: str = Query("", max_length=32),
    hotel_id: int | None = None,
    metric: str = "orders",
    comparison: Literal["", "同比", "环比"] = "",
    group: Literal["day", "month", "city", "hotel", "none"] = "day",
    user: User = Depends(require_permission("reports:read")),
) -> dict:
    try:
        plan = Plan(
            start=start or today().replace(day=1),
            end=end or today(),
            metric=metric,
            comparison=comparison,
            group=group,
            city=city,
            hotel_id=hotel_id,
        )
    except ValidationError as exc:
        raise BusinessError("请检查指标和时间范围。按日统计最多 200 天。") from exc
    return overview(user, plan)


@router.get("/export")
def export(data: dict = Depends(dashboard), user: User = Depends(require_permission("reports:read"))):
    from io import BytesIO

    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    from app.core.db import transaction
    from app.models import AuditLog

    book = Workbook()
    overview_sheet = book.active
    overview_sheet.title = "经营概览"
    report = data["analysis"]
    plan = report["plan"]
    overview_sheet.append(["指标", "数值", "单位", "统计口径"])
    for item in data["metrics"].values():
        overview_sheet.append(
            [item["name"], None if item["no_sample"] else item["value"], item["unit"], item["definition"]]
        )
    detail = book.create_sheet("分组明细")
    detail.append([report["group_label"], report["metric"]["name"], "单位", "基期", "变化"])
    for row in report["rows"]:
        detail.append(
            [row["label"], row["value"], report["metric"]["unit"], row.get("baseline"), row.get("change")]
        )
    context = book.create_sheet("查询条件")
    context.append(["条件", "内容"])
    context.append(["授权范围", report["scope"]])
    context.append(["期间", f"{plan['start']} 至 {plan['end']}"])
    context.append(["指标", report["metric"]["definition"]])
    context.append(["合计", report["total"] if not report["no_sample"] else "无样本"])
    if report["comparison"]:
        base = report["comparison"]
        context.append([plan["comparison"], f"{base['start']} 至 {base['end']}"])
        context.append(["基期合计", base["total"]])
        context.append(["变化", base["change"]])
    for ws in book:
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for i, width in enumerate(
            ([22, 74] if ws == context else [30, 20, 12, 70 if ws == overview_sheet else 20, 26]), 1
        ):
            ws.column_dimensions[get_column_letter(i)].width = width
        for row in ws:
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
                cell.alignment = Alignment(vertical="center", wrap_text=True)
                if cell.row == 1:
                    cell.font = Font(color="FFFFFF", bold=True)
                    cell.fill = PatternFill("solid", fgColor="08685F")
            ws.row_dimensions[row[0].row].height = 34
    output = BytesIO()
    book.save(output)
    with transaction() as db:
        db.add(AuditLog(user_id=user.id, action="report.export", detail={"plan": plan}))
    return Response(
        content=output.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="travel-{plan["start"]}.xlsx"',
            "Cache-Control": "no-store",
        },
    )
