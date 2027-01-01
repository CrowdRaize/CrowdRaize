from django.urls import path

from crowdraise.marketplace.api import views

_LISTINGS = "marketplace/seller/listings"

urlpatterns = [
    path("marketplace/listings", views.ListingsView.as_view(), name="marketplace-listings"),
    path("marketplace/listings/<str:listing_id>", views.ListingView.as_view(), name="marketplace-listing"),
    path("marketplace/listings/<str:listing_id>/buy", views.BuyView.as_view(), name="marketplace-buy"),
    path("marketplace/listings/<str:listing_id>/reviews", views.ReviewsView.as_view(), name="marketplace-reviews"),
    path("marketplace/reviews/<str:review_id>", views.ReviewView.as_view(), name="marketplace-review"),
    path("marketplace/seller/earnings", views.SellerEarningsView.as_view(), name="marketplace-seller-earnings"),
    path("marketplace/purchases/<str:purchase_id>", views.PurchaseView.as_view(), name="marketplace-purchase"),
    path(
        "marketplace/purchases/<str:purchase_id>/refund",
        views.PurchaseRefundView.as_view(),
        name="marketplace-purchase-refund",
    ),
    path("marketplace/purchases", views.PurchasesView.as_view(), name="marketplace-purchases"),
    path(
        "marketplace/purchases/<str:purchase_id>/download",
        views.PurchaseDownloadView.as_view(),
        name="marketplace-purchase-download",
    ),
    path("marketplace/purchases/<str:purchase_id>/runs", views.PurchaseRunsView.as_view(), name="marketplace-runs"),
    path("marketplace/runs/<str:run_id>", views.RunView.as_view(), name="marketplace-run"),
    path("marketplace/credits", views.CreditsView.as_view(), name="marketplace-credits"),
    path("marketplace/credits/history", views.CreditHistoryView.as_view(), name="marketplace-credits-history"),
    path("marketplace/credits/top-up", views.CreditTopUpView.as_view(), name="marketplace-credits-top-up"),
    path(_LISTINGS, views.SellerListingsView.as_view(), name="marketplace-seller-listings"),
    path(f"{_LISTINGS}/<str:listing_id>", views.SellerListingView.as_view(), name="marketplace-seller-listing"),
    path(
        f"{_LISTINGS}/<str:listing_id>/submit",
        views.SellerListingSubmitView.as_view(),
        name="marketplace-seller-listing-submit",
    ),
    path(
        f"{_LISTINGS}/<str:listing_id>/unpublish",
        views.SellerListingUnpublishView.as_view(),
        name="marketplace-seller-listing-unpublish",
    ),
    path("admin/marketplace/listings", views.AdminListingsView.as_view(), name="admin-marketplace-listings"),
    path(
        "admin/marketplace/listings/<str:listing_id>",
        views.AdminListingView.as_view(),
        name="admin-marketplace-listing",
    ),
    path(
        "admin/marketplace/listings/<str:listing_id>/decision",
        views.AdminListingDecisionView.as_view(),
        name="admin-marketplace-listing-decision",
    ),
]
