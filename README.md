# EmailPro — Full-stack email campaign workspace

EmailPro is a starter project with a Flask/Python API, a Next.js dashboard, SQLite support for local development, and a basic queue/worker scaffold. The frontend includes Dashboard, Templates, Campaign, and Recipients pages with a shared navy sidebar and responsive styling. Campaign jobs can be delivered through Gmail SMTP by running the included worker.

> **Important:** This repository is intended for controlled testing, not high-volume or production bulk email. Gmail SMTP delivery is implemented, but campaign pause/resume, template edit/delete, unsubscribe management, bounce/complaint processing, and production-grade authentication are not implemented. Only send to recipients who have explicitly agreed to receive your messages.

## 1. Project structure

```text
emailpro_bundle/
├── backend/
│   ├── app.py                 # Flask API and database models
│   ├── worker.py              # Gmail SMTP queue delivery worker
│   ├── requirements.txt
│   ├── .env.example
│   └── Dockerfile
├── frontend/
│   ├── app/
│   │   ├── page.tsx           # Dashboard
│   │   ├── templates/page.tsx  # Template list and create modal
│   │   ├── campaigns/page.tsx  # CSV upload and campaign queue flow
│   │   ├── recipients/page.tsx # Recipient list
│   │   ├── components/Shell.tsx
│   │   └── globals.css
│   ├── package.json
│   └── .env.local.example
└── README.md
```

## 2. Requirements

- Python 3.14 (the project was supplied as a Python 3.14 project)
- Node.js 20.9 or newer and npm
- Windows PowerShell, Windows CMD, macOS, or Linux terminal

Check versions:

```bash
python --version
node --version
npm --version
```

On Windows, use `py -3.14` in place of `python` if the Python launcher is installed.

## 3. Configure and start the backend

Open a terminal at the project root, then run:

### Windows PowerShell

```powershell
cd backend
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

If PowerShell blocks virtual-environment activation, either use Windows CMD activation (`.venv\Scripts\activate.bat`) or allow activation for the current PowerShell process with `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`.

### Windows CMD

```cmd
cd backend
py -3.14 -m venv .venv
.venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
copy .env.example .env
```

### macOS / Linux

```bash
cd backend
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
```

Edit `backend/.env`. At minimum, replace the example values for `SECRET_KEY` and `ADMIN_API_TOKEN`. For local development, SQLite is preconfigured:

```dotenv
DATABASE_URL=sqlite:///emailpro.db
ADMIN_API_TOKEN=replace-this-with-a-long-random-token
CORS_ORIGINS=http://localhost:3000
```

Keep the `.env` file private. Do not commit it or put secrets in `frontend/.env.local` or any `NEXT_PUBLIC_` variable. The frontend sends the admin token as a Bearer token to the API; the dashboard asks for it when you first open the app.

Start the API from the `backend` directory while the virtual environment is active:

```bash
python app.py
```

The API listens on `http://localhost:8000` by default. Check that it is running by opening:

```text
http://localhost:8000/api/health
```

The health endpoint is public. Other API endpoints require the configured admin token.

## 4. Configure and start the frontend

Open a **second** terminal at the project root:

```bash
cd frontend
```

Create the local environment file:

- Windows PowerShell: `Copy-Item .env.local.example .env.local`
- Windows CMD: `copy .env.local.example .env.local`
- macOS/Linux: `cp .env.local.example .env.local`

The default value is suitable for local development:

```dotenv
NEXT_PUBLIC_API_URL=http://localhost:8000
```

Install packages and start Next.js:

```bash
npm install
npm run dev
```

Open **http://localhost:3000**. On the Dashboard, enter the same `ADMIN_API_TOKEN` value configured in `backend/.env`, then select **Connect**. The token is stored in the browser's session storage for the current tab session.

## 5. Using the application

### Dashboard

Displays live counts returned by `/api/dashboard/summary`: recipients, campaigns, queued jobs, sent jobs, and failed jobs. These are database counts, not fabricated sample metrics.

### Templates

To create a template, enter a subject and body and select **Create**. The app automatically uses the subject as the template name required by the API. If creation fails, confirm that the backend is running and that you connected on the Dashboard using the same `ADMIN_API_TOKEN` configured in `backend/.env`.


Open **Templates**, select **Create Template**, and enter a template name, subject, and body. Template placeholders such as `{{name}}` can be stored in the body. The current API supports listing and creating templates only; editing and deleting templates are not available.

### Recipients

The Recipients page lists imported contacts. CSV files must be UTF-8 and contain an `email` column; an optional `name` column is also supported. Example:

```csv
email,name
alex@example.com,Alex
sam@example.com,Sam
```

Only import contacts who have given appropriate permission to receive your messages. The API skips duplicate addresses and reports invalid rows.

### Campaign

1. Choose a CSV file and upload it.
2. Select a saved template and optionally enter a campaign name.
3. Select **Start Campaign** to create the campaign, associate the currently loaded recipients, and create queued email jobs.
4. Select **Status** to refresh the aggregate sent, queued, and failed job counts.

Starting a campaign queues email jobs. The separate Gmail SMTP worker delivers queued jobs. A job is counted as sent only after Gmail accepts it; this does not guarantee inbox placement.

## 6. Configure Gmail SMTP

1. Enable 2-Step Verification on the Google account that will send mail.
2. Create a Google App Password from <https://myaccount.google.com/apppasswords>. Use the 16-character App Password, not your normal Gmail password.
3. Copy `backend/.env.example` to `backend/.env` and set `MAIL_USERNAME` to your full Gmail address, `MAIL_PASSWORD` to the App Password, and `MAIL_DEFAULT_SENDER` to that same Gmail address. Keep `.env` private and never commit it.
4. Keep `MAIL_SERVER=smtp.gmail.com`, `MAIL_PORT=587`, and `MAIL_USE_TLS=true`. Port 587 uses STARTTLS.
5. Set `EMAIL_SEND_DELAY_SECONDS=10` and `DAILY_SEND_LIMIT=25` for cautious testing.

Google SMTP reference: <https://developers.google.com/workspace/gmail/imap/imap-smtp>. Google documents `smtp.gmail.com` on port 587 with STARTTLS (or port 465 with implicit TLS). App passwords require 2-Step Verification and may be unavailable for some managed accounts.

## 7. Run the Gmail SMTP worker

Keep the Flask API running in one terminal. Open another terminal, activate the same backend virtual environment, and run:

```bash
cd backend
python worker.py
```

Leave this worker running while campaigns are sending. It polls queued jobs, personalizes `{{name}}` and `{{email}}`, sends through Gmail SMTP, records sent/failed status, and retries failures up to `MAX_RETRIES`. Stop it with `Ctrl+C`. For local testing, use a small CSV containing only addresses you control and send only to people who agreed to receive the messages.

You can test SMTP credentials before launching a campaign with `POST /api/email/test` using JSON `{ "to": "your-test-address@example.com" }` and the normal Bearer API token.

## 8. API overview

All endpoints except `GET /api/health` require this header:

```http
Authorization: Bearer YOUR_ADMIN_API_TOKEN
```

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/health` | Health check; no token required |
| POST | `/api/email/test` | Send a test email through configured Gmail SMTP |
| GET | `/api/dashboard/summary` | Aggregate recipient, campaign, and job counts |
| GET | `/api/recipients` | List up to 500 recipients |
| POST | `/api/recipients/import` | Import a CSV as multipart field `file` |
| GET | `/api/templates` | List templates |
| POST | `/api/templates` | Create a template |
| GET | `/api/campaigns` | List campaigns |
| POST | `/api/campaigns` | Create a campaign |
| POST | `/api/campaigns/{id}/recipients` | Associate recipient IDs with a campaign |
| POST | `/api/campaigns/{id}/queue` | Create queued email jobs for campaign recipients |

## 9. Build the frontend for production

From `frontend/`:

```bash
npm run build
npm run start
```

Set `NEXT_PUBLIC_API_URL` to the public HTTPS URL of the deployed backend before building. Configure the backend's `CORS_ORIGINS` to the exact frontend origin. Use a production WSGI server such as Gunicorn for the Flask API rather than the development server.

The backend Dockerfile is provided as a starting point. Deploy the API and the Gmail SMTP worker as separate processes. Use a managed database, HTTPS, backups, logging, monitoring, and a secrets manager.

## 10. Troubleshooting

- **401 Unauthorized:** Confirm that the Dashboard token exactly matches `ADMIN_API_TOKEN` in `backend/.env`, and restart the backend after changing `.env`.
- **Failed to fetch / network error:** Confirm the backend is running on port 8000 and `NEXT_PUBLIC_API_URL` is correct. Restart Next.js after editing `.env.local`.
- **CORS error:** Add the exact frontend origin (normally `http://localhost:3000`) to `CORS_ORIGINS`, then restart the backend.
- **No templates in Campaign:** Create a template first on the Templates page.
- **CSV rejected:** Save the file as UTF-8 and include a header named `email`; `name` is optional.
- **Port already in use:** Stop the other process or change the backend `PORT` environment variable. If changing the frontend port, update `CORS_ORIGINS` to match.

## 11. Before production use

Before enabling real email delivery, implement and test a durable queue consumer with safe concurrent job claiming, retries and idempotency; recipient consent and unsubscribe/suppression workflows; bounce and complaint processing; rate limits and timezone-aware quotas; template rendering and validation; audit logging; database migrations; and secure server-side authentication. Test with a small list of addresses you control. Never send unsolicited bulk email.
