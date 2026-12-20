
"""EmailPro SMTP queue worker with one Slack summary per completed batch."""

import os
import time
import logging

from datetime import datetime, timezone, timedelta

from app import (
    app,
    db,
    EmailJob,
    Campaign,
    Recipient,
    send_message,
    render_template,
    send_slack_notification,
)


logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(message)s",
)

log = logging.getLogger("emailpro.worker")


# =====================================================
# BATCH COUNTERS
# =====================================================

batch_active = False
successful_count = 0
failed_count = 0


# =====================================================
# PROCESS ONE EMAIL JOB
# =====================================================

def process_one():
    global successful_count, failed_count

    with app.app_context():

        job = (
            EmailJob.query
            .filter_by(status="queued")
            .order_by(EmailJob.id.asc())
            .first()
        )

        if not job:
            return False

        log.info("Picked up job %s", job.id)

        campaign = db.session.get(
            Campaign,
            job.campaign_id,
        )

        recipient = db.session.get(
            Recipient,
            job.recipient_id,
        )

        # ---------------------------------------------
        # Validate campaign and recipient
        # ---------------------------------------------

        if (
            not campaign
            or not recipient
            or recipient.suppressed
        ):
            job.status = "failed"

            job.last_error = (
                "Campaign/recipient missing "
                "or recipient suppressed"
            )

            db.session.commit()

            failed_count += 1

            log.error(
                "Job %s rejected: %s",
                job.id,
                job.last_error,
            )

            return True

        # ---------------------------------------------
        # Mark job as sending
        # ---------------------------------------------

        job.status = "sending"
        job.attempts = (job.attempts or 0) + 1

        db.session.commit()

        log.info(
            "Sending job %s to %s",
            job.id,
            recipient.email,
        )

        # ---------------------------------------------
        # Send email
        # ---------------------------------------------

        try:
            subject = render_template(
                campaign.subject,
                recipient,
            )

            body = render_template(
                campaign.body_text,
                recipient,
            )

            send_message(
                recipient.email,
                subject,
                body,
            )

            # Mark email as successfully sent

            job.status = "sent"
            job.last_error = ""

            job.sent_at = datetime.now(timezone.utc)

            # Update campaign status if every job is sent

            remaining_jobs = EmailJob.query.filter(
                EmailJob.campaign_id == campaign.id,
                EmailJob.status != "sent",
                EmailJob.id != job.id,
            ).count()

            if remaining_jobs == 0:
                campaign.status = "sent"

            db.session.commit()

            # Count successful email only after DB commit

            successful_count += 1

            log.info(
                "SUCCESS: Job %s sent to %s",
                job.id,
                recipient.email,
            )

        except Exception as exc:

            max_retries = int(
                os.getenv("MAX_RETRIES", "3")
            )

            job.last_error = str(exc)[:2000]

            if job.attempts < max_retries:
                job.status = "queued"
            else:
                job.status = "failed"
                campaign.status = "failed"

            db.session.commit()

            log.exception(
                "FAILED: Job %s, attempt %s, status %s",
                job.id,
                job.attempts,
                job.status,
            )

            # Count only permanently failed emails.
            # A retryable email is not counted as failed yet.

            if job.status == "failed":
                failed_count += 1

        return True


# =====================================================
# SEND ONE FINAL BATCH REPORT
# =====================================================

def send_batch_report():
    global batch_active
    global successful_count
    global failed_count

    if not batch_active:
        return

    with app.app_context():

        queued_count = EmailJob.query.filter_by(
            status="queued"
        ).count()

        sending_count = EmailJob.query.filter_by(
            status="sending"
        ).count()

        # Do not send a report while jobs remain.

        if queued_count > 0 or sending_count > 0:
            return

        total_processed = successful_count + failed_count

        # Do not send an empty report.

        if total_processed == 0:
            batch_active = False
            return

        sender = (
            os.getenv("MAIL_DEFAULT_SENDER", "").strip()
            or os.getenv("MAIL_USERNAME", "").strip()
        )

        report_date = datetime.now().strftime("%Y-%m-%d")

        message = (
            f"Daily email sending completed — {report_date}\n"
            f"Sender:{sender}\n"
            f"Successful: {successful_count}\n"
            f"Failed: {failed_count}\n"
            f"Total processed: {total_processed}"
        )

        log.info("Sending final Slack batch report.")

        # Slack notification is sent only here.

        try:
            result = send_slack_notification(message)

            if result:
                log.info("Final Slack report sent successfully.")

                # Reset counters only after Slack succeeds.

                successful_count = 0
                failed_count = 0
                batch_active = False

            else:
                log.error(
                    "Slack report failed. Will retry later."
                )

        except Exception:
            log.exception(
                "Slack report error. Will retry later."
            )


# =====================================================
# MAIN WORKER
# =====================================================

def main():
    global batch_active

    delay = max(
        1,
        int(os.getenv("EMAIL_SEND_DELAY_SECONDS", "60")),
    )

    daily_limit = max(
        1,
        int(os.getenv("DAILY_SEND_LIMIT", "100")),
    )

    # ---------------------------------------------
    # Startup database checks
    # ---------------------------------------------

    with app.app_context():

        log.info("Database: %s", db.engine.url)

        # Recover jobs left in sending state.
        # WARNING: A recovered job may be duplicated if
        # SMTP accepted it before the previous crash.

        recovered = EmailJob.query.filter_by(
            status="sending"
        ).update({
            "status": "queued"
        })

        db.session.commit()

        if recovered:
            log.warning(
                "Recovered %s interrupted jobs.",
                recovered,
            )

        queued = EmailJob.query.filter_by(
            status="queued"
        ).count()

        if queued > 0:
            batch_active = True

        log.info("Queued jobs at startup: %s", queued)

    log.info(
        "EmailPro worker started; delay=%ss daily_limit=%s",
        delay,
        daily_limit,
    )

    # ---------------------------------------------
    # Worker loop
    # ---------------------------------------------

    while True:

        try:
            with app.app_context():

                queued_count = EmailJob.query.filter_by(
                    status="queued"
                ).count()

                sending_count = EmailJob.query.filter_by(
                    status="sending"
                ).count()

                since = (
                    datetime.now(timezone.utc)
                    - timedelta(days=1)
                )

                sent_today = EmailJob.query.filter(
                    EmailJob.status == "sent",
                    EmailJob.sent_at >= since,
                ).count()

            # Start tracking a batch whenever queued work exists.

            if queued_count > 0:
                batch_active = True

            # -------------------------------------
            # Daily sending limit
            # -------------------------------------

            if sent_today >= daily_limit and queued_count > 0:

                log.warning(
                    "Daily send limit reached. "
                    "Waiting 5 minutes."
                )

                time.sleep(300)
                continue

            # -------------------------------------
            # Process queued emails
            # -------------------------------------

            if queued_count > 0:

                process_one()

                time.sleep(delay)
                continue

            # -------------------------------------
            # Check whether the batch is complete
            # -------------------------------------

            if batch_active and sending_count == 0:

                send_batch_report()

            # Wait before checking again.

            time.sleep(3)

        except Exception:

            log.exception(
                "Worker loop error. Retrying in 10 seconds."
            )

            # Do not send individual Slack error messages.

            time.sleep(10)


# =====================================================
# START WORKER
# =====================================================

if __name__ == "__main__":
    main()
