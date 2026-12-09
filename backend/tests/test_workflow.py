import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import select
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
DATA = tempfile.TemporaryDirectory()
test_database = os.environ.get("TEST_DATABASE_URL")
if test_database and (make_url(test_database).get_backend_name() != "mysql"
                      or not (make_url(test_database).database or "").endswith("_ci")):
    raise RuntimeError("Integration tests require a dedicated MySQL database whose name ends in _ci.")
os.environ["DATABASE_URL"] = test_database or "sqlite:///" + (Path(DATA.name) / "smoke.db").as_posix()
os.environ["SECRET_KEY"] = "a-local-test-secret-for-the-test-suite-only"
os.environ["UPLOAD_DIR"] = str(Path(DATA.name) / "uploads")

from backend.app import app
from backend.campus import new_user
from backend.database.models import Term, User, Version, db


class WorkflowTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        with app.app_context():
            db.session.remove()
            db.engine.dispose()
        DATA.cleanup()

    def setUp(self):
        with app.app_context():
            db.drop_all()
            db.create_all()
            for name, role in (("ops", "admin"), ("staff", "teacher"), ("learner", "student"), ("stranger", "student")):
                db.session.add(new_user({
                    "name": name, "role": role, "email": f"{name}@test.example",
                    "password": "test-password-1234",
                }))
            db.session.commit()
            self.people = {user.name: user.id for user in db.session.scalars(select(User))}
        self.client = app.test_client()
        self.csrf(self.client, "ops", "operations")

    @staticmethod
    def csrf(client, name, portal):
        client.get("/api/session")
        with client.session_transaction() as active:
            csrf = active["csrf"]
        result = client.post("/api/login", json={
            "email": f"{name}@test.example", "password": "test-password-1234", "portal": portal,
        }, headers={"X-CSRF-Token": csrf})
        assert result.status_code == 200, result.get_json()

    def write(self, client, url, payload=None, **kwargs):
        with client.session_transaction() as active:
            csrf = active["csrf"]
        request = client.post(url, headers={"X-CSRF-Token": csrf},
                              **({"json": payload} if payload is not None else kwargs))
        self.assertLess(request.status_code, 300, request.get_json())
        return request.get_json()

    def run_job(self, url, **settings):
        job = self.write(self.client, url + "/jobs", {"limit": 3, **settings})
        internal = app.test_client()
        secret = "test-worker-token-" + "a" * 32
        with patch.dict(os.environ, {"CRON_SECRET": secret}):
            self.assertEqual(internal.post("/api/internal/worker").status_code, 401)
            tick = internal.post("/api/internal/worker", headers={"Authorization": f"Bearer {secret}"})
        self.assertEqual(tick.get_json(), {"ok": True, "activity": "schedule"})
        result = self.client.get(f"{url}/jobs/{job['id']}").get_json()
        self.assertEqual(result["state"], "done", result)
        return result["result"]

    def test_generate_publish_repair_and_materials(self):
        with self.client.get("/") as page:
            self.assertIn(b"/assets/app.js", page.data)
        with self.client.get("/assets/style.css") as css:
            self.assertEqual(css.status_code, 200)
        monday = date.today() - timedelta(days=date.today().weekday()) + timedelta(weeks=1)
        term = self.write(self.client, "/api/terms", {
            "name": "Smoke test term", "starts": monday.isoformat(),
            "ends": (monday + timedelta(days=12)).isoformat(),
        })["term"]
        url = f"/api/term/{term['id']}"
        for code in ("A", "B"):
            self.write(self.client, url + "/catalog/room", {
                "code": code, "name": "Room " + code, "capacity": 45,
                "campus": "North", "building": "Science", "features": "computers,projector",
                "opens": "09:00", "closes": "13:00",
            })
        self.write(self.client, url + "/catalog/section", {
            "code": "CS1", "name": "Algorithms", "department": "Computing",
            "teacher": self.people["staff"], "size": 20, "lectures": 2, "labs": 1,
            "batch": 15, "lab_features": "computers", "group": "CS A",
        })
        self.write(self.client, url + "/enrollments", {"section": "CS1", "user_id": self.people["learner"]})
        plan = self.run_job(url, mode="benchmark")
        self.assertEqual(plan["missing"], [], plan)
        self.assertEqual(plan["assigned"], 4)
        self.assertIn("baseline", plan)

        learner, teacher, stranger = (app.test_client() for _ in range(3))
        self.csrf(learner, "learner", "student")
        self.csrf(teacher, "staff", "teacher")
        self.csrf(stranger, "stranger", "student")
        self.assertIsNone(learner.get(url).get_json()["current"])
        self.assertEqual(learner.post(url + "/jobs", json={"mode": "generate"}).status_code, 403)
        published = self.write(self.client, url + f"/version/{plan['version_id']}/publish", {})
        visible = learner.get(url).get_json()["current"]["entries"]
        self.assertEqual(len(visible), 3)
        self.assertEqual(len(stranger.get(url).get_json()["current"]["entries"]), 0)
        self.assertEqual(len(learner.get("/api/notices").get_json()["notices"]), 1)
        self.assertIn("BEGIN:VEVENT", learner.get(url + "/calendar.ics").get_data(as_text=True))
        self.assertTrue(self.client.get(url + "/insights").get_json()["available"])
        self.assertEqual(learner.get(url + "/electives").get_json()["conflicts"], [])
        forecast = self.write(self.client, url + "/capacity", {"section": "CS1", "size": 51})
        self.assertEqual(forecast["new_batches"], 4)
        self.assertEqual(forecast["lecture_rooms"], [])
        working = self.write(self.client, url + f"/version/{published['id']}/fork", {})
        self.assertNotEqual(working["id"], published["id"])
        self.assertIsNone(working["published"])

        occurrence = visible[0]
        closure_date = occurrence["dates"][0]
        repair = self.run_job(url, mode="repair", closure={
            "room": occurrence["room"], "from": closure_date, "through": closure_date, "reason": "Maintenance",
        })
        self.assertEqual(repair["missing"], [], repair)
        self.assertGreater(repair["assigned"], published["count"])
        self.write(self.client, url + f"/version/{repair['version_id']}/publish", {})
        current = learner.get(url).get_json()["current"]["entries"]
        relocated = next(row for row in current if row.get("origin") == occurrence["key"])
        self.assertNotEqual(relocated["room"], occurrence["room"])
        self.assertEqual(relocated["dates"], [closure_date])
        self.assertEqual(len(learner.get("/api/notices").get_json()["notices"]), 2)
        self.assertEqual(len(stranger.get("/api/notices").get_json()["notices"]), 0)

        from io import BytesIO
        file_data = b"%PDF-1.4\n" + b"x" * 70000
        note = self.write(teacher, url + "/notes", data={
            "title": "Worksheet", "section": "CS1", "body": "Practice exercise", "publish": "1",
            "file": (BytesIO(file_data), "practice.pdf"),
        })
        self.assertEqual(learner.get(url + "/notes").get_json()["notes"][0]["title"], "Worksheet")
        with learner.get(f"/api/files/{note['id']}") as download:
            self.assertEqual(download.status_code, 200)
            self.assertEqual(download.data, file_data)
        self.assertEqual(stranger.get(f"/api/files/{note['id']}").status_code, 404)
        self.assertEqual(stranger.get(url + "/notes").get_json()["notes"], [])
        self.assertEqual(len(learner.get("/api/notices").get_json()["notices"]), 3)

        change = self.write(teacher, url + "/requests", {
            "section": "CS1", "kind": "Makeup class", "body": "Please find a Friday room.",
        })
        self.write(self.client, url + f"/requests/{change['id']}", {
            "state": "approved", "response": "Approved for Friday.",
        })
        self.assertTrue(any("approved" in item["title"] for item in teacher.get("/api/notices").get_json()["notices"]))
        with patch.dict(os.environ, {"CRON_SECRET": "x" * 40}):
            idle = app.test_client().get("/api/internal/worker", headers={"Authorization": "Bearer " + "x" * 40})
        self.assertEqual(idle.get_json(), {"ok": True, "activity": "maintenance"})


if __name__ == "__main__":
    unittest.main()
