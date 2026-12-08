import functools

from django.conf import settings
from django.core.cache import cache
from django.shortcuts import render


def client_ip(request):
    """Real client address. Behind N trusted proxies, take the Nth entry from the right of X-Forwarded-For
    (entries further left can be forged by the client)."""
    proxies = settings.TRUSTED_PROXY_COUNT
    if proxies:
        parts = [p.strip() for p in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if p.strip()]
        if len(parts) >= proxies:
            return parts[-proxies]
    return request.META.get("REMOTE_ADDR", "unknown")


def hit(key, limit, window):
    """Count one attempt against `key`. Returns False once `limit` is exceeded within `window` seconds."""
    cache.add(key, 0, window)
    try:
        count = cache.incr(key)
    except ValueError:
        cache.set(key, 1, window)
        count = 1
    return count <= limit


def rate_limited(scope, limit, window, by_user=False):
    """Rate-limit POST requests to a view, per client IP or per signed-in user."""

    def decorator(view):
        @functools.wraps(view)
        def wrapper(request, *args, **kwargs):
            if request.method == "POST":
                who = request.user.pk if by_user and request.user.is_authenticated else client_ip(request)
                if not hit(f"rl:{scope}:{who}", limit, window):
                    return render(request, "errors/429.html", status=429)
            return view(request, *args, **kwargs)

        return wrapper

    return decorator
