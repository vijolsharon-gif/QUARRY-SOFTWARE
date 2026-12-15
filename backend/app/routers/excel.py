"""Excel Integration endpoints: live workbook status, sync, download, templates, and bulk import."""
from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import Response

from ..deps import Ctx, require
from ..services import excel_store

router = APIRouter(prefix="/excel", tags=["excel"])


@router.get("/status")
def excel_status(ctx: Ctx = Depends(require("excel.manage", "report.view", "billing.read"))):
    return excel_store.get_status(ctx.db, ctx.tenant_id, ctx.site_id)


@router.post("/sync")
def excel_sync(ctx: Ctx = Depends(require("excel.manage", "report.view"))):
    return excel_store.sync_site_workbook(ctx.db, ctx.tenant_id, ctx.site_id)


@router.get("/workbook")
def download_workbook(ctx: Ctx = Depends(require("excel.manage", "report.view", "billing.read"))):
    data, filename = excel_store.workbook_bytes(ctx.db, ctx.tenant_id, ctx.site_id)
    return Response(
        data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/template/{kind}")
def download_template(kind: str, ctx: Ctx = Depends(require("excel.manage", "master.write", "billing.write"))):
    data = excel_store.template_bytes(kind)
    return Response(
        data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="template-{kind}.xlsx"'},
    )


@router.post("/import/{kind}")
async def import_from_excel(kind: str, file: UploadFile = File(...),
                            ctx: Ctx = Depends(require("excel.manage"))):
    content = await file.read()
    return excel_store.import_excel(ctx, kind, content)
