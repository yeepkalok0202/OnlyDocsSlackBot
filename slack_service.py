import json
import os
import re
import time

import httpx
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response
from mangum import Mangum
from slack_sdk.signature import SignatureVerifier
from slack_sdk.web.async_client import AsyncWebClient

app = FastAPI()
SLACK_BOT_TOKEN = os.environ.get("SLACK_BOT_TOKEN")
SLACK_SIGNING_SECRET = os.environ.get("SLACK_SIGNING_SECRET")
async_slack_client = AsyncWebClient(token=SLACK_BOT_TOKEN)
signature_verifier = SignatureVerifier(SLACK_SIGNING_SECRET)

async def process_event_async(event: dict, bot_user_id: str):
    """
    This function handles the core logic asynchronously in the background.
    """
    print("✅ [Background] Task started.")
    user_text = event.get("text", "").strip()
    channel_id = event.get("channel")
    thread_ts = event.get("ts")
    
    if bot_user_id:
        user_text = re.sub(f'^<@{bot_user_id}>\\s*', '', user_text)

    message_ts = None
    try:
        print("✅ [Background] Attempting to post 'Thinking...' message.")
        # 'await' is used for network calls with the async client
        initial_response = await async_slack_client.chat_postMessage(
            channel=channel_id,
            text="🧠 Thinking...",
            thread_ts=thread_ts
        )
        message_ts = initial_response['ts']
        print("✅ [Background] 'Thinking...' message posted successfully.")
        
        rag_api_url = "https://api.onlydocs.site/slack/query"
        payload = {"query": user_text}
        headers = {"Content-Type": "application/json"}

        # Use httpx.AsyncClient for non-blocking HTTP requests
        async with httpx.AsyncClient() as client:
            api_response = await client.post(rag_api_url, json=payload, headers=headers, timeout=60)
            api_response.raise_for_status() # Raise an error for bad responses (4xx or 5xx)

        print("✅ [Background] Received response.")
        response_data = api_response.json()
        answer_string = response_data.get("answer")
        if not answer_string:
            raise ValueError("API response missing 'answer' field.")
            
        inner_json_string = json.loads(answer_string)
        inner_data = json.loads(inner_json_string)
        llm_answer = inner_data.get("answer")
        
        if not llm_answer or not llm_answer.strip():
            llm_answer = "I received a response, but it was empty. Could you please rephrase?"

        print("✅ [Background] Attempting to update message with final answer.")
        await async_slack_client.chat_update(
            channel=channel_id,
            ts=message_ts,
            text=llm_answer
        )
        print("✅ [Background] Message updated successfully.")
        
    except httpx.RequestError as e:
        print(f"❌ [Background] API request failed: {e}")
        error_message = "😵 Sorry, I couldn't reach my knowledge base. Please check the connection and try again."
        if message_ts:
            await async_slack_client.chat_update(channel=channel_id, ts=message_ts, text=error_message)

    except (ValueError, KeyError, json.JSONDecodeError) as e:
        print(f"❌ [Background] Failed to parse API response: {e}")
        error_message = "😵 Sorry, I received a response I couldn't understand. The API format might have changed."
        if message_ts:
            await async_slack_client.chat_update(channel=channel_id, ts=message_ts, text=error_message)

    except Exception as e:
        print(f"❌ [Background] An unexpected error occurred: {e}")
        if message_ts:
            error_message = "😵 Sorry, I ran into an unexpected problem. Please try again."
            await async_slack_client.chat_update(
                channel=channel_id,
                ts=message_ts,
                text=error_message
            )

# --- API Endpoint (Replaces @app.route) ---
@app.post("/slack/events")
async def slack_events(request: Request, background_tasks: BackgroundTasks):
    """
    This is the main endpoint that receives all events from Slack.
    It must respond within 3 seconds, so it delegates heavy work to a background task.
    """
    start_time = time.time()
    print("\n\n🚀 [Handler] Received a new event from Slack.")

    # We need the raw body for signature verification, so we 'await' it
    raw_body = await request.body()
    headers = request.headers

    # Verify the request signature
    if not signature_verifier.is_valid_request(raw_body, headers):
        print("❌ [Handler] Invalid signature.")
        raise HTTPException(status_code=403, detail="Invalid signature")

    # FastAPI automatically parses JSON, but we parse it from the raw body
    # to handle the URL verification challenge which might not be JSON.
    data = json.loads(raw_body)

    # Handle Slack's URL verification challenge
    if "challenge" in data:
        print("✅ [Handler] Responding to URL verification challenge.")
        return Response(content=json.dumps({"challenge": data["challenge"]}), media_type="application/json")

    event = data.get("event", {})
    
    bot_user_id = data.get("authorizations", [{}])[0].get("user_id", "")
    if event.get("user") == bot_user_id:
        print("✅ [Handler] Ignoring a message from the bot itself.")
        return {"status": "ok, bot message ignored"}

    event_type = event.get("type")
    is_app_mention = event_type == "app_mention"
    is_direct_message = event_type == "message" and event.get("channel_type") == "im"

    # Check if the event is a message that the bot should respond to
    if (is_app_mention or is_direct_message) and "subtype" not in event:
        print("✅ [Handler] Event is a valid user message. Starting background task.")
        # Use FastAPI's BackgroundTasks instead of threading.Thread
        background_tasks.add_task(process_event_async, event, bot_user_id)
    else:
        print("✅ [Handler] Ignoring event of other type/subtype.")

    duration = time.time() - start_time
    print(f"✅ [Handler] Responding to Slack in {duration:.2f} seconds.")
    # Return a 200 OK response to Slack immediately
    return {"status": "ok"}

handler = Mangum(app)