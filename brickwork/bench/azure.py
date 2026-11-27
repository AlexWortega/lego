"""Host-only Azure client. Never serialize credentials or raw HTTP headers."""

import http.client
import base64
import json
import os
import subprocess
import time
import urllib.request
import urllib.error
from functools import lru_cache
from io import BytesIO
from PIL import Image


@lru_cache(1)
def credentials():
    group = os.getenv("LEGO_AZURE_GROUP")
    name = os.getenv("LEGO_AZURE_RESOURCE")
    if not group or not name:
        raise ValueError("Set LEGO_AZURE_GROUP and LEGO_AZURE_RESOURCE for the Azure benchmark")

    def az(op, query):
        return subprocess.check_output(
            [
                "az",
                "cognitiveservices",
                "account",
                *op,
                "-g",
                group,
                "-n",
                name,
                "--query",
                query,
                "-o",
                "tsv",
                "--only-show-errors",
            ],
            text=True,
        ).strip()

    return az(["show"], "properties.endpoint").rstrip("/") + "/openai/v1/responses", az(
        ["keys", "list"], "key1"
    )


def api(payload, *, deadline=None):
    url, key = credentials()
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"api-key": key, "Content-Type": "application/json"},
    )

    def remaining():
        seconds = deadline - time.monotonic() if deadline is not None else float("inf")
        if seconds <= 0:
            raise TimeoutError("Solver wall-clock budget exhausted")
        return seconds

    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=min(240, remaining())) as r:
                return r.read(), r.headers.get("Content-Type", "application/json")
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == 4:
                raise RuntimeError(
                    f"Azure HTTP {e.code}: " + e.read().decode(errors="replace")[:450]
                ) from None
            time.sleep(
                min(
                    remaining(),
                    60,
                    float(e.headers.get("retry-after", "2")) + 2**attempt,
                )
            )
        except (
            TimeoutError,
            urllib.error.URLError,
            http.client.RemoteDisconnected,
            http.client.IncompleteRead,
        ):
            if attempt == 4:
                raise
            time.sleep(min(remaining(), 2**attempt))


def picture(path):
    with Image.open(path) as original:
        foreground = original.convert("RGBA")
        im = Image.new("RGB", foreground.size, "#eeeeee")
        im.paste(foreground, mask=foreground.getchannel("A"))
        im.thumbnail((640, 640))
        b = BytesIO()
        im.convert("RGB").save(b, "JPEG", quality=84)
    return {
        "type": "input_image",
        "image_url": "data:image/jpeg;base64,"
        + base64.b64encode(b.getvalue()).decode(),
    }


def structured(model, prompt, content, limit):
    raw, _ = api(
        dict(
            model=model,
            store=False,
            instructions=prompt,
            input=[
                dict(
                    role="user",
                    content=[{"type": "input_text", "text": "Return JSON."}, *content],
                )
            ],
            max_output_tokens=limit,
            reasoning={"effort": "low"},
            text={"format": {"type": "json_object"}},
        )
    )
    res = json.loads(raw)
    if res["status"] != "completed":
        raise ValueError("Incomplete generation: " + str(res.get("incomplete_details")))
    return json.loads(
        "".join(
            c["text"]
            for m in res["output"]
            for c in m.get("content", [])
            if c["type"] == "output_text"
        )
    ), res["usage"]
