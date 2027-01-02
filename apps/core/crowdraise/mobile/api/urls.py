from django.urls import path

from crowdraise.mobile.api import views

urlpatterns = [
    path("mobile/config", views.MobileConfigView.as_view(), name="mobile-config"),
    path("mobile/devices", views.DevicesView.as_view(), name="mobile-devices"),
    path("mobile/devices/<uuid:device_id>", views.DeviceView.as_view(), name="mobile-device"),
]
