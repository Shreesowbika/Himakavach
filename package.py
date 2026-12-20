"""Prepare local deployment archives without contacting AWS."""
import argparse
from importlib.util import find_spec
import json
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile, ZIP_DEFLATED


ROOT = Path(__file__).resolve().parent
BUILD = ROOT / ".build"
PACKAGES = ("defusedxml", "boto3", "botocore", "jmespath", "s3transfer", "dateutil", "urllib3", "tzdata")


def package(api):
    if api:
        parts = urlsplit(api)
        if not parts.hostname or parts.scheme != "https" or parts.path not in ("", "/") or parts.query or parts.fragment or parts.username:
            raise ValueError("Use an HTTPS API origin without a path or query.")
    BUILD.mkdir(exist_ok=True)
    with ZipFile(BUILD / "web.zip", "w", ZIP_DEFLATED) as web:
        for name in ("index.html", "priya.html", "parent.html", "icons.svg", "logo.svg",
                     "shimla.svg", "app.js", "style.css"):
            web.write(ROOT / "web" / name, name)
        web.writestr("config.js", "window.API_BASE = " + json.dumps(api.rstrip("/")) + ";\n")
    with ZipFile(BUILD / "lambda.zip", "w", ZIP_DEFLATED) as archive:
        for item in (ROOT / "backend").iterdir():
            if item.suffix == ".py" or item.name in {"wards.json", "tips.json", "test-cap.xml"}:
                archive.write(item, "backend/" + item.name)
        for name in PACKAGES:
            directory = Path(find_spec(name).origin).parent
            for item in directory.rglob("*"):
                if item.is_file() and "__pycache__" not in item.parts and item.suffix != ".pyc":
                    archive.write(item, name + "/" + item.relative_to(directory).as_posix())
        six = find_spec("six")
        if six:
            archive.write(six.origin, "six.py")
    print("Wrote .build/lambda.zip and .build/web.zip")
    if not api:
        print("Web archive uses same-origin /api. Pass --api https://... for Amplify.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="")
    package(parser.parse_args().api)
