#!/usr/bin/python3

import sys
import time
import json
import jwt
import urllib.request
import urllib.error

from pathlib import Path

CONFIG = Path("/etc/blackvue-github/app.env")

config = {}

for line in CONFIG.read_text().splitlines():
    if line.strip() and not line.startswith("#") and "=" in line:
        key, value = line.split("=", 1)
        config[key] = value.strip()

repo = config["GITHUB_REPOSITORY"]
private_key = Path(config["GITHUB_PRIVATE_KEY"]).read_text()


def api_request(path, token, method="GET", data=None):
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "BlackVue-Production-Manager"
    }

    body = None

    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"

    request = urllib.request.Request(
        f"https://api.github.com{path}",
        data=body,
        headers=headers,
        method=method
    )

    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def app_jwt():
    now = int(time.time())

    return jwt.encode(
        {
            "iat": now - 60,
            "exp": now + 540,
            "iss": config["GITHUB_CLIENT_ID"]
        },
        private_key,
        algorithm="RS256"
    )


def installation():
    return api_request(
        f"/repos/{repo}/installation",
        app_jwt()
    )


def access_token():
    install = installation()

    return api_request(
        f"/app/installations/{install['id']}/access_tokens",
        app_jwt(),
        method="POST",
        data={
            "repositories": [repo.split("/", 1)[1]],
            "permissions": {
                "contents": "write"
            }
        }
    )


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "status"

    if mode == "status":
        install = installation()
        token = access_token()

        print("GitHub App authentication: SUCCESS")
        print(f"App ID: {config['GITHUB_APP_ID']}")
        print(f"Installation ID: {install['id']}")
        print(f"Repository: {repo}")
        print(f"Permissions: {token['permissions']}")
        print(f"Token expires: {token['expires_at']}")

    elif mode == "get":
        credentials = {}

        for line in sys.stdin:
            if not line.strip():
                break

            key, sep, value = line.strip().partition("=")

            if sep:
                credentials[key] = value

        if credentials.get("protocol") != "https":
            return

        if credentials.get("host") != "github.com":
            return

        path = credentials.get("path", "")

        if path not in (repo, repo + ".git"):
            return

        token = access_token()

        print("username=x-access-token")
        print(f"password={token['token']}")

    elif mode in ("store", "erase"):
        # Do not persist temporary credentials.
        return

    else:
        raise ValueError("Unknown authentication operation")


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as exc:
        print(
            f"GitHub API error: HTTP {exc.code} {exc.reason}",
            file=sys.stderr
        )
        sys.exit(1)
    except Exception as exc:
        print(f"Authentication failed: {exc}", file=sys.stderr)
        sys.exit(1)
