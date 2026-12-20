
import os
import csv
import io
import hmac
import smtplib
import ssl
import json
import urllib.request

from datetime import datetime, timezone, timedelta
from email.message import EmailMessage

from flask import Flask, request, jsonify
from flask_cors import CORS
from flask_sqlalchemy import SQLAlchemy
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)

url = os.getenv("DATABASE_URL", "sqlite:///emailpro.db")

if url.startswith("postgresql://"):
    url = url.replace(
        "postgresql://",
        "postgresql+psycopg://",
        1
    )

app.config["SQLALCHEMY_DATABASE_URI"] = url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)

CORS(
    app,
    origins=[
        x.strip()
        for x in os.getenv(
            "CORS_ORIGINS",
            "http://localhost:3000"
        ).split(",")
    ]
)


# =========================
# DATABASE MODELS
# =========================

class Recipient(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(
        db.String(320),
        unique=True,
        nullable=False,
        index=True
    )
    name = db.Column(db.String(200), default="")
    suppressed = db.Column(db.Boolean, default=False)


class Campaign(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    subject = db.Column(db.String(500), nullable=False)
    body_text = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(30), default="draft")
    created_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc)
    )


class Template(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    subject = db.Column(db.String(500), nullable=False)
    body_text = db.Column(db.Text, nullable=False)


class CampaignRecipient(db.Model):
    campaign_id = db.Column(
        db.Integer,
        db.ForeignKey("campaign.id", ondelete="CASCADE"),
        primary_key=True
    )
    recipient_id = db.Column(
        db.Integer,
        db.ForeignKey("recipient.id", ondelete="CASCADE"),
        primary_key=True
    )


class EmailJob(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    campaign_id = db.Column(
        db.Integer,
        db.ForeignKey("campaign.id"),
        nullable=False
    )
    recipient_id = db.Column(
        db.Integer,
        db.ForeignKey("recipient.id"),
        nullable=False
    )
    status = db.Column(
        db.String(20),
        default="queued",
        index=True
    )
    attempts = db.Column(db.Integer, default=0)
    last_error = db.Column(db.Text, default="")
    sent_at = db.Column(db.DateTime, nullable=True)

    __table_args__ = (
        db.UniqueConstraint(
            "campaign_id",
            "recipient_id"
        ),
    )


with app.app_context():
    db.create_all()


# =========================
# GMAIL SMTP SETTINGS
# =========================

def smtp_settings():
    required = [
        "MAIL_USERNAME",
        "MAIL_PASSWORD"
    ]

    missing = [
        key for key in required
        if not os.getenv(key)
    ]

    if missing:
        raise RuntimeError(
            "Missing Gmail SMTP settings: "
            + ", ".join(missing)
        )

    return {
        "host": os.getenv(
            "MAIL_SERVER",
            "smtp.gmail.com"
        ),
        "port": int(
            os.getenv("MAIL_PORT", "587")
        ),
        "username": os.environ["MAIL_USERNAME"],
        "password": os.environ["MAIL_PASSWORD"],
        "sender": os.getenv(
            "MAIL_DEFAULT_SENDER"
        ) or os.environ["MAIL_USERNAME"],
    }


# =========================
# SEND EMAIL
# =========================

def send_message(to_email, subject, body):
    cfg = smtp_settings()

    msg = EmailMessage()
    msg["From"] = cfg["sender"]
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)

    context = ssl.create_default_context()

    if cfg["port"] == 465:
        with smtplib.SMTP_SSL(
            cfg["host"],
            cfg["port"],
            context=context,
            timeout=30
        ) as server:

            server.login(
                cfg["username"],
                cfg["password"]
            )

            server.send_message(msg)

    else:
        with smtplib.SMTP(
            cfg["host"],
            cfg["port"],
            timeout=30
        ) as server:

            server.ehlo()
            server.starttls(context=context)
            server.ehlo()

            server.login(
                cfg["username"],
                cfg["password"]
            )

            server.send_message(msg)


# =========================
# SLACK NOTIFICATIONS
# =========================

def send_slack_notification(message):
    webhook_url = os.getenv(
        "SLACK_WEBHOOK_URL",
        ""
    ).strip()

    if not webhook_url:
        app.logger.warning(
            "Slack webhook is not configured"
        )
        return False

    try:
        payload = json.dumps({
            "text": message
        }).encode("utf-8")

        req = urllib.request.Request(
            webhook_url,
            data=payload,
            headers={
                "Content-Type": "application/json"
            },
            method="POST"
        )

        with urllib.request.urlopen(
            req,
            timeout=10
        ) as response:

            if response.status != 200:
                raise RuntimeError(
                    f"Slack returned HTTP {response.status}"
                )

        app.logger.info(
            "Slack notification sent successfully"
        )

        return True

    except Exception:
        app.logger.exception(
            "Slack notification failed"
        )

        return False


# =========================
# TEMPLATE RENDERING
# =========================

def render_template(value, recipient):
    return (
        (value or "")
        .replace(
            "{{name}}",
            recipient.name or ""
        )
        .replace(
            "{{email}}",
            recipient.email
        )
    )


# =========================
# API AUTHENTICATION
# =========================

@app.before_request
def auth():
    if (
        request.endpoint == "health"
        or request.method == "OPTIONS"
    ):
        return

    expected = os.getenv(
        "ADMIN_API_TOKEN",
        ""
    )

    supplied = request.headers.get(
        "Authorization",
        ""
    )

    supplied = (
        supplied[7:]
        if supplied.startswith("Bearer ")
        else ""
    )

    if (
        not expected
        or not hmac.compare_digest(
            supplied,
            expected
        )
    ):
        return jsonify(
            error=(
                "Unauthorized; configure "
                "ADMIN_API_TOKEN and send Bearer token"
            )
        ), 401


# =========================
# HEALTH CHECK
# =========================

@app.get("/api/health")
def health():
    return jsonify(
        ok=True,
        service="EmailPro"
    )


# =========================
# TEST EMAIL
# =========================

@app.post("/api/email/test")
def email_test():
    d = request.get_json() or {}

    to = (d.get("to") or "").strip()

    if "@" not in to:
        return jsonify(
            error="Enter a valid test recipient email address"
        ), 400

    try:
        send_message(
            to,
            "EmailPro Gmail SMTP test",
            (
                "Your Gmail SMTP connection is working. "
                "This is a test message from EmailPro."
            )
        )

        return jsonify(
            ok=True,
            message="Test email accepted by Gmail SMTP"
        )

    except Exception as e:
        app.logger.exception(
            "SMTP test failed"
        )

        return jsonify(
            error="SMTP test failed: " + str(e)
        ), 502


# =========================
# DASHBOARD SUMMARY
# =========================

@app.get("/api/dashboard/summary")
def summary():
    return jsonify(
        recipients=Recipient.query.count(),
        campaigns=Campaign.query.count(),
        queued=EmailJob.query.filter_by(
            status="queued"
        ).count(),
        sent=EmailJob.query.filter_by(
            status="sent"
        ).count(),
        failed=EmailJob.query.filter_by(
            status="failed"
        ).count()
    )


# =========================
# RECIPIENTS
# =========================

@app.get("/api/recipients")
def recipients():
    return jsonify([
        {
            "id": r.id,
            "email": r.email,
            "name": r.name,
            "suppressed": r.suppressed
        }
        for r in Recipient.query.order_by(
            Recipient.id.desc()
        ).limit(500)
    ])


# =========================
# IMPORT RECIPIENTS
# =========================

@app.post("/api/recipients/import")
def import_csv():
    f = request.files.get("file")

    if not f:
        return jsonify(
            error="Upload CSV in multipart field file"
        ), 400

    try:
        rd = csv.DictReader(
            io.StringIO(
                f.read().decode("utf-8-sig")
            )
        )

    except UnicodeDecodeError:
        return jsonify(
            error="CSV must be UTF-8"
        ), 400

    if (
        not rd.fieldnames
        or "email" not in [
            x.strip().lower()
            for x in rd.fieldnames
        ]
    ):
        return jsonify(
            error="CSV needs email column"
        ), 400

    cols = {
        x.strip().lower(): x
        for x in rd.fieldnames
    }

    added = 0
    dupes = 0
    invalid = 0

    for row in rd:
        email = (
            row.get(cols["email"]) or ""
        ).strip().lower()

        name = (
            row.get(cols.get("name", "")) or ""
        ).strip() if "name" in cols else ""

        if (
            "@" not in email
            or "." not in email.rsplit("@", 1)[-1]
        ):
            invalid += 1
            continue

        if Recipient.query.filter_by(
            email=email
        ).first():
            dupes += 1
            continue

        db.session.add(
            Recipient(
                email=email,
                name=name
            )
        )

        added += 1

    db.session.commit()

    return jsonify(
        added=added,
        duplicates=dupes,
        invalid=invalid
    )


# =========================
# CAMPAIGNS
# =========================

@app.route(
    "/api/campaigns",
    methods=["GET", "POST"]
)
def campaigns():

    if request.method == "GET":
        return jsonify([
            {
                "id": c.id,
                "name": c.name,
                "subject": c.subject,
                "status": c.status
            }
            for c in Campaign.query.order_by(
                Campaign.id.desc()
            ).all()
        ])

    d = request.get_json() or {}

    if not all(
        str(d.get(k, "")).strip()
        for k in (
            "name",
            "subject",
            "body_text"
        )
    ):
        return jsonify(
            error="name, subject and body_text required"
        ), 400

    c = Campaign(
        name=d["name"],
        subject=d["subject"],
        body_text=d["body_text"]
    )

    db.session.add(c)
    db.session.commit()

    return jsonify(
        id=c.id,
        status=c.status
    ), 201


# =========================
# ASSIGN RECIPIENTS
# =========================

@app.post("/api/campaigns/<int:cid>/recipients")
def assign(cid):

    if not db.session.get(Campaign, cid):
        return jsonify(
            error="Campaign not found"
        ), 404

    for rid in (
        request.get_json() or {}
    ).get("recipient_ids", []):

        r = db.session.get(
            Recipient,
            rid
        )

        if (
            r
            and not r.suppressed
            and not db.session.get(
                CampaignRecipient,
                (cid, rid)
            )
        ):
            db.session.add(
                CampaignRecipient(
                    campaign_id=cid,
                    recipient_id=rid
                )
            )

    db.session.commit()

    return jsonify(ok=True)


# =========================
# QUEUE CAMPAIGN
# =========================

@app.post("/api/campaigns/<int:cid>/queue")
def queue(cid):

    c = db.session.get(
        Campaign,
        cid
    )

    if not c:
        return jsonify(
            error="Campaign not found"
        ), 404

    for link in CampaignRecipient.query.filter_by(
        campaign_id=cid
    ):

        if not EmailJob.query.filter_by(
            campaign_id=cid,
            recipient_id=link.recipient_id
        ).first():

            db.session.add(
                EmailJob(
                    campaign_id=cid,
                    recipient_id=link.recipient_id
                )
            )

    c.status = "queued"

    db.session.commit()

    return jsonify(
        queued_jobs=EmailJob.query.filter_by(
            campaign_id=cid
        ).count()
    )


# =========================
# TEMPLATES
# =========================

@app.route(
    "/api/templates",
    methods=["GET", "POST"]
)
def templates():

    if request.method == "GET":
        return jsonify([
            {
                "id": t.id,
                "name": t.name,
                "subject": t.subject,
                "body_text": t.body_text
            }
            for t in Template.query.all()
        ])

    d = request.get_json() or {}

    if not all(
        str(d.get(k, "")).strip()
        for k in (
            "name",
            "subject",
            "body_text"
        )
    ):
        return jsonify(
            error="name, subject and body_text required"
        ), 400

    t = Template(
        name=d["name"],
        subject=d["subject"],
        body_text=d["body_text"]
    )

    db.session.add(t)
    db.session.commit()

    return jsonify(
        id=t.id
    ), 201


# =========================
# START FLASK
# =========================

if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", "8000"))
    )
