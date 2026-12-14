"""Internal container readiness probe for the isolated Gunicorn listener."""
import os
from urllib.request import Request, urlopen


if __name__ == "__main__":
    request = Request("http://127.0.0.1:8000/api/ready/", headers={
        "Host": os.environ["ALLOWED_HOSTS"].split(",")[0],
        "X-Forwarded-Proto": "https",
    })
    with urlopen(request, timeout=4) as response:
        raise SystemExit(response.status != 200)
