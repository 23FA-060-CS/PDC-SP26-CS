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


# ---------------------------------------------------------------------------
# Strict validators for member records (Add / Edit Member).
# The lenient normalize_* helpers above are kept for modules that still use them.
# ---------------------------------------------------------------------------
import re

from django.core.validators import RegexValidator

# [0-9] and \Z, not \d and $: \d also matches Urdu/Arabic-Indic and full-width digits, and $ allows a
# trailing newline. Only plain ASCII digits are valid in CNIC and phone numbers.
CNIC_RE = re.compile(r"^[0-9]{5}-[0-9]{7}-[0-9]\Z")
PK_MOBILE_RE = re.compile(r"^03[0-9]{9}\Z")
PERSON_NAME_RE = re.compile(r"^[^\W\d_]+(?:[ '\-][^\W\d_]+)*$")

CNIC_EXAMPLE = "42101-1234567-1"
MOBILE_EXAMPLE = "03001234567"

cnic_format_validator = RegexValidator(
    CNIC_RE, f"CNIC must be 13 digits in the format XXXXX-XXXXXXX-X (e.g. {CNIC_EXAMPLE}).", code="invalid_cnic")
pk_mobile_validator = RegexValidator(
    PK_MOBILE_RE, f"Enter an 11-digit Pakistani mobile number starting with 03 (e.g. {MOBILE_EXAMPLE}).",
    code="invalid_mobile")
person_name_validator = RegexValidator(
    PERSON_NAME_RE, "Name may contain only letters, spaces, hyphens (-) and apostrophes (').", code="invalid_name")


def clean_cnic_strict(value):
    """Accepts 13 digits typed plainly (4210112345671) or already formatted
    (42101-1234567-1). Returns the formatted value, or "" when blank."""
    value = (value or "").strip()
    if not value:
        return ""
    if re.search(r"[^0-9-]", value):
        raise ValidationError("CNIC may contain digits only - no letters, spaces or symbols "
                              f"(e.g. {CNIC_EXAMPLE} or 4210112345671).", code="invalid_cnic")
    digits = value.replace("-", "")
    if len(digits) != 13:
        raise ValidationError(f"CNIC must contain exactly 13 digits (you entered {len(digits)}).", code="invalid_cnic")
    if "-" in value and not CNIC_RE.match(value):
        raise ValidationError(f"Dashes are in the wrong place. Use XXXXX-XXXXXXX-X (e.g. {CNIC_EXAMPLE}) "
                              "or type the 13 digits without dashes.", code="invalid_cnic")
    return f"{digits[:5]}-{digits[5:12]}-{digits[12]}"


def clean_pk_mobile(value, required=False):
    """Pakistani mobile number: exactly 11 digits, 03XXXXXXXXX. No spaces, dashes or +92."""
    value = (value or "").strip()
    if not value:
        if required:
            raise ValidationError("This field is required.", code="required")
        return ""
    if not re.fullmatch(r"[0-9]+", value):
        raise ValidationError(f"Use digits only - no spaces, dashes, letters or +92 (e.g. {MOBILE_EXAMPLE}).",
                              code="invalid_mobile")
    if len(value) != 11:
        raise ValidationError(f"Mobile number must be exactly 11 digits (you entered {len(value)}).",
                              code="invalid_mobile")
    if not value.startswith("03"):
        raise ValidationError(f"Mobile number must start with 03 (e.g. {MOBILE_EXAMPLE}).", code="invalid_mobile")
    return value


def clean_person_name(value, required=True):
    """Letters (any script), single spaces, hyphens and apostrophes. Extra spaces are collapsed."""
    value = " ".join((value or "").split())
    if not value:
        if required:
            raise ValidationError("This field is required.", code="required")
        return ""
    if any(ch.isdigit() for ch in value):
        raise ValidationError("Name cannot contain numbers.", code="invalid_name")
    if not PERSON_NAME_RE.match(value):
        raise ValidationError("Name may contain only letters, spaces, hyphens (-) and apostrophes ('), "
                              "and must start and end with a letter.", code="invalid_name")
    if sum(ch.isalpha() for ch in value) < 2:
        raise ValidationError("Name must contain at least 2 letters.", code="invalid_name")
    return value
