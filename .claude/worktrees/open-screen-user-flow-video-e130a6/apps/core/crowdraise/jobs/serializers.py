from rest_framework import serializers

from crowdraise.jobs.models import Job


class JobSerializer(serializers.ModelSerializer[Job]):
    class Meta:
        model = Job
        fields = (
            "id",
            "kind",
            "status",
            "progress_pct",
            "result",
            "error",
            "target_type",
            "target_id",
            "created_at",
            "started_at",
            "finished_at",
        )
        read_only_fields = fields
