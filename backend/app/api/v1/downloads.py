"""文件下载响应构造：统一 Content-Disposition、文件名和下载安全响应头。"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import Response

from app.models.resume import StoredFile


def attachment_response(stored_file: StoredFile, content: bytes) -> Response:
    """构造附件下载响应；不把 MinIO object_key 暴露到响应头或正文。"""

    original_name = (stored_file.original_name or "resume-file").replace("\r", "").replace("\n", "")
    ascii_name = "".join(
        char if char.isascii() and char.isprintable() and char not in {'"', "\\"}
        else "_"
        for char in original_name
    ).strip(" ._") or "resume-file"
    encoded_name = quote(original_name, safe="")
    return Response(
        content=content,
        media_type=stored_file.mime_type or "application/octet-stream",
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{encoded_name}"
            ),
            "Content-Length": str(len(content)),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )
