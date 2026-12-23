"""Register the endpoints in Central. Runs INSIDE the Central container:

    python /tmp/p2/setup_central.py --sites A=ep-a,B=ep-b
"""
import argparse
import os
import sys

ap = argparse.ArgumentParser()
ap.add_argument("--sites", required=True, help="NAME=service,... e.g. A=ep-a,B=ep-b")
a = ap.parse_args()
APP = os.environ.get("HDN_APP", "/app")
os.chdir(APP)
sys.path.insert(0, APP)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "centralproject.settings")
import django   # noqa: E402

django.setup()
from catalogapp.models import Endpoint   # noqa: E402

Endpoint.objects.all().delete()
for pair in a.sites.split(","):
    name, svc = pair.split("=")
    Endpoint.objects.create(name=name, url=f"http://{svc}:8084")
print("endpoints:", [(e.name, e.url) for e in Endpoint.objects.all()])
