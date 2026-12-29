from django.urls import path

from crowdraise.marketplace.api import views

_LISTINGS = "marketplace/seller/listings"

urlpatterns = [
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
]
