import os
import requests

API_URL = "https://api.groq.com/openai/v1/chat/completions"
TOKEN = os.getenv("GROQ_TOKEN")

if not TOKEN:
    raise RuntimeError("Set the GROQ_TOKEN environment variable before running this script.")

headers = {
    "Authorization": "Bearer " + TOKEN,
    "Content-Type": "application/json"
}

payload = {
    "model": "llama-3.3-70b-versatile",
    "messages": [
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "Say hello"}
    ],
    "max_tokens": 50,
    "temperature": 0.5
}

response = requests.post(API_URL, headers=headers, json=payload, timeout=30)
print("Status:", response.status_code)
print("Response:", response.text)
