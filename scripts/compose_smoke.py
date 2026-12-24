"""Run in a one-off Compose container with the fixtures mounted at /check/fixtures."""
import io
import sys
import time
import uuid
from pathlib import Path

import httpx
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, "/app")
sys.path.insert(0, "/check")
from fixtures import load_parts
from snaptriage import auth, db


def submit(client, files):
    response = client.post("/v1/tickets", files=files)
    response.raise_for_status()
    url = response.json()["url"]
    for _ in range(120):
        ticket = client.get(url).raise_for_status().json()
        if ticket["status"] in ("Ready", "Needs Human Review"):
            return ticket
        time.sleep(0.25)
    raise RuntimeError("ticket did not finish")


def error_screen():
    canvas = Image.new("RGB", (620, 230), "white")
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 40)
    draw.text((566, 48), "خطا در پرداخت", anchor="rt", font=font, fill="black", direction="rtl")
    draw.text((42, 135), "Error E502", font=font, fill="black")
    stream = io.BytesIO()
    canvas.save(stream, format="PNG")
    return {"description": (None, "صفحه خطا داد"), "image": ("attachment.png",stream.getvalue(),"image/png")}


def main():
    prefix = "smoke-" + uuid.uuid4().hex
    password = uuid.uuid4().hex
    auth.create_operator(prefix, prefix, "operator", password)
    try:
        with httpx.Client(base_url="http://api:8000", timeout=10, trust_env=False) as client:
            login = client.post("/v1/auth/login", data={"username":prefix,"password":password})
            client.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["access_token"]
            for label, files, state in [
                ("10",load_parts("10"),"Needs Human Review"),
                ("13",load_parts("13"),"Ready"),
                ("18+06",load_parts("18") | {"image":load_parts("06")["image"]},"Ready"),
                ("error-code",error_screen(),"Needs Human Review"),
            ]:
                item = submit(client, files)
                visual = item["observations"]["image"]
                assert item["status"] == state, (label,item["status"],visual["state"])
                assert visual["provider"] == "offline"
                if label == "10":
                    assert visual["state"] == "irrelevant"
                elif label == "13":
                    assert (item["outcome"]["severity"],item["outcome"]["owner_team"]) == ("Low","Frontend")
                    assert visual["entity"] == "sub-37"
                elif label == "18+06":
                    assert visual["state"] == "unreadable"
                    assert item["outcome"]["evidence"][0]["source"] == "log:1"
                else:
                    assert any("E502" in f["quote"] for f in visual["findings"]), visual["findings"]
                print(label, item["status"], visual["state"], flush=True)
    finally:
        # Only this run's disposable account and its synthetic tickets are removed.
        with db.connection() as cur:
            cur.execute("DELETE FROM jobs WHERE ticket_id IN (SELECT id FROM tickets WHERE environment=%s)", (prefix,))
            cur.execute("DELETE FROM tickets WHERE environment=%s", (prefix,))
            cur.execute("DELETE FROM operators WHERE username=%s AND environment=%s", (prefix,prefix))


if __name__ == "__main__":
    main()
