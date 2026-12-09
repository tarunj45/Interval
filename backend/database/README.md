# Interval database

`models.py` defines the relational schema for terms, rooms, sections, enrollments, timetable versions, jobs, notifications, and private note attachments.

Run `python -m flask --app backend.app init-db` from the repository root with the target connection configured. It creates missing tables. Use a versioned migration when changing an existing table in future releases.

The live MySQL service stores rows and file contents outside Git. See the [Vercel deployment guide](../../DEPLOY-VERCEL.md) to provision the production schema.
