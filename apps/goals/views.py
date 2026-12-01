from calendar import monthrange
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import extend_schema
from rest_framework import generics, serializers, status
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from apps.dashboard.metrics import transaction_metrics
from apps.investments.models import Investment

from .investment_plan import make_plan
from .models import Goal, GoalPlanSnapshot
from .serializers import GoalCreateSerializer, GoalSerializer


class GoalMixin:
    queryset = Goal.objects.none()
    serializer_class = GoalSerializer

    def get_queryset(self):
        return Goal.objects.filter(user=self.request.user)


@method_decorator(never_cache, name="dispatch")
class GoalListCreateView(GoalMixin, generics.ListCreateAPIView):
    pagination_class = None

    @extend_schema(
        request=GoalCreateSerializer,
        responses={200: GoalSerializer, 201: GoalSerializer},
    )
    def post(self, request, *args, **kwargs):
        serializer = GoalCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        fields = dict(serializer.validated_data)
        public_id = fields.pop("public_id", None)
        if public_id is None:
            goal = self.get_queryset().create(user=request.user, **fields)
            created = True
        else:
            goal, created = self.get_queryset().get_or_create(
                user=request.user, public_id=public_id, defaults=fields
            )
        return Response(
            self.get_serializer(goal).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


@method_decorator(never_cache, name="dispatch")
class GoalDetailView(GoalMixin, generics.RetrieveUpdateDestroyAPIView):
    lookup_field = "public_id"
    lookup_url_kwarg = "goal_id"


class GoalPlanThrottle(UserRateThrottle):
    scope = "goal_plan"
    rate = "10/minute"


class GoalPlanInputSerializer(serializers.Serializer):
    cdi_percent = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=Decimal("1"),
        max_value=Decimal("300"),
        required=False,
    )


@method_decorator(never_cache, name="dispatch")
class GoalInvestmentPlanView(GoalMixin, generics.GenericAPIView):
    lookup_field = "public_id"
    lookup_url_kwarg = "goal_id"
    serializer_class = GoalPlanInputSerializer
    throttle_classes = [GoalPlanThrottle]

    @extend_schema(responses={200: serializers.JSONField()})
    def post(self, request, *args, **kwargs):
        goal = self.get_object()
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        now = timezone.now()
        today = timezone.localdate(now)
        deadline = goal.deadline
        if goal.type == Goal.Type.DIVIDENDS or not deadline or deadline < today:
            return Response(
                {"detail": "Esta meta não possui um plano de aportes disponível."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        amount = goal.manual_amount
        if goal.type == Goal.Type.SAVINGS:
            metrics, _, _ = transaction_metrics(request.user, now, today.replace(day=1), "")
            amount += max(Decimal("0"), metrics["balance"])
        elif goal.type in {Goal.Type.FIIS, Goal.Type.INVESTED}:
            amount += Investment.objects.filter(
                user=request.user, invested_at__lte=today
            ).aggregate(
                total=Sum("amount", default=Decimal("0")),
            )["total"]
        if amount >= goal.target:
            raise serializers.ValidationError({"detail": "Esta meta já foi atingida."})

        last_day = monthrange(deadline.year, deadline.month)[1]
        months = (deadline.year - today.year) * 12 + deadline.month - today.month
        months = max(0, months - (deadline.day < min(today.day, last_day)))
        if months > 600:
            raise serializers.ValidationError({"deadline": "O plano cobre até 600 meses."})
        snapshot = GoalPlanSnapshot.objects.filter(goal=goal).first()
        saved_percent = snapshot.assumptions.get("cdi_percent", "115") if snapshot else "115"
        cdi_percent = serializer.validated_data.get("cdi_percent", Decimal(saved_percent))
        assumptions = {
            "version": 2,
            "today": today.isoformat(),
            "progress": str(amount),
            "cdi_percent": str(cdi_percent.quantize(Decimal("0.01"))),
            **goal_plan_inputs(goal),
        }
        if (
            snapshot
            and snapshot.assumptions == assumptions
            and timezone.now() - snapshot.saved_at
            < timedelta(
                hours=1
                if all(asset.get("monthly_yields") for asset in snapshot.plan["market"])
                else 0,
                minutes=5,
            )
        ):
            return Response({**snapshot.plan, "saved_at": snapshot.saved_at.isoformat()})

        plan = make_plan(goal, amount, months, cdi_percent, today)
        plan["cdi_percent"] = float(cdi_percent)
        with transaction.atomic():
            current = self.get_queryset().select_for_update().filter(pk=goal.pk).first()
            if current is None:
                raise NotFound()
            if goal_plan_inputs(current) != goal_plan_inputs(goal):
                return Response(
                    {"detail": "A meta mudou durante o cálculo. Atualize e tente novamente."},
                    status=status.HTTP_409_CONFLICT,
                )
            snapshot, _ = GoalPlanSnapshot.objects.update_or_create(
                goal=current, defaults={"assumptions": assumptions, "plan": plan}
            )
        return Response({**plan, "saved_at": snapshot.saved_at.isoformat()})


def goal_plan_inputs(goal):
    return {
        "type": goal.type,
        "target": str(goal.target),
        "manual_amount": str(goal.manual_amount),
        "deadline": goal.deadline.isoformat() if goal.deadline else None,
        "budget": str(goal.budget) if goal.budget is not None else None,
    }
