from django.conf import settings
from django.urls import include, path, re_path
from django.views.static import serve

urlpatterns = [
    path("", include("inbox.urls")),
    # Local single-user app: serve the one stylesheet directly, no collectstatic needed.
    re_path(r"^static/(?P<path>.*)$", serve, {"document_root": settings.BASE_DIR / "inbox" / "static"}),
]
