"""
Runs the DocuBrain API on Modal. Deployed by deploy.ps1, or directly with: modal deploy deploy/modal_app.py
Settings come from the Modal secret "docubrain", which deploy.ps1 creates from deploy/backend.env.
"""
import urllib.request
from pathlib import Path

import modal

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
HEALTH_PATHS = ("/api/health/ready", "/api/health")
HEALTH_TIMEOUT_SECONDS = 240

app = modal.App("docubrain")
api_image = modal.Image.from_dockerfile(BACKEND_DIR / "Dockerfile", context_dir=BACKEND_DIR)


# One container, always running, so visitors never wait for a cold start. Billing follows the larger of the
# request and actual usage: small requests keep the idle cost inside the free credit, the limits allow bursts.
@app.function(
    image=api_image,
    secrets=[modal.Secret.from_name("docubrain")],
    cpu=(0.25, 2.0),
    memory=(1024, 3072),
    min_containers=1,
    max_containers=1,
    scaledown_window=120,
    timeout=300,
)
@modal.concurrent(max_inputs=20)
@modal.asgi_app(label="docubrain-api")
def api():
    from main import app as fastapi_app

    return fastapi_app


# Qdrant Cloud suspends a free cluster after a week without requests; the health checks touch every store
@app.function(image=modal.Image.debian_slim(python_version="3.11"), schedule=modal.Cron("0 6 */3 * *"), timeout=300)
def keep_alive():
    base_url = api.get_web_url()
    for path in HEALTH_PATHS:
        with urllib.request.urlopen(base_url + path, timeout=HEALTH_TIMEOUT_SECONDS) as response:
            print(path, response.status)
