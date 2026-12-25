"""Test-only models exercising BaseModel, VersionedModel and the money helpers."""

from typing import ClassVar

from django.db import models

from crowdraise.platform import money
from crowdraise.platform.fields import EncryptedJSONField, EncryptedTextField
from crowdraise.platform.models import BaseModel, VersionedModel


class Note(BaseModel):
    text = models.CharField(max_length=100, blank=True)

    class Meta(BaseModel.Meta):
        app_label = "platform_testapp"


class Widget(VersionedModel):
    name = models.CharField(max_length=100)
    quantity = models.IntegerField(default=0)

    class Meta(VersionedModel.Meta):
        app_label = "platform_testapp"


class Payment(BaseModel):
    amount_minor = models.BigIntegerField()
    currency = models.CharField(max_length=3)
    fee_minor = models.BigIntegerField(default=0)
    fee_currency = models.CharField(max_length=3, default="USD")

    class Meta(BaseModel.Meta):
        app_label = "platform_testapp"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            *money.check_constraints(),
            *money.check_constraints("fee_"),
        ]


class Secret(BaseModel):
    ssn = EncryptedTextField(null=True)
    other = EncryptedTextField(null=True)
    data = EncryptedJSONField(null=True)

    class Meta(BaseModel.Meta):
        app_label = "platform_testapp"
