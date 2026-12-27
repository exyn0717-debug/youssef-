"""Run the optional FastAPI edition. Use --dev only for local HTTP preview."""
import argparse
import os
from pathlib import Path

from dotenv import load_dotenv


root = Path(__file__).resolve().parent
os.chdir(root)
# Real environment variables take precedence over .env; .env is never committed.
load_dotenv(root / ".env")
parser = argparse.ArgumentParser()
parser.add_argument("--dev", action="store_true", help="Local development: ephemeral HTTP cookie and localhost default")
parser.add_argument("--host", default=None)
parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
args = parser.parse_args()

if args.dev:
    os.environ["METHOD_ENV"] = "development"
    os.environ["METHOD_COOKIE_SECURE"] = "0"

import uvicorn

uvicorn.run(
    "app.main:app",
    host=args.host or ("127.0.0.1" if args.dev else "0.0.0.0"),
    port=args.port,
    workers=1,
    proxy_headers=True,
    forwarded_allow_ips=os.environ.get("METHOD_TRUSTED_PROXIES", "127.0.0.1"),
    server_header=False,
    log_level="info",
)
