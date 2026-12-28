"""Webhooks: other systems call US. Trust comes from the signature, not an API key."""
import logging
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request, Response, status
from pydantic import ValidationError

from mje_patterns.dependencies import EventsDep, NowDep, SettingsDep
from mje_patterns.webhooks import (
    ExportReadyEvent,
    WebhookVerificationError,
    handle_export_ready,
    verify,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/exports", status_code=status.HTTP_202_ACCEPTED)
async def export_ready(request: Request, background_tasks: BackgroundTasks, response: Response,
                       settings: SettingsDep, events: EventsDep, now: NowDep,
                       x_timestamp: Annotated[str | None, Header()] = None,
                       x_signature: Annotated[str | None, Header()] = None) -> dict[str, str]:
    body = await request.body()  # The EXACT bytes the sender signed
    try:
        verify(settings.webhook_secret.get_secret_value(), x_timestamp, x_signature, body, now)
    except WebhookVerificationError as e:
        logger.warning("Rejected webhook: %s", e)
        raise HTTPException(status_code=401, detail="Invalid webhook signature") from None

    try:
        event = ExportReadyEvent.model_validate_json(body)
    except ValidationError:
        raise HTTPException(status_code=422, detail="Invalid event body") from None

    # One atomic step: the database decides who is first, even across replicas
    if not events.try_claim(event.event_id):
        response.status_code = status.HTTP_200_OK
        return {"status": "duplicate"}

    background_tasks.add_task(handle_export_ready, event, events)
    return {"status": "accepted"}
