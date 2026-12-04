import imaplib
import smtplib
import email
import email.utils
from email.mime.text import MIMEText
from email.header import decode_header
import requests

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = "openai/gpt-oss-120b"


class EmailResponder:
    def __init__(self, gmail_user, gmail_password, groq_token):
        self.gmail_user = gmail_user
        self.gmail_password = gmail_password
        self.groq_token = groq_token
        self.running = False

    def connect_imap(self):
        mail = imaplib.IMAP4_SSL("imap.gmail.com")
        mail.login(self.gmail_user, self.gmail_password)
        return mail

    def connect_smtp(self):
        server = smtplib.SMTP("smtp.gmail.com", 587)
        server.starttls()
        server.login(self.gmail_user, self.gmail_password)
        return server

    def get_unread_emails(self, max_emails=10):
        mail = self.connect_imap()
        mail.select("inbox")
        status, messages = mail.search(None, "UNSEEN")
        if status != "OK":
            mail.close()
            mail.logout()
            return []

        email_ids = messages[0].split() if messages and messages[0] else []
        emails = []
        for email_id in email_ids[-max_emails:]:
            try:
                status, msg_data = mail.fetch(email_id, "(RFC822)")
                for response_part in msg_data:
                    if isinstance(response_part, tuple):
                        msg = email.message_from_bytes(response_part[1])

                        subject = "(No Subject)"
                        subject_header = msg["Subject"]
                        if subject_header:
                            parts = decode_header(subject_header)
                            if parts:
                                subject, enc = parts[0]
                                if isinstance(subject, bytes):
                                    subject = subject.decode(enc or "utf-8", errors="replace")

                        from_email = "Unknown"
                        from_header = msg["From"]
                        if from_header:
                            parts = decode_header(from_header)
                            if parts:
                                from_email, enc = parts[0]
                                if isinstance(from_email, bytes):
                                    from_email = from_email.decode(enc or "utf-8", errors="replace")

                        body = self.get_email_body(msg)
                        emails.append({
                            "id": email_id.decode(),
                            "from": from_email,
                            "subject": subject,
                            "body": body,
                            "date": msg.get("Date", ""),
                            "message_id": msg.get("Message-ID", "")
                        })
                        break
            except Exception as e:
                print(f"Error processing email {email_id}: {e}")
                continue

        mail.close()
        mail.logout()
        return emails

    def get_email_body(self, msg):
        if msg.is_multipart():
            for part in msg.walk():
                content_type = part.get_content_type()
                content_disposition = str(part.get("Content-Disposition") or "")
                if content_type == "text/plain" and "attachment" not in content_disposition.lower():
                    try:
                        payload = part.get_payload(decode=True)
                        if payload:
                            charset = part.get_content_charset() or "utf-8"
                            return payload.decode(charset, errors="replace")
                    except Exception:
                        pass
        else:
            try:
                payload = msg.get_payload(decode=True)
                if payload:
                    charset = msg.get_content_charset() or "utf-8"
                    return payload.decode(charset, errors="replace")
            except Exception:
                pass
        return ""

    def generate_ai_reply(self, email_content, subject=""):
        if not self.groq_token:
            return "Error: Groq API token is missing. Configure it in your .env file or enter it in the app settings."

        headers = {
            "Authorization": "Bearer " + self.groq_token,
            "Content-Type": "application/json"
        }

        sanitized_subject = subject or ""
        sanitized_content = (email_content or "")[:1500]

        payload = {
            "model": GROQ_MODEL,
            "messages": [
                {
                    "role": "system",
                    "content": "You are a professional email assistant. Write concise, polite, and helpful email replies. Return only the reply body ? no subject line, no explanation, no preamble."
                },
                {
                    "role": "user",
                    "content": "Subject: " + sanitized_subject + "\n\nEmail:\n" + sanitized_content + "\n\nWrite a reply:"
                }
            ],
            "max_tokens": 300,
            "temperature": 0.5
        }

        try:
            response = requests.post(
                GROQ_API_URL,
                headers=headers,
                json=payload,
                timeout=30
            )

            if response.status_code == 200:
                result = response.json()
                choices = result.get("choices", [])
                if not choices:
                    return "Error: Empty response received from Groq API."
                content = choices[0].get("message", {}).get("content", "")
                return content.strip()
            elif response.status_code == 429:
                return "Rate limit hit. Wait a moment and try again."
            else:
                error_detail = response.text
                try:
                    error_json = response.json()
                    error_detail = error_json.get("error", {}).get("message", response.text)
                except ValueError:
                    pass
                return "API error " + str(response.status_code) + ": " + str(error_detail)

        except requests.exceptions.Timeout:
            return "Error: Request timed out."
        except Exception as e:
            return "Error calling Groq API: " + str(e)

    def send_email(self, to_email, subject, body, in_reply_to=None, message_id=None):
        if not to_email:
            return False, "Recipient email is required."

        subject_value = subject or ""
        body_value = body or ""

        try:
            server = self.connect_smtp()
            msg = MIMEText(body_value, "plain", "utf-8")
            msg["From"] = self.gmail_user
            msg["To"] = to_email
            msg["Subject"] = "Re: " + subject_value if not subject_value.startswith("Re:") else subject_value
            msg["Date"] = email.utils.formatdate(localtime=True)
            if in_reply_to:
                msg["In-Reply-To"] = in_reply_to
            if message_id:
                msg["References"] = message_id
            server.send_message(msg)
            server.quit()
            return True, "Email sent successfully"
        except smtplib.SMTPAuthenticationError:
            return False, "Authentication failed. Check your Gmail App Password."
        except smtplib.SMTPException as e:
            return False, "SMTP error: " + str(e)
        except Exception as e:
            return False, "Error: " + str(e)

    def mark_as_read(self, email_id):
        try:
            if not email_id:
                return False
            mail = self.connect_imap()
            mail.select("inbox")
            mail.store(email_id, "+FLAGS", "\\Seen")
            mail.close()
            mail.logout()
            return True
        except Exception as e:
            print(f"Error marking as read: {e}")
            return False

    def stop(self):
        self.running = False
