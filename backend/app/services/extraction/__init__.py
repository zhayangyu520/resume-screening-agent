"""简历结构化抽取包：解析结果到 ResumeParsed，并绑定原文证据。"""

from .resume_extractor import (
    ResumeExtractionResult,
    detect_prompt_injection,
    extract_resume,
    extract_resume_detailed,
)
from .resume_validator import ResumeValidationError, validate_resume_parsed

__all__ = [
    "ResumeExtractionResult",
    "ResumeValidationError",
    "detect_prompt_injection",
    "extract_resume",
    "extract_resume_detailed",
    "validate_resume_parsed",
]
