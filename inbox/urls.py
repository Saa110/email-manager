from django.urls import path

from inbox import views

urlpatterns = [
    path("", views.inbox, name="inbox"),
    path("message/<int:pk>/body", views.message_body, name="message_body"),
    path("message/<int:pk>/action", views.message_action, name="message_action"),
    path("accounts/", views.accounts, name="accounts"),
    path("accounts/<int:pk>/action", views.account_action, name="account_action"),
    path("filters/", views.filters, name="filters"),
    path("filters/<int:pk>/action", views.filter_action, name="filter_action"),
    path("rules/<int:pk>/delete", views.rule_delete, name="rule_delete"),
    path("filters/suggest", views.filter_suggest, name="filter_suggest"),
    path("filters/accept", views.filter_accept, name="filter_accept"),
    path("usage/", views.usage, name="usage"),
    path("jobs/<str:name>", views.job, name="job"),
    path("jobs-status", views.job_status, name="job_status"),
]
