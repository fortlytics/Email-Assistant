from flask import Flask, render_template, request, jsonify, Response
from email_responder import EmailResponder
import os
from dotenv import load_dotenv
import threading
import time
import json
import queue

load_dotenv()

app = Flask(__name__)
app.secret_key = os.urandom(24)

responder = None
auto_responder_thread = None
auto_responder_running = False
processed_emails = set()

# --- Live feed globals ---
feed_thread = None
feed_running = False
feed_seen_ids = set()
subscribers = []
subscribers_lock = threading.Lock()


def broadcast_new_email(email_data):
    payload = json.dumps(email_data)
    with subscribers_lock:
        for q in subscribers:
            q.put(payload)


def feed_poll_loop():
    global feed_running
    while feed_running:
        try:
            if responder:
                emails = responder.get_unread_emails(max_emails=10)
                for e in emails:
                    if e["id"] not in feed_seen_ids:
                        feed_seen_ids.add(e["id"])
                        broadcast_new_email(e)
            time.sleep(15)
        except Exception as ex:
            print(f"[MailMind] Feed poll error: {ex}")
            time.sleep(15)


def auto_responder_loop():
    global auto_responder_running, processed_emails
    while auto_responder_running:
        try:
            if responder:
                emails = responder.get_unread_emails(max_emails=5)
                for email_data in emails:
                    email_id = email_data["id"]
                    if email_id not in processed_emails:
                        ai_reply = responder.generate_ai_reply(
                            email_data["body"],
                            email_data["subject"]
                        )
                        to = email_data["from"].split('<')[-1].strip('>') if '<' in email_data["from"] else email_data["from"]
                        responder.send_email(
                            to,
                            email_data["subject"],
                            ai_reply,
                            in_reply_to=email_data.get("message_id"),
                            message_id=email_data.get("message_id")
                        )
                        responder.mark_as_read(email_id)
                        processed_emails.add(email_id)
                        print(f"[MailMind] Auto-replied to: {email_data['from']}")
            time.sleep(60)
        except Exception as e:
            print(f"[MailMind] Auto-responder error: {e}")
            time.sleep(60)


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/configure', methods=['POST'])
def configure():
    global responder, feed_running, feed_thread
    data = request.get_json(silent=True) or {}
    gmail_user = data.get('email')
    gmail_password = data.get('password')
    groq_token = data.get('groq_token') or os.getenv('GROQ_TOKEN')

    if not groq_token:
        return jsonify({"success": False, "message": "Groq token is missing. Add groq_token to .env or enter it above."})

    try:
        responder = EmailResponder(gmail_user, gmail_password, groq_token)
        mail = responder.connect_imap()
        mail.logout()

        if not feed_running:
            feed_running = True
            feed_thread = threading.Thread(target=feed_poll_loop, daemon=True)
            feed_thread.start()

        return jsonify({"success": True, "message": f"Connected as {gmail_user}. Groq AI ready."})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@app.route('/api/emails', methods=['GET'])
def get_emails():
    if not responder:
        return jsonify({"success": False, "message": "Not configured yet."})
    try:
        emails = responder.get_unread_emails(max_emails=10)
        return jsonify({"success": True, "emails": emails})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@app.route('/api/generate-reply', methods=['POST'])
def generate_reply():
    if not responder:
        return jsonify({"success": False, "message": "Not configured yet."})
    data = request.get_json(silent=True) or {}
    try:
        reply = responder.generate_ai_reply(data.get('body', ''), data.get('subject', ''))
        return jsonify({"success": True, "reply": reply})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@app.route('/api/send-reply', methods=['POST'])
def send_reply():
    if not responder:
        return jsonify({"success": False, "message": "Not configured yet."})
    data = request.get_json(silent=True) or {}
    try:
        success, message = responder.send_email(
            data.get('to'),
            data.get('subject'),
            data.get('body')
        )
        return jsonify({"success": success, "message": message})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@app.route('/api/auto-responder/start', methods=['POST'])
def start_auto_responder():
    global auto_responder_running, auto_responder_thread
    if not responder:
        return jsonify({"success": False, "message": "Configure your account first."})
    if not auto_responder_running:
        auto_responder_running = True
        auto_responder_thread = threading.Thread(target=auto_responder_loop, daemon=True)
        auto_responder_thread.start()
        return jsonify({"success": True, "message": "Auto-responder started."})
    return jsonify({"success": False, "message": "Already running."})


@app.route('/api/auto-responder/stop', methods=['POST'])
def stop_auto_responder():
    global auto_responder_running
    auto_responder_running = False
    return jsonify({"success": True, "message": "Auto-responder stopped."})


@app.route('/api/stream')
def stream():
    def gen():
        q = queue.Queue()
        with subscribers_lock:
            subscribers.append(q)
        try:
            while True:
                try:
                    data = q.get(timeout=20)
                    yield "data: " + str(data) + "\n\n"
                except queue.Empty:
                    yield ": keep-alive\n\n"
        finally:
            with subscribers_lock:
                if q in subscribers:
                    subscribers.remove(q)
    return Response(gen(), mimetype='text/event-stream')


@app.route('/api/status', methods=['GET'])
def status():
    return jsonify({
        "configured": responder is not None,
        "auto_responder_running": auto_responder_running,
        "gmail_user": responder.gmail_user if responder else None
    })


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000, threaded=True)
