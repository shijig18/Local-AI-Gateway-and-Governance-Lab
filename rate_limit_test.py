import os
from pathlib import Path

from dotenv import load_dotenv
from openai import APIStatusError, OpenAI, RateLimitError

load_dotenv(Path(__file__).with_name(".env"))

client = OpenAI(
    base_url="http://127.0.0.1:4000/v1",
    api_key=os.environ["LITELLM_VIRTUAL_KEY"],
    max_retries=0,
    timeout=15.0,
)

for number in range(1, 4):
    try:
        client.chat.completions.create(
            model="banking-demo",
            messages=[{"role": "user", "content": "Test request"}],
        )
        print(f"Request {number}: success")
    except RateLimitError:
        print(f"Request {number}: HTTP 429 — rate limit reached")
    except APIStatusError as error:
        print(f"Request {number}: unexpected HTTP {error.status_code}")
