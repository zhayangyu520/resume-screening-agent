"""文件下载响应构造：统一 Content-Disposition、文件名和下载安全响应头。

职责：文件下载响应构造：统一 Content-Disposition 和安全响应头。
上游调用方：files/candidates/task 下载路由。
下游依赖：StoredFile、FastAPI Response、urllib.parse.quote。
"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import Response

from app.models.resume import StoredFile


def attachment_response(stored_file: StoredFile, content: bytes) -> Response:
    """构造附件下载响应；不把 MinIO object_key 暴露到响应头或正文。

    参数：
    - stored_file（StoredFile）：stored_file 参数。
    - content（bytes）：content 参数。
    返回：
    - Response。
    【被谁调用】：
    api/v1/routes/candidates.py:download_candidate_source_file, api/v1/routes/files.py:download_file
    【调用了谁】：replace, quote, Response, strip, join, str, len, isascii, isprintable
    """

    # 去除文件名中的 CR/LF 防止响应头注入；ASCII 文件名回退，同时编码 UTF-8 原名供浏览器展示。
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
