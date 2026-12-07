from django.urls import path

from .fixed_income import (
    FixedIncomeCatalogView,
    FixedIncomeDetailView,
    FixedIncomeEntriesView,
    FixedIncomeListView,
    FixedIncomeReferenceView,
)
from .fund_income import FundIncomeView
from .funds import FundDataView, FundRefreshView
from .views import AssetSearchView, InvestmentListCreateView, QuoteView

urlpatterns = [
    path("fixed-income/", FixedIncomeListView.as_view(), name="fixed-income-list"),
    path("fixed-income/catalog/", FixedIncomeCatalogView.as_view(), name="fixed-income-catalog"),
    path(
        "fixed-income/reference/<str:indexer>/",
        FixedIncomeReferenceView.as_view(),
        name="fixed-income-reference",
    ),
    path("fixed-income/<int:pk>/", FixedIncomeDetailView.as_view(), name="fixed-income-detail"),
    path(
        "fixed-income/<int:pk>/entries/",
        FixedIncomeEntriesView.as_view(),
        name="fixed-income-entries",
    ),
    path("", InvestmentListCreateView.as_view(), name="investment-list"),
    path("funds/<str:ticker>/", FundDataView.as_view(), name="investment-fund-profile"),
    path(
        "funds/<str:ticker>/income/",
        FundIncomeView.as_view(),
        name="investment-fund-income",
    ),
    path(
        "funds/<str:ticker>/stats/",
        FundDataView.as_view(section="stats"),
        name="investment-fund-stats",
    ),
    path(
        "funds/<str:ticker>/prices/",
        FundDataView.as_view(section="prices"),
        name="investment-fund-prices",
    ),
    path(
        "funds/<str:ticker>/distributions/",
        FundDataView.as_view(section="distributions"),
        name="investment-fund-distributions",
    ),
    path(
        "funds/<str:ticker>/quote/",
        FundDataView.as_view(section="quote"),
        name="investment-fund-quote",
    ),
    path("funds/<str:ticker>/refresh/", FundRefreshView.as_view(), name="investment-fund-refresh"),
    path("assets/", AssetSearchView.as_view(), name="investment-assets"),
    path("quotes/<str:ticker>/", QuoteView.as_view(), name="investment-quote"),
]
