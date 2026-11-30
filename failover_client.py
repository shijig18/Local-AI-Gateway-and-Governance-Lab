import os
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(Path(__file__).with_name(".env"))

client = OpenAI(
    base_url="http://127.0.0.1:4000/v1",
    api_key=os.environ["CUSTOMER_SUPPORT_API_KEY"],
    timeout=15.0,
    max_retries=0,
)

response = client.chat.completions.create(
    model="failover-demo",
    messages=[
        {"role": "user", "content": "What is a savings account?"}
    ],
)

print(response.choices[0].message.content)
