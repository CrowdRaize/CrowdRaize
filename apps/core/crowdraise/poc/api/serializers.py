"""DRF serializers and OpenAPI error examples for crowdraise.poc (POC-F03+)."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

ERROR_EXAMPLES: dict[str, dict[str, Any]] = {
    "validation_error": {
        "error": {
            "code": "validation_error",
            "message": "Invalid input.",
            "details": {"fields": {"email": ["Enter a valid email address."]}},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "forbidden_role": {
        "error": {
            "code": "forbidden_role",
            "message": "Your account type can't do this.",
            "details": {},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "not_found": {
        "error": {
            "code": "not_found",
            "message": "Not found.",
            "details": {},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "member_limit_reached": {
        "error": {
            "code": "member_limit_reached",
            "message": "A startup can have at most 10 editors.",
            "details": {"max_editors": 10},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "cannot_remove_owner": {
        "error": {
            "code": "cannot_remove_owner",
            "message": "The startup owner cannot be removed from the team.",
            "details": {},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "context_missing": {
        "error": {
            "code": "context_missing",
            "message": "Finish your pitch first.",
            "details": {},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "generation_in_progress": {
        "error": {
            "code": "generation_in_progress",
            "message": "PoC generation is already in progress.",
            "details": {},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "poc_taken_down": {
        "error": {
            "code": "poc_taken_down",
            "message": "This PoC has been taken down and cannot be regenerated.",
            "details": {},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "poc_spec_invalid": {
        "error": {
            "code": "poc_spec_invalid",
            "message": "We could not build a valid demo from this pitch.",
            "details": {"errors": [{"code": "schema", "path": "", "message": "Invalid spec."}]},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "ai_paused": {
        "error": {
            "code": "ai_paused",
            "message": "AI features are paused because the monthly AI budget is nearly used up.",
            "details": {"until": "2027-01-01T00:00:00Z", "level": "degrade_1"},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "nothing_to_undo": {
        "error": {
            "code": "nothing_to_undo",
            "message": "There is nothing to undo.",
            "details": {},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "stale_base_version": {
        "error": {
            "code": "stale_base_version",
            "message": "A newer version exists. Reload and try again.",
            "details": {"latest_version": 3},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "poc_purged": {
        "error": {
            "code": "poc_purged",
            "message": "This PoC's versions have been purged after expiry.",
            "details": {},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "path_not_allowed": {
        "error": {
            "code": "path_not_allowed",
            "message": "One or more patch operations target paths not allowed for visual edits.",
            "details": {"paths": ["/flows/0/steps/0"]},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "patch_invalid": {
        "error": {
            "code": "patch_invalid",
            "message": "Patch operation could not be applied.",
            "details": {},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "poc_not_editable": {
        "error": {
            "code": "poc_not_editable",
            "message": "This PoC cannot be edited in its current status.",
            "details": {"status": "taken_down"},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "chat_patch_invalid": {
        "error": {
            "code": "chat_patch_invalid",
            "message": "The AI edit produced an invalid PoC spec.",
            "details": {
                "errors": [
                    {"code": "forbidden_path", "path": "/template", "message": "Path /template cannot be modified."}
                ],
                "preview_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
            },
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "chat_request_declined": {
        "error": {
            "code": "chat_request_declined",
            "message": "Cannot: real payment gateways are not supported in demos.",
            "details": {"summary": "Cannot: real payment gateways are not supported in demos."},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "preview_expired": {
        "error": {
            "code": "preview_expired",
            "message": "This edit preview has expired.",
            "details": {},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "preview_not_pending": {
        "error": {
            "code": "preview_not_pending",
            "message": "This edit preview is no longer pending.",
            "details": {},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "poc_quota_exceeded": {
        "error": {
            "code": "poc_quota_exceeded",
            "message": "You have reached your monthly AI edit quota.",
            "details": {"kind": "ai_edit", "limit": 20, "used": 20},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "poc_not_publishable": {
        "error": {
            "code": "poc_not_publishable",
            "message": "This PoC cannot be published in its current state.",
            "details": {"status": "expired"},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "asset_unavailable": {
        "error": {
            "code": "asset_unavailable",
            "message": "A referenced image asset is unavailable.",
            "details": {"file_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20"},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "not_live": {
        "error": {
            "code": "not_live",
            "message": "This PoC is not currently live.",
            "details": {},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "not_expired": {
        "error": {
            "code": "not_expired",
            "message": "This PoC is not expired.",
            "details": {},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "feature_disabled": {
        "error": {
            "code": "feature_disabled",
            "message": "The PoC upgrade tier is currently disabled.",
            "details": {"flag": "UPGRADE_TIER_ENABLED"},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "upgrade_already_active": {
        "error": {
            "code": "upgrade_already_active",
            "message": "This startup already has an active upgrade.",
            "details": {},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "upgrade_quota_exceeded": {
        "error": {
            "code": "upgrade_quota_exceeded",
            "message": "You can request at most 3 upgrades per calendar month.",
            "details": {"limit": 3, "used": 3, "resets_at": "2027-01-01T00:00:00Z"},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "poc_not_upgradable": {
        "error": {
            "code": "poc_not_upgradable",
            "message": "This PoC cannot be upgraded in its current state.",
            "details": {},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "already_renewed": {
        "error": {
            "code": "already_renewed",
            "message": "This upgrade has already been renewed once.",
            "details": {},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "illegal_transition": {
        "error": {
            "code": "illegal_transition",
            "message": "Cannot decide an upgrade in its current status.",
            "details": {},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "poc_check_failed": {
        "error": {
            "code": "poc_check_failed",
            "message": "Fix hard check failures before publishing this PoC.",
            "details": {
                "hard": [
                    {
                        "check_id": 1,
                        "name": "Reachability",
                        "severity": "hard",
                        "path": "/pages/2",
                        "message": "Page is unreachable.",
                    }
                ]
            },
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    "soft_failures_unacknowledged": {
        "error": {
            "code": "soft_failures_unacknowledged",
            "message": "Acknowledge soft check warnings before publishing this PoC.",
            "details": {
                "soft": [
                    {
                        "check_id": 8,
                        "name": "Contrast",
                        "severity": "soft",
                        "path": "/branding/colors/text",
                        "message": "Contrast ratio is below 4.5:1.",
                    }
                ]
            },
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
}


class StartupMemberSerializer(serializers.Serializer[dict[str, Any]]):
    user_id = serializers.UUIDField()
    full_name = serializers.CharField()
    role = serializers.ChoiceField(choices=["owner", "editor"])
    joined_at = serializers.DateTimeField()
    email = serializers.EmailField(required=False)


class StartupMemberListResponseSerializer(serializers.Serializer[dict[str, Any]]):
    results = StartupMemberSerializer(many=True)


class StartupMemberInviteRequestSerializer(serializers.Serializer[dict[str, Any]]):
    email = serializers.EmailField(max_length=254)


class StartupMemberInviteResponseSerializer(serializers.Serializer[dict[str, Any]]):
    message = serializers.CharField()


class PocGenerateJobResponseSerializer(serializers.Serializer[dict[str, Any]]):
    job_id = serializers.UUIDField()


class PocSiteDetailSerializer(serializers.Serializer[dict[str, Any]]):
    poc_id = serializers.CharField()
    status = serializers.ChoiceField(choices=["generating", "draft", "live", "unpublished", "taken_down", "expired"])
    template = serializers.CharField()
    tier = serializers.ChoiceField(choices=["default", "upgrade"])
    public_url = serializers.URLField(required=False)
    live_version = serializers.IntegerField(allow_null=True)
    latest_version = serializers.IntegerField(allow_null=True)
    version_count = serializers.IntegerField()
    expires_at = serializers.DateTimeField(allow_null=True)
    last_edited_at = serializers.DateTimeField(allow_null=True)
    published_at = serializers.DateTimeField(allow_null=True)
    generation_job_id = serializers.UUIDField(allow_null=True)
    last_generation_error = serializers.JSONField(allow_null=True)
    check_summary = serializers.JSONField(allow_null=True)
    usage = serializers.JSONField(allow_null=True)
    snapshot_pending = serializers.BooleanField()
    ai_generated = serializers.BooleanField()
    takedown_reason = serializers.CharField(required=False, allow_null=True)


class StartupPocResponseSerializer(serializers.Serializer[dict[str, Any]]):
    poc = PocSiteDetailSerializer(allow_null=True)


class PocVersionSummarySerializer(serializers.Serializer[dict[str, Any]]):
    version = serializers.IntegerField()
    parent_version = serializers.IntegerField(allow_null=True)
    edit_source = serializers.ChoiceField(
        choices=["ai_generate", "cache_hit", "visual", "chat_patch", "undo", "rollback", "upgrade"]
    )
    ai_generated = serializers.BooleanField()
    created_by_name = serializers.CharField(allow_null=True)
    created_at = serializers.DateTimeField()
    check_status = serializers.ChoiceField(
        choices=["pass", "soft_fail", "hard_fail"],
        allow_null=True,
    )
    is_live = serializers.BooleanField()


class PocVersionDetailSerializer(PocVersionSummarySerializer):
    ai_model = serializers.CharField()
    ai_prompt_version = serializers.CharField()
    spec = serializers.JSONField()
    patch = serializers.JSONField(allow_null=True)
    check_report = serializers.JSONField(allow_null=True)


class PocUndoRequestSerializer(serializers.Serializer[dict[str, Any]]):
    base_version = serializers.IntegerField(required=False, min_value=1)


class PocPreviewLinkRequestSerializer(serializers.Serializer[dict[str, Any]]):
    version = serializers.IntegerField(required=False, min_value=1)
    preview_id = serializers.UUIDField(required=False)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        has_version = "version" in attrs
        has_preview = "preview_id" in attrs
        if has_version == has_preview:
            raise serializers.ValidationError("Provide exactly one of 'version' or 'preview_id'.")
        return attrs


class PocPreviewLinkResponseSerializer(serializers.Serializer[dict[str, Any]]):
    url = serializers.URLField()
    expires_at = serializers.DateTimeField()


class PocVisualEditRequestSerializer(serializers.Serializer[dict[str, Any]]):
    base_version = serializers.IntegerField(min_value=1)
    patch = serializers.ListField(child=serializers.DictField(), min_length=1, max_length=200)


class PocChatEditRequestSerializer(serializers.Serializer[dict[str, Any]]):
    instruction = serializers.CharField(allow_blank=True, max_length=2000)
    base_version = serializers.IntegerField(min_value=1)


class PocChatEditPreviewResponseSerializer(serializers.Serializer[dict[str, Any]]):
    preview_id = serializers.UUIDField()
    patch = serializers.ListField(child=serializers.DictField())
    diff = serializers.ListField(child=serializers.DictField())
    summary = serializers.CharField()
    preview_url = serializers.URLField()
    expires_at = serializers.DateTimeField()
    base_version = serializers.IntegerField()
    check_report = serializers.JSONField(allow_null=True)


class PocChatEditSummarySerializer(serializers.Serializer[dict[str, Any]]):
    id = serializers.UUIDField()
    instruction = serializers.CharField()
    summary = serializers.CharField()
    expires_at = serializers.DateTimeField()
    status = serializers.ChoiceField(choices=["previewed", "accepted", "rejected", "invalid", "expired"])


class PocChatEditRejectResponseSerializer(serializers.Serializer[dict[str, Any]]):
    status = serializers.ChoiceField(choices=["rejected"])


class PocPublishRequestSerializer(serializers.Serializer[dict[str, Any]]):
    acknowledge_soft_failures = serializers.BooleanField(required=False, default=False)


class PocPublishResponseSerializer(serializers.Serializer[dict[str, Any]]):
    poc_id = serializers.CharField()
    status = serializers.ChoiceField(choices=["live"])
    live_version = serializers.IntegerField()
    public_url = serializers.URLField()
    published_at = serializers.DateTimeField()


class PocUnpublishResponseSerializer(serializers.Serializer[dict[str, Any]]):
    status = serializers.ChoiceField(choices=["unpublished"])


class PocUpgradeRequestSerializer(serializers.Serializer[dict[str, Any]]):
    base_version = serializers.IntegerField(required=False, min_value=1)


class PocUpgradeCreatedSerializer(serializers.Serializer[dict[str, Any]]):
    id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=["requested", "approved"])
    gate = serializers.ChoiceField(choices=["credit", "admin_approval"])


class PocUpgradeDetailSerializer(serializers.Serializer[dict[str, Any]]):
    id = serializers.UUIDField(required=False)
    status = serializers.CharField(required=False)
    gate = serializers.CharField(required=False)
    base_version = serializers.IntegerField(required=False)
    expires_at = serializers.DateTimeField(required=False, allow_null=True)
    renewed = serializers.BooleanField(required=False)
    decision_reason = serializers.CharField(required=False)
    failure = serializers.JSONField(required=False, allow_null=True)
    custom_url = serializers.URLField(required=False, allow_null=True)
    upgrade = serializers.JSONField(required=False, allow_null=True)


class PocUpgradeCancelResponseSerializer(serializers.Serializer[dict[str, Any]]):
    status = serializers.ChoiceField(choices=["expired"])


class PocCheckRequestSerializer(serializers.Serializer[dict[str, Any]]):
    version = serializers.IntegerField(required=False, min_value=1)
    include_fit = serializers.BooleanField(required=False, default=False)


class PocCheckResponseSerializer(serializers.Serializer[dict[str, Any]]):
    version = serializers.IntegerField()
    status = serializers.ChoiceField(choices=["pass", "soft_fail", "hard_fail"])
    fix_before_publishing = serializers.ListField(child=serializers.DictField())
    report = serializers.JSONField()
