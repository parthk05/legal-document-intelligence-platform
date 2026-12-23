"""Where things live in storage: `{tenant}/{matter}/{document}/...` (D-012).

Keys use only ids, never the uploaded file name, which is user-controlled. The original
name is kept in the `documents` table. The tenant comes first, so one firm's data sits
under one prefix and can be listed, deleted or given its own encryption key (Phase 4).
"""

import re
import uuid

_EXTENSION = re.compile(r"\.[a-z0-9]{1,8}")


def matter_prefix(tenant_id: uuid.UUID, matter_id: uuid.UUID) -> str:
    return f"{tenant_id}/{matter_id}/"


def document_prefix(tenant_id: uuid.UUID, matter_id: uuid.UUID, document_id: uuid.UUID) -> str:
    return f"{matter_prefix(tenant_id, matter_id)}{document_id}/"


def original_key(
    tenant_id: uuid.UUID, matter_id: uuid.UUID, document_id: uuid.UUID, extension: str
) -> str:
    """`extension` like '.pdf'. Anything that is not a short lowercase extension is refused."""
    if not _EXTENSION.fullmatch(extension):
        raise ValueError(f"invalid extension: {extension!r}")
    return f"{document_prefix(tenant_id, matter_id, document_id)}original{extension}"


def page_image_key(
    tenant_id: uuid.UUID,
    matter_id: uuid.UUID,
    document_id: uuid.UUID,
    page_no: int,
    *,
    preview: bool = False,
) -> str:
    """The 300 DPI image used for OCR, or the small preview shown in the browser."""
    suffix = ".preview.png" if preview else ".png"
    return f"{document_prefix(tenant_id, matter_id, document_id)}pages/{page_no}{suffix}"
