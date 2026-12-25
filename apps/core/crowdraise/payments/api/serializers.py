from rest_framework import serializers

OUTCOMES = ("processing", "success", "failure", "ach_return")


class SimulateSerializer(serializers.Serializer[dict[str, str]]):
    outcome = serializers.ChoiceField(choices=OUTCOMES)


class SimulateResultSerializer(serializers.Serializer[dict[str, str]]):
    payment_request_id = serializers.CharField()
    status = serializers.CharField()


class WebhookResultSerializer(serializers.Serializer[dict[str, str]]):
    status = serializers.ChoiceField(choices=["processed", "duplicate"])
    result = serializers.CharField(required=False, help_text="Outcome of the handler, e.g. applied or mismatch.")
