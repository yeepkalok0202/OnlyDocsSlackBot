import os
import re
import time
from threading import Thread

import google.generativeai as genai
from dotenv import load_dotenv
from flask import Flask, jsonify, request
from slack_sdk import WebClient
from slack_sdk.signature import SignatureVerifier

load_dotenv()

# Initialize Flask app
app = Flask(__name__)

# Initialize Slack clients and verifier
slack_client = WebClient(token=os.environ["SLACK_BOT_TOKEN"])
signature_verifier = SignatureVerifier(os.environ["SLACK_SIGNING_SECRET"])

# Configure the Gemini API client
try:
    genai.configure(api_key=os.environ["GEMINI_API_KEY"])
    model = genai.GenerativeModel('gemini-2.0-flash-lite')
except Exception as e:
    print(f"FATAL: Could not configure Gemini API. Check GEMINI_API_KEY. Error: {e}")
    exit()

def process_event_async(event, bot_user_id):
    print("✅ [Thread] Background thread started.")
    user_text = event.get("text", "").strip()
    channel_id = event.get("channel")
    thread_ts = event.get("ts")
    
    if bot_user_id:
        user_text = re.sub(f'^<@{bot_user_id}>\\s*', '', user_text)

    message_ts = None
    try:
        print("✅ [Thread] Attempting to post 'Thinking...' message.")
        initial_response = slack_client.chat_postMessage(
            channel=channel_id,
            text="🧠 Thinking...",
            thread_ts=thread_ts
        )
        message_ts = initial_response['ts']
        print("✅ [Thread] 'Thinking...' message posted successfully.")
        
        print("✅ [Thread] Calling Gemini API...")
        response = model.generate_content(user_text)
        llm_answer = response.text
        print("✅ [Thread] Received response from Gemini.")

        if not llm_answer.strip():
            llm_answer = "I received a response, but it was empty. Could you please rephrase?"

        print("✅ [Thread] Attempting to update message with final answer.")
        slack_client.chat_update(
            channel=channel_id,
            ts=message_ts,
            text=llm_answer
        )
        print("✅ [Thread] Message updated successfully.")
        
    except Exception as e:
        # ### NEW: More detailed error logging ###
        print(f"❌ [Thread] An unexpected error occurred in background thread: {e}")
        if message_ts:
            error_message = "😵 Sorry, I ran into a problem trying to process that. Please try again."
            slack_client.chat_update(
                channel=channel_id,
                ts=message_ts,
                text=error_message
            )

@app.route("/slack/events", methods=["POST"])
def slack_events():
    start_time = time.time()
    print("\n\n🚀 [Handler] Received a new event from Slack.")

    if not signature_verifier.is_valid_request(request.get_data(), request.headers):
        return jsonify({"status": "invalid_request"}), 403

    data = request.json
    if "challenge" in data:
        print("✅ [Handler] Responding to URL verification challenge.")
        return jsonify({"challenge": data["challenge"]})

    event = data.get("event", {})
    
    bot_user_id = data.get("authorizations", [{}])[0].get("user_id", "")
    if event.get("user") == bot_user_id:
        print("✅ [Handler] Ignoring a message from the bot itself.")
        return jsonify({"status": "ok, bot message ignored"}), 200

    event_type = event.get("type")
    is_app_mention = event_type == "app_mention"
    is_direct_message = event_type == "message" and event.get("channel_type") == "im"

    if (is_app_mention or is_direct_message) and event.get("subtype") is None:
        print("✅ [Handler] Event is a valid user message. Starting background thread.")
        thread = Thread(target=process_event_async, args=(event, bot_user_id))
        thread.start()
    else:
        print("✅ [Handler] Ignoring event of other type/subtype.")

    duration = time.time() - start_time
    print(f"✅ [Handler] Responding to Slack in {duration:.2f} seconds.")
    return jsonify({"status": "ok"}), 200

if __name__ == "__main__":
    app.run(port=3000)