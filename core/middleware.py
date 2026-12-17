import os

from django.conf import settings


class SecurityHeadersMiddleware:
    """Dodaje CSP i pozostale naglowki bezpieczenstwa do kazdej odpowiedzi."""

    def __init__(self, get_response):
        self.get_response = get_response
        img = "'self'"
        if settings.AWS_STORAGE_BUCKET_NAME:  # na AWS zdjecia ida z S3
            region = os.getenv("AWS_REGION", "eu-north-1")
            img += f" https://{settings.AWS_STORAGE_BUCKET_NAME}.s3.{region}.amazonaws.com"
        self.csp = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            f"img-src {img}; connect-src 'self'; object-src 'none'; base-uri 'self'; "
            "form-action 'self' https://checkout.stripe.com; frame-ancestors 'none'"
        )

    def __call__(self, request):
        response = self.get_response(request)
        response["Content-Security-Policy"] = self.csp
        response["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response["Cross-Origin-Resource-Policy"] = "same-origin"
        return response