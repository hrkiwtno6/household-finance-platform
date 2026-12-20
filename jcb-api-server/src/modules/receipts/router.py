

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from src.infrastructure.postgres import postgres_connection
from src.infrastructure.receipt_image_store import (
    GcsReceiptImageStore,
    ReceiptImageStoreError,
)
from src.modules.receipts.correction_service import (
    UNKNOWN_CATEGORY,
    ReceiptCorrectionService,
    ReceiptNotFoundError,
    UnknownCategoryError,
)
from src.modules.receipts.intake_service import (
    ReceiptIntakeService,
    ReceiptReadingFailed,
)
from src.modules.receipts.reader import GeminiReceiptReader
from src.modules.receipts.schemas import (
    ReceiptCorrectionRequest,
    ReceiptCorrectionResult,
    ReceiptReading,
    ReceiptRegistrationResult,
)
from src.modules.receipts.service import (
    EMPTY_RECEIPT_IMAGE,
    UNSUPPORTED_RECEIPT_IMAGE,
    EmptyReceiptImageError,
    UnsupportedReceiptImageError,
)
from src.presentation.server_errors import server_error

from src.security.dependencies import build_group_access_context
from src.security.models import AccessContext
from src.security.request_text import StorableTextRoute

router = APIRouter(route_class=StorableTextRoute, prefix="/receipts", tags=["receipts"])


IMAGE_STORE_UNAVAILABLE = "レシートの画像の置き場を使えない"


MAX_BYTES = 12 * 1024 * 1024


def _image_store() -> GcsReceiptImageStore | ReceiptImageStoreError:


    try:
        return GcsReceiptImageStore()
    except ReceiptImageStoreError as exc:
        return exc


@router.post("", response_model=ReceiptReading, status_code=201)
async def upload_receipt(
    file: Annotated[UploadFile, File()],
    access: AccessContext = Depends(build_group_access_context),
) -> ReceiptReading:


    content = await file.read()
    if len(content) > MAX_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"画像が大きすぎる（上限 {MAX_BYTES // (1024 * 1024)}MB）",
        )
    images = _image_store()
    if isinstance(images, ReceiptImageStoreError):

        raise server_error(images, operation="receipts.upload_receipt", status_code=503, detail=IMAGE_STORE_UNAVAILABLE) from None

    def intake() -> dict:
        with postgres_connection() as connection:
            return ReceiptIntakeService(connection, images, GeminiReceiptReader()).intake(
                group_id=access.group_id,
                owner_user_id=access.user_id,
                content=content,
                content_type=file.content_type or "",
            )

    try:


        reading = await run_in_threadpool(intake)
    except EmptyReceiptImageError:

        failure = HTTPException(status_code=415, detail=EMPTY_RECEIPT_IMAGE)
    except UnsupportedReceiptImageError:
        failure = HTTPException(status_code=415, detail=UNSUPPORTED_RECEIPT_IMAGE)
    except ReceiptImageStoreError as exc:
        failure = server_error(exc, operation="receipts.upload_receipt", status_code=503, detail=IMAGE_STORE_UNAVAILABLE)
    except ReceiptReadingFailed as exc:

        failure = server_error(
            exc, operation="receipts.upload_receipt", status_code=502,
            detail={"message": "レシートを読み取れなかった", "receipt_id": exc.receipt_id},
        )
    else:
        return ReceiptReading(**reading)
    raise failure from None


@router.post("/{receipt_id}/reread", response_model=ReceiptReading)
def reread_receipt(
    receipt_id: str,
    access: AccessContext = Depends(build_group_access_context),
) -> ReceiptReading:
    images = _image_store()
    if isinstance(images, ReceiptImageStoreError):
        raise server_error(images, operation="receipts.reread_receipt", status_code=503, detail=IMAGE_STORE_UNAVAILABLE) from None
    with postgres_connection() as connection:
        try:
            reading = ReceiptIntakeService(connection, images, GeminiReceiptReader()).reread(
                receipt_id=receipt_id, group_id=access.group_id)
        except ReceiptNotFoundError:
            failure = HTTPException(status_code=404, detail="レシートが無い")
        except ReceiptReadingFailed as exc:
            failure = server_error(
                exc, operation="receipts.reread_receipt", status_code=502,
                detail={"message": "レシートを読み取れなかった", "receipt_id": exc.receipt_id},
            )
        else:
            return ReceiptReading(**reading)

        raise failure from None


@router.patch("/{receipt_id}/line-items", response_model=ReceiptCorrectionResult)
def correct_line_items(
    receipt_id: str,
    request: ReceiptCorrectionRequest,
    access: AccessContext = Depends(build_group_access_context),
) -> ReceiptCorrectionResult:
    with postgres_connection() as connection:
        try:
            changed = ReceiptCorrectionService(connection).correct(
                receipt_id=receipt_id,
                group_id=access.group_id,
                actor_user_id=access.user_id,
                corrections=[item.model_dump(exclude_unset=True)
                             for item in request.corrections],
            )
        except ReceiptNotFoundError:
            failure = HTTPException(status_code=404, detail="レシートが無い")
        except UnknownCategoryError:
            failure = HTTPException(status_code=422, detail=UNKNOWN_CATEGORY)
        else:
            return ReceiptCorrectionResult(receipt_id=receipt_id, changed=changed)
        raise failure from None


@router.post("/{receipt_id}/register", response_model=ReceiptRegistrationResult)
def register_receipt(
    receipt_id: str,
    access: AccessContext = Depends(build_group_access_context),
) -> ReceiptRegistrationResult:


    with postgres_connection() as connection:
        try:
            confirmed = ReceiptCorrectionService(connection).register(
                receipt_id=receipt_id, group_id=access.group_id, actor_user_id=access.user_id)
        except ReceiptNotFoundError:
            failure = HTTPException(status_code=404, detail="レシートが無い")
        else:
            return ReceiptRegistrationResult(receipt_id=receipt_id, confirmed=confirmed)
        raise failure from None
