from django.urls import path

from . import views

app_name = "billing"

urlpatterns = [
    path("webhook/<slug:provider>", views.payment_webhook, name="webhook"),  # slug: nothing odd reaches the logs
]
