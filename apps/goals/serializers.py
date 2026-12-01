from rest_framework import serializers

from .models import Goal


class GoalSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)

    class Meta:
        model = Goal
        fields = ("id", "name", "type", "target", "manual_amount", "deadline", "budget")

    def validate(self, attrs):
        def value(key, default=None):
            return attrs.get(key, getattr(self.instance, key, default))

        goal_type = value("type")
        deadline = value("deadline")
        errors = {}
        if goal_type == Goal.Type.DIVIDENDS and value("manual_amount", 0):
            errors["manual_amount"] = "O progresso deste tipo de meta é calculado automaticamente."
        if goal_type == Goal.Type.DIVIDENDS and deadline is not None:
            errors["deadline"] = "A meta de dividendos é mensal."
        if value("budget") is not None and (not deadline or goal_type == Goal.Type.DIVIDENDS):
            errors["budget"] = "Informe o orçamento em uma meta de acumulação com prazo."
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class GoalCreateSerializer(GoalSerializer):
    id = serializers.UUIDField(source="public_id", required=False)
