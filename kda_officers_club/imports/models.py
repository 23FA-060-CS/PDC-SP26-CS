from django.conf import settings
from django.db import models


class ImportBatch(models.Model):
    UPLOADED, VALIDATED, IMPORTED, CANCELLED = "UPLOADED", "VALIDATED", "IMPORTED", "CANCELLED"
    STATUS_CHOICES = [(UPLOADED, "Uploaded - mapping required"), (VALIDATED, "Validated - awaiting approval"),
                      (IMPORTED, "Imported"), (CANCELLED, "Cancelled")]

    file = models.FileField(upload_to="protected/imports/")
    original_name = models.CharField(max_length=255)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=UPLOADED)
    headers = models.JSONField(default=list)
    column_mapping = models.JSONField(default=dict, blank=True)
    total_rows = models.PositiveIntegerField(default=0)
    valid_rows = models.PositiveIntegerField(default=0)
    invalid_rows = models.PositiveIntegerField(default=0)
    duplicate_rows = models.PositiveIntegerField(default=0)
    imported_rows = models.PositiveIntegerField(default=0)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    uploaded_at = models.DateTimeField(auto_now_add=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-uploaded_at"]
        verbose_name_plural = "import batches"

    def __str__(self):
        return f"Import #{self.pk} {self.original_name}"


class ImportRow(models.Model):
    VALID, INVALID, DUPLICATE, IMPORTED, SKIPPED = "VALID", "INVALID", "DUPLICATE", "IMPORTED", "SKIPPED"
    STATUS_CHOICES = [(s, s.title()) for s in (VALID, INVALID, DUPLICATE, IMPORTED, SKIPPED)]

    batch = models.ForeignKey(ImportBatch, on_delete=models.CASCADE, related_name="rows")
    row_number = models.PositiveIntegerField()
    raw = models.JSONField(default=dict)
    data = models.JSONField(default=dict)
    errors = models.JSONField(default=list)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=VALID)
    include = models.BooleanField(default=True)
    member = models.ForeignKey("members.Member", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["row_number"]
