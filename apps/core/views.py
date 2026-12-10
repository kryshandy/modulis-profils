from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.views.decorators.cache import never_cache

from apps.platform import health, services


def _is_active_staff(request) -> bool:
    user = getattr(request, "user", None)
    # Same rule as apps.security.views.staff_view: an active staff member or superuser.
    return bool(user is not None and user.is_authenticated and user.is_active and (user.is_staff or user.is_superuser))


@never_cache
@transaction.non_atomic_requests
def healthz(request):
    """Liveness + DB/cache readiness check; staff ?deep=1 adds Huey worker heartbeat status."""
    db_check = health.database_check()
    cache_check = health.cache_check()
    db_ok = db_check.state != health.ERROR
    cache_ok = cache_check.state != health.ERROR

    if request.GET.get("deep") == "1" and db_ok and _is_active_staff(request):
        worker_check = health.worker_check() if cache_ok else health.Check("worker", health.ERROR, "")
        worker_ok = worker_check.state != health.ERROR
        checks = {
            "db": db_check.state,
            "cache": cache_check.state,
            "worker": worker_check.state,
        }
        overall = "ok" if (db_ok and cache_ok and worker_ok) else "unavailable"
        if overall == "ok" and health.WARN in checks.values():
            overall = "degraded"
        status_code = 200 if (db_ok and cache_ok and worker_ok) else 503
        payload = {"status": overall, "checks": checks}
        age = services.heartbeat_age() if cache_ok else None
        if age is not None:
            payload["worker_heartbeat_age_seconds"] = round(age, 1)
        response = JsonResponse(payload, status=status_code)
        response["X-Robots-Tag"] = "noindex"
        return response

    if not (db_ok and cache_ok):
        response = HttpResponse("unavailable", status=503, content_type="text/plain")
        response["X-Robots-Tag"] = "noindex"
        return response

    response = HttpResponse("ok", content_type="text/plain")
    response["X-Robots-Tag"] = "noindex"
    return response
