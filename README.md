# Interval

Interval is a campus scheduling app with a Flask backend, a MySQL database, and an interactive JavaScript timetable. The allocation board charts each room against a day’s hours. Teachers and students see the same published schedule through separate portals.

Follow the [Vercel deployment guide](DEPLOY-VERCEL.md) to push the entire project as one GitHub repository, connect managed MySQL, and turn on scheduled jobs and reminders.

| Path | Responsibility |
| --- | --- |
| `frontend/` | HTML, CSS, and JavaScript for the timetable and portals |
| `backend/` | Flask API, database schema, OR-Tools scheduler, worker, and tests |
| `app.py` and `vercel.json` | Vercel entry point and deployment settings |
| `.github/workflows/ci.yml` | Integration tests against MySQL |

## Run locally

Use Python 3.12. Start in the repository root and install dependencies. The local MySQL configuration uses the same Python API and worker as the deployed stack.

~~~sh
python -m venv .venv
# Activate the environment, then run:
python -m pip install -r backend/requirements.txt
python -m flask --app backend.app init-db
python -m flask --app backend.app create-admin
python -m flask --app backend.app seed-sample  # optional
python -m flask --app backend.app run
~~~

In a second terminal with the same environment, run `python -m flask --app backend.app worker` from the repository root. For MySQL, set `DATABASE_URL` to a SQLAlchemy `mysql+pymysql` URL, or set `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, and `MYSQL_PASSWORD`. Also set `SECRET_KEY`. A managed MySQL service that supplies a CA certificate can use `DB_SSL_CA` with hostname verification. For local development without a database URL, the app uses SQLite in the ignored `instance/` directory.

On the Windows workspace with a provisioned local MySQL instance, source the ignored connection settings from the repository root with `. .\instance\local-env.ps1` before running the Flask commands. This connects to the existing local database on port 3316. If the local server has stopped, run `.\backend\ops\start_local_mysql.ps1` from the repository root. The Vercel deployment uses a separate managed MySQL database.

## Scheduling workflow

- Enter room availability, equipment, campus, and seat counts. Define lecture frequency, lab length, lab batch limits, and teachers on each section. Copy the catalog when starting a new term.
- Enroll students in sections. Personal schedules and student conflicts use these enrollments. Cohort labels reserve time conservatively for classes with the same cohort. Lab batches divide the ordered section roster using the configured batch size.
- Run the scheduler. Hard rules cover rooms, staff, cohorts, enrolled students, weekly patterns, holidays, room closures, and inter-campus travel. Soft costs reflect seat fit and time-of-day preferences. Unassigned sessions stay visible in the draft.
- Inspect or drag a class, look for legal placements, or search a short swap chain for an unassigned class. Every publication runs an independent constraint check. Request approvals record decisions. Apply the corresponding timetable change through the draft and publish flow.
- Preview a dated room closure. The worker retains unaffected occurrences and repairs the affected ones. Publishing the repair saves the closure and creates notifications for changed personal timetables.
- Use Scheduling Lab to compare CP-SAT with the greedy baseline or estimate resilience to closures. The worker can return the greedy draft for review when CP-SAT times out. Runs over 150 meeting requirements shortlist placements to control model size. Insights includes seat fit, timetable burden by cohort, elective demand, and a capacity forecast.
- Teachers can publish notes and private PDF, DOCX, or PPTX attachments stored in the database. The student and teacher portals support calendar file downloads, requests, and notification preferences.

### CSV examples

Rooms

~~~csv
code,name,campus,building,floor,capacity,features,days,opens,closes
L301,Networks Lab,North,Innovation Centre,3,42,"computers,projector,step-free","0,1,2,3,4",08:00,18:00
~~~

Sections

~~~csv
code,name,department,teacher,lab_staff,group,size,lectures,lecture_length,labs,lab_length,batch,features,lab_features,pattern
CS312,Computer Networks,Computing,2,,CS Year 3,80,2,60,1,120,40,projector,computers,weekly
~~~

Enrollments

~~~csv
code,user_id
CS312,8
~~~

Teacher and student numeric IDs appear in Campus Setup. CSV validation previews the write and rolls it back. Importing applies the rows in one database transaction.

## Verification

~~~sh
node --check frontend/assets/app.js
node --check frontend/assets/actions.js
python -m unittest discover -s backend/tests -v
~~~

Set `TEST_DATABASE_URL` to run the workflow test against MySQL. Use a dedicated schema with a name ending in `_ci` because the test rebuilds its tables. Without this variable the test uses a temporary SQLite database. Browser push, campus SSO, exam scheduling, live calendar subscriptions, student room reservations, and step-free route directions are future extensions. The app provides one-time calendar exports.
