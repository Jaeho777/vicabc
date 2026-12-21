"""Concurrent registration must not exceed the last available student seat."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from support.school import isolated_app, user

from app.extensions import db
from app.models import (
    User,
)
from app.models.school import (
    Membership,
)
from app.services.school_accounts import (
    add_account,
    create_organization,
)


class SchoolConcurrencyTests(unittest.TestCase):
    def test_only_one_registration_claims_the_last_student_seat(self):
        with tempfile.TemporaryDirectory(prefix="vic-school-concurrency-") as folder:
            app = isolated_app("sqlite:///" + folder + "/test.sqlite3")
            with app.app_context():
                db.create_all()
                administrator = user("concurrent-admin", True)
                owner = user("concurrent-master")
                org = create_organization(
                    administrator, "동시 등록", "group", "class1", owner
                )
                org.student_limit = 1
                db.session.commit()
                owner_id, org_id = owner.id, org.id
            barrier = Barrier(2)

            def register(index):
                with app.app_context():
                    actor = db.session.get(User, owner_id)
                    barrier.wait(timeout=5)
                    try:
                        add_account(
                            actor,
                            org_id,
                            f"concurrent-{index}",
                            "동시 학생",
                            "1234",
                            "student",
                            grade="초등:1",
                            phone="01000000000",
                        )
                        db.session.commit()
                        return True
                    except ValueError:
                        db.session.rollback()
                        return False
                    finally:
                        db.session.remove()

            with ThreadPoolExecutor(max_workers=2) as executor:
                results = list(executor.map(register, [1, 2]))
            self.assertEqual(sorted(results), [False, True])
            with app.app_context():
                self.assertEqual(
                    Membership.query.filter_by(
                        organization_id=org_id, role="student"
                    ).count(),
                    1,
                )
                db.session.remove()
                db.engine.dispose()
