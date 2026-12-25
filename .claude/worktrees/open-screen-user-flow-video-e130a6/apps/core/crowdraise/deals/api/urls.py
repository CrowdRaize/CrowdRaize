from django.urls import path

from crowdraise.deals.api import internal, views

urlpatterns = [
    path("deals", views.DealListCreateView.as_view(), name="deal-list"),
    path("deals/<str:deal_id>", views.DealDetailView.as_view(), name="deal-detail"),
    path("deals/<str:deal_id>/messages", views.DealMessagesView.as_view(), name="deal-messages"),
    path("deals/<str:deal_id>/summary", views.DealSummaryView.as_view(), name="deal-summary"),
    path(
        "deals/<str:deal_id>/summary/<str:version>/confirm",
        views.DealSummaryConfirmView.as_view(),
        name="deal-summary-confirm",
    ),
    path(
        "deals/<str:deal_id>/summary/<str:version>/request-changes",
        views.DealSummaryRequestChangesView.as_view(),
        name="deal-summary-request-changes",
    ),
    path("deals/<str:deal_id>/termsheet", views.DealTermSheetView.as_view(), name="deal-termsheet"),
    path("deals/<str:deal_id>/terms", views.DealTermsView.as_view(), name="deal-terms"),
    path("deals/<str:deal_id>/terms/allowed", views.DealAllowedTermsView.as_view(), name="deal-terms-allowed"),
    path("deals/<str:deal_id>/terms/<str:key>/agree", views.DealTermAgreeView.as_view(), name="deal-term-agree"),
    path("deals/<str:deal_id>/terms/<str:key>", views.DealTermView.as_view(), name="deal-term"),
    path("deals/<str:deal_id>/positions", views.DealPositionsView.as_view(), name="deal-positions"),
    path("deals/<str:deal_id>/agent", views.DealAgentView.as_view(), name="deal-agent"),
    path("deals/<str:deal_id>/agent/outputs", views.DealAgentOutputsView.as_view(), name="deal-agent-outputs"),
    path(
        "deals/<str:deal_id>/agent/outputs/<str:output_id>/use",
        views.DealAgentOutputUseView.as_view(),
        name="deal-agent-output-use",
    ),
    path(
        "deals/<str:deal_id>/agent/outputs/<str:output_id>/dismiss",
        views.DealAgentOutputDismissView.as_view(),
        name="deal-agent-output-dismiss",
    ),
    path("deals/<str:deal_id>/offers", views.DealOffersView.as_view(), name="deal-offers"),
    path(
        "deals/<str:deal_id>/offers/<str:offer_id>/respond",
        views.DealOfferRespondView.as_view(),
        name="deal-offer-respond",
    ),
    path("deals/<str:deal_id>/finalize", views.DealFinalizeView.as_view(), name="deal-finalize"),
    path("deals/<str:deal_id>/read", views.DealReadView.as_view(), name="deal-read"),
    path("deals/<str:deal_id>/abandon", views.DealAbandonView.as_view(), name="deal-abandon"),
]

internal_urlpatterns = [
    path("deals/<str:deal_id>/ws-event", internal.WsEventView.as_view(), name="deal-ws-event"),
    path("deals/<str:deal_id>/sync", internal.SyncView.as_view(), name="deal-sync"),
]
