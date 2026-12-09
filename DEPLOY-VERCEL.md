# Deploy Interval from one GitHub repository to Vercel

Use a single GitHub repository named **Interval** and import it as a single Vercel project. Vercel serves the frontend, Flask API, and scheduling function on the same HTTPS origin. A managed MySQL service stores the live database. Upstash QStash calls the Vercel scheduling function every two minutes to process queued work. [Vercel Flask deployment](https://vercel.com/docs/frameworks/backend/flask) · [QStash schedules](https://upstash.com/docs/qstash/api-reference/schedules/create-a-schedule)

~~~text
Interval/
├── frontend/          HTML, CSS, and JavaScript
├── backend/           Flask, scheduling, notifications, and database models
│   ├── database/      SQLAlchemy schema
│   ├── ops/           Deployment and database setup commands
│   └── tests/
├── app.py             Vercel entry point
├── requirements.txt   Python dependencies for Vercel and local development
└── vercel.json        Vercel build and function settings
~~~

## 1. Push to GitHub

Create [one GitHub repository](https://github.com/new) named `Interval`. Use Git to push from the project root so its ignore rules exclude the local MySQL installation, database data, and credentials. With no existing remote, run:

~~~sh
git add .
git diff --cached --name-only
git commit -m "Prepare Interval for Vercel"
git branch -M main
git remote add origin https://github.com/YOUR_USERNAME/Interval.git
git push -u origin main
~~~

These are the two folder URLs in that **same** repository. Replace `YOUR_USERNAME` with your GitHub username.

- Frontend · `https://github.com/YOUR_USERNAME/Interval/tree/main/frontend`
- Backend and schema · `https://github.com/YOUR_USERNAME/Interval/tree/main/backend`

Tracked database files define the schema. The live records, uploaded files, SQLite files, `instance/` data, environment variables, and credentials belong on the database or in local or hosting settings. The repository ignores local database files and Vercel environment output.

## 2. Create the hosted MySQL database

For a $0 portfolio deployment, create a [TiDB Cloud Starter instance](https://docs.pingcap.com/tidbcloud/create-tidb-cluster-serverless/) with **MySQL Compatible** mode and a **$0 monthly spending limit**. Choose a database region near the Vercel function region. Create a database named `interval_app` and get its host, port, prefixed username, password, and CA certificate.

Construct a SQLAlchemy URL from the connection fields:

~~~text
mysql+pymysql://MYSQL_USER:URL_ENCODED_PASSWORD@MYSQL_HOST:MYSQL_PORT/interval_app?charset=utf8mb4
~~~

Percent-encode reserved characters in the username or password. The app uses the CA certificate and verifies the server hostname. In TiDB Cloud, select **Connect → Public Endpoint** and download the **CA cert** linked in the connection dialog. [TiDB TLS instructions](https://docs.pingcap.com/tidbcloud/secure-connections-to-serverless-clusters/)

Initialize the managed database and create your first scheduler account from the repository root with Python 3.12:

~~~sh
python -m pip install -r requirements.txt
python -m backend.ops.setup_database
~~~

The setup command prompts for the MySQL URL, local path to the downloaded CA PEM, and administrator credentials. It can also use `DATABASE_URL` and `DB_SSL_CA_PEM` already set in your terminal. Keep your existing local database separate from this hosted schema.

## 3. Import the repository in Vercel

1. Go to [New Vercel Project](https://vercel.com/new) and import `YOUR_USERNAME/Interval`.
2. Set **Root Directory** to the repository root (`.`) and **Framework Preset** to **Flask**. Leave the build command and output directory in the dashboard at their defaults so the repository’s `vercel.json` controls the build. The build stages CDN assets from `frontend/assets/`.
3. Add these **Production** environment variables before deploying. Use separate database credentials for preview deployments if you enable those.

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | The SQLAlchemy MySQL URL from step 2 |
| `DB_SSL_CA_PEM` | The full text of the CA PEM, including its begin and end lines |
| `SECRET_KEY` | A random value at least 32 characters long |
| `CRON_SECRET` | A separate random value at least 32 characters long |
| `CAMPUS_TZ` | Campus timezone, for example `Asia/Kolkata` |
| `APP_ORIGIN` | Your production HTTPS URL, for example `https://your-interval.vercel.app` |
| Optional email | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, and `SMTP_FROM` |

To generate each secret, run `python -c "import secrets; print(secrets.token_urlsafe(48))"` locally. Keep the values in Vercel environment settings. If Vercel assigns a different production domain, update `APP_ORIGIN` and redeploy. [GitHub integration](https://vercel.com/docs/git/vercel-for-github) · [Vercel environment variables](https://vercel.com/docs/environment-variables)

## 4. Turn on scheduling and reminders

Once the production URL is accessible, open [Upstash QStash](https://upstash.com/qstash) and copy a QStash token. From the repository root run:

~~~sh
python -m backend.ops.configure_qstash
~~~

Enter your production HTTPS URL, the same `CRON_SECRET` used in Vercel, and the QStash token. The script registers a two-minute schedule. The authenticated route claims one scheduling job per call. When the queue is idle, it processes reminders and email deliveries. The baseline cadence is 720 requests per day before retries. Check your plan’s limits and QStash delivery logs. A Vercel Pro team can alternatively configure `{"path": "/api/internal/worker", "schedule": "*/2 * * * *"}` in `vercel.json` under `crons` and use the same `CRON_SECRET`. Use one trigger. [QStash plan limits](https://upstash.com/pricing/qstash) · [Vercel Cron frequencies and secret](https://vercel.com/i/event-driven-architecture)

## 5. Check the live site

- Open `https://YOUR-APP.vercel.app/health`. Expect `{"database":"mysql","status":"ok"}`.
- Open the production URL, select **Scheduler**, and sign in with the account you created.
- Add a term, room, teacher, and section. Click **Generate timetable**, wait for a worker tick, review the draft, and publish.
- Check the teacher and student portals and publish a private note attachment. Hosted attachments are capped at 3 MB and stored in MySQL. Add a separate private object store if your campus needs larger files.
- If a run stays queued, check QStash delivery and Vercel function logs. An unauthorized response indicates a missing or mismatched `CRON_SECRET`. If the app needs jobs longer than your Vercel function limit, run the existing Flask worker from the same repository on a continuously running compute service and disable the HTTP trigger.
