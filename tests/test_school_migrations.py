"""School migrations regression tests against isolated synthetic data."""

from support import school as fixtures

from app.extensions import db
from app.models import (
    User,
    UserProgress,
    Vocabulary,
)
from app.models.school import (
    SCHOOL_MODELS,
    LearningCompletion,
    LearningRecord,
    LearningScope,
)
from app.services.school_activity import summary


class SchoolMigrationsTests(fixtures.SchoolFixture):
    def test_migration_is_idempotent_and_never_resets_accounts_or_progress(self):
        before = User.query.count()
        runner = self.app.test_cli_runner()
        self.assertEqual(runner.invoke(args=["init-school"]).exit_code, 0)
        self.assertEqual(runner.invoke(args=["init-school"]).exit_code, 0)
        self.assertEqual(User.query.count(), before)

    def test_migration_preserves_old_completion_without_fabricating_attempt_history(
        self,
    ):
        student_id = self.student.id
        word_id = self.word.id
        db.session.add(
            UserProgress(
                user_id=self.student.id,
                vocabulary_id=self.word.id,
                status=2,
                total_score=90,
            )
        )
        db.session.commit()
        runner = self.app.test_cli_runner()
        self.assertEqual(
            runner.invoke(args=["init-school", "--assign-existing-scopes"]).exit_code, 0
        )
        self.assertEqual(LearningRecord.query.count(), 0)
        self.assertEqual(LearningCompletion.query.one().source, "legacy_state")
        self.student = db.session.get(User, student_id)
        self.word = db.session.get(Vocabulary, word_id)
        self.sign_in(self.student)
        self.save(score=10)
        self.assertEqual(
            next(
                area
                for area in summary(self.student)["areas"]
                if area["domain"] == "voca"
            )["done"],
            1,
        )

    def test_all_school_tables_explicitly_use_innodb_on_mysql(self):
        from sqlalchemy.dialects import mysql
        from sqlalchemy.schema import CreateTable

        for model in SCHOOL_MODELS:
            self.assertIn(
                "ENGINE=InnoDB",
                str(CreateTable(model.__table__).compile(dialect=mysql.dialect())),
            )

    def test_mysql_scope_column_accepts_large_curriculum_snapshots(self):
        from sqlalchemy.dialects import mysql
        from sqlalchemy.schema import CreateTable

        self.assertIn(
            "catalog_json MEDIUMTEXT NOT NULL",
            str(CreateTable(LearningScope.__table__).compile(dialect=mysql.dialect())),
        )
