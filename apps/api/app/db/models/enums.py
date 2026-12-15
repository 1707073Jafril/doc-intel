from enum import StrEnum


class FileKind(StrEnum):
    PDF = "pdf"
    IMAGE = "image"
    SPREADSHEET = "spreadsheet"


class DocumentStatus(StrEnum):
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    NEEDS_REVIEW = "needs_review"
    FAILED = "failed"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class PageMethod(StrEnum):
    DIGITAL = "digital"
    OCR = "ocr"
    SPREADSHEET = "spreadsheet"


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"
