#!/usr/bin/env python3
"""
scripts/setup_webhooks.py
Run after starting the server to print all webhook URLs for configuration.
If ngrok is running locally it will fetch the public URL automatically.
"""
import asyncio
import httpx
import sys


async def get_ngrok_url() -> str | None:
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get("http://localhost:4040/api/tunnels", timeout=3)
            tunnels = resp.json().get("tunnels", [])
            for t in tunnels:
                if t.get("proto") == "https":
                    return t["public_url"]
    except Exception:
        pass
    return None


async def main():
    base = await get_ngrok_url()
    if not base:
        base = input("ngrok not detected. Enter your public base URL (e.g. https://abc.ngrok.io): ").strip().rstrip("/")

    print("\n" + "="*60)
    print("  AI Agent Hub — Webhook Configuration URLs")
    print("="*60)

    print("\n📱  WHATSAPP – TWILIO")
    print(f"  Webhook URL : {base}/webhooks/whatsapp/twilio")
    print("  Method      : HTTP POST")
    print("  Go to       : console.twilio.com → Messaging → Sandbox")

    print("\n📱  WHATSAPP – META CLOUD API")
    print(f"  Webhook URL : {base}/webhooks/whatsapp/meta")
    print("  Verify Token: (set META_VERIFY_TOKEN in .env)")
    print("  Go to       : developers.facebook.com → WhatsApp → Configuration")

    print("\n🎥  ZOOM")
    print(f"  Webhook URL : {base}/webhooks/zoom")
    print("  Events      : meeting.ended, recording.completed")
    print("  Go to       : marketplace.zoom.us → Your App → Feature → Event Subscriptions")

    print("\n💼  MICROSOFT TEAMS (Graph Subscriptions)")
    print(f"  Notification URL: {base}/webhooks/teams")
    print("  Resource    : /users/{{userId}}/onlineMeetings")
    print("  Go to       : Graph API POST /subscriptions")

    print("\n📅  GOOGLE CALENDAR")
    print(f"  Notification URL: {base}/webhooks/google/calendar")
    print("  Go to       : Google Calendar API watch() call")
    print(f"  OAuth Redirect : {base}/webhooks/google/callback")

    print("\n🔍  API DOCS (local)")
    print("  Swagger UI  : http://localhost:8000/docs")
    print("  ReDoc       : http://localhost:8000/redoc")
    print("  ngrok Dash  : http://localhost:4040")
    print("\n" + "="*60 + "\n")


if __name__ == "__main__":
    asyncio.run(main())
