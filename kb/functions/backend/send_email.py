# name: send_email
# layer: backend
# purpose: Send a plain-text email over SMTP.
import smtplib
from email.message import EmailMessage
def send_email(host, port, user, pwd, to_addr, subject, body):
    msg = EmailMessage(); msg["From"] = user; msg["To"] = to_addr
    msg["Subject"] = subject; msg.set_content(body)
    with smtplib.SMTP(host, port) as s:
        s.starttls(); s.login(user, pwd); s.send_message(msg)
