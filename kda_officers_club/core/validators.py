import os

from django.conf import settings
from django.core.exceptions import ValidationError

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
DOCUMENT_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".doc", ".docx", ".xls", ".xlsx"}


def validate_image_file(f):
    ext = os.path.splitext(f.name)[1].lower()
    if ext not in IMAGE_EXTENSIONS:
        raise ValidationError("Only JPG, PNG or WEBP images are allowed.")
    if f.size and f.size > settings.MAX_IMAGE_UPLOAD_MB * 1024 * 1024:
        raise ValidationError(f"Image must be smaller than {settings.MAX_IMAGE_UPLOAD_MB} MB.")
    # Verify the content really is an image (not a renamed script)
    if hasattr(f, "open") and not getattr(f, "_committed", False):
        from PIL import Image
        try:
            pos = f.tell() if hasattr(f, "tell") else 0
            img = Image.open(f)
            img.verify()
            f.seek(pos)
        except Exception:
            raise ValidationError("The uploaded file is not a valid image.")


def validate_document_file(f):
    ext = os.path.splitext(f.name)[1].lower()
    if ext not in DOCUMENT_EXTENSIONS:
        raise ValidationError("Allowed document types: PDF, JPG, PNG, DOC, DOCX, XLS, XLSX.")
    if f.size and f.size > settings.MAX_DOCUMENT_UPLOAD_MB * 1024 * 1024:
        raise ValidationError(f"Document must be smaller than {settings.MAX_DOCUMENT_UPLOAD_MB} MB.")
    if ext == ".pdf" and hasattr(f, "read") and not getattr(f, "_committed", False):
        pos = f.tell()
        head = f.read(5)
        f.seek(pos)
        if head != b"%PDF-":
            raise ValidationError("The uploaded file is not a valid PDF.")


def normalize_cnic(value):
    digits = "".join(ch for ch in (value or "") if ch.isdigit())
    if not digits:
        return ""
    if len(digits) != 13:
        raise ValidationError("CNIC must contain 13 digits (format 12345-1234567-1).")
    return f"{digits[:5]}-{digits[5:12]}-{digits[12]}"


def normalize_phone(value):
    value = (value or "").strip()
    if not value:
        return ""
    cleaned = "".join(ch for ch in value if ch.isdigit() or ch == "+")
    digits = cleaned.replace("+", "")
    if len(digits) < 7 or len(digits) > 15:
        raise ValidationError("Enter a valid phone number (7-15 digits).")
    return cleaned
