"""
Helpers for turning a rendered Django template into a downloadable PDF
(used for the finalized Lab Report) and for building a small QR code that
lets anyone scan the report to see its order/report ID.

Uses xhtml2pdf (pure-Python, no system dependencies like Cairo/Pango needed)
so it installs cleanly anywhere `pip install` works.
"""
import base64
import io
import os

import qrcode
from django.conf import settings
from django.contrib.staticfiles import finders
from django.template.loader import render_to_string
from xhtml2pdf import pisa


def link_callback(uri, rel):
    """
    Resolves STATIC_URL/MEDIA_URL references inside the report HTML (e.g. the
    lab logo, a patient photo) to real filesystem paths so xhtml2pdf can
    embed them in the generated PDF.
    """
    if uri.startswith(settings.MEDIA_URL):
        path = os.path.join(settings.MEDIA_ROOT, uri.replace(settings.MEDIA_URL, "", 1))
    elif uri.startswith(settings.STATIC_URL):
        static_path = uri.replace(settings.STATIC_URL, "", 1)
        path = finders.find(static_path)
    else:
        # Absolute filesystem path, data: URI, or something xhtml2pdf can
        # already handle on its own.
        return uri

    if not path or not os.path.isfile(path):
        return uri
    return path


def render_to_pdf_bytes(template_name, context):
    """Renders a template to a PDF and returns the raw PDF bytes."""
    html = render_to_string(template_name, context)
    buffer = io.BytesIO()
    pisa.CreatePDF(src=html, dest=buffer, link_callback=link_callback, encoding="utf-8")
    return buffer.getvalue()


def build_qr_data_uri(data):
    """Builds a small QR code PNG for the given text and returns it as a base64 data: URI."""
    qr = qrcode.QRCode(border=1, box_size=6)
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#1b3a5c", back_color="white")

    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"
