import os

import google.generativeai as genai
from dotenv import load_dotenv
from flask import Flask, jsonify, request
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError
from slack_sdk.signature import SignatureVerifier

# Load environment variables from .env file
load_dotenv()

# Initialize Flask app
app = Flask(__name__)

# Initialize Slack clients and verifier
slack_client = WebClient(token=os.environ["SLACK_BOT_TOKEN"])
signature_verifier = SignatureVerifier(os.environ["SLACK_SIGNING_SECRET"])

# ### NEW: Configure the Gemini API client ###
try:
    genai.configure(api_key=os.environ["GEMINI_API_KEY"])
    # Instantiate the Gemini Pro model
    model = genai.GenerativeModel('gemini-2.0-flash-lite')
except Exception as e:
    print(f"FATAL: Could not configure Gemini API. Check GEMINI_API_KEY. Error: {e}")
    exit()


@app.route("/slack/events", methods=["POST"])
def slack_events():
    # Verify the request signature
    if not signature_verifier.is_valid_request(request.get_data(), request.headers):
        return jsonify({"status": "invalid_request"}), 403

    # Handle the initial URL verification challenge from Slack
    data = request.json
    if "challenge" in data:
        return jsonify({"challenge": data["challenge"]})

    # Process the actual event
    event = data.get("event", {})
    event_type = event.get("type")
    
    # Check if this is an app mention or a direct message
    if event_type == "app_mention" or (event_type == "message" and not event.get("channel_type") == "channel"):
        
        # Ignore messages from bots to prevent loops
        if "bot_id" in event:
            return jsonify({"status": "ok"}), 200

        user_text = event.get("text", "").strip()
        user_id = event.get("user")
        channel_id = event.get("channel")
        thread_ts = event.get("ts") # Use this to reply in a thread
        
        ### MODIFIED: Enhanced UX and Error Handling Logic ###
        message_ts = None # Will store the timestamp of our "Thinking..." message
        try:
            # ### NEW: Step 1 - Post an immediate "Thinking..." message ###
            initial_response = slack_client.chat_postMessage(
                channel=channel_id,
                text="🧠 Thinking...",
                thread_ts=thread_ts
            )
            message_ts = initial_response['ts'] # Save the timestamp of the message

            # # ### NEW: Step 2 - Call your LLM Backend (with a timeout) ###
            # llm_payload = {"prompt": user_text, "user_id": user_id}
            # # Add a timeout to prevent the app from hanging
            # response = requests.post(LLM_API_URL, json=llm_payload, timeout=30) 
            # response.raise_for_status()  # Raises an HTTPError for bad responses (4xx or 5xx)

            # response_data = response.json()
            # llm_answer = response_data.get("answer")

            # # Handle cases where the API gives a 200 OK but the answer is missing
            # if not llm_answer:
            #     llm_answer = "I received a response, but it was empty. Please try rephrasing your question."
            
            # MODIFIED: Step 2 - Call the Gemini API ###
            # The 'user_text' from Slack often includes the bot's @-mention, like "<@U123ABC> what is the weather?".
            # Gemini is usually smart enough to handle this, but for cleaner prompts, you could preprocess 'user_text'.
            response = model.generate_content(user_text)
            llm_answer = response.text

            # ### NEW: Step 3 - Update the message with the final answer ###
            slack_client.chat_update(
                channel=channel_id,
                ts=message_ts,
                text=llm_answer
            )

        except SlackApiError as e:
            print(f"Error posting to Slack: {e.response['error']}")
        
        except Exception as e:
            # Catch any other unexpected errors
            print(f"An unexpected error occurred: {e}")
            if message_ts:
                slack_client.chat_update(
                    channel=channel_id,
                    ts=message_ts,
                    text="🤖 Oops! Something went wrong on my end."
                )
    
    return jsonify({"status": "ok"}), 200

if __name__ == "__main__":
    app.run(port=3000)