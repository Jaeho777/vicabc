"""A church master is a teacher too, without losing administrative authority."""
from unittest import TestCase

from app.extensions import db
from app.models.school import Membership
from app.routes.school import organization_counts
from app.services.school_accounts import add_account, assign_student, create_organization
from app.services.school_security import role
import test_school as fixtures


class MasterTeacherDisplayTests(TestCase):
    setUp=fixtures.SchoolTests.setUp
    tearDown=fixtures.SchoolTests.tearDown
    sign_in=fixtures.SchoolTests.sign_in
    post=fixtures.SchoolTests.post

    def test_total_teacher_count_includes_master_once(self):
        counts=organization_counts(self.org)
        self.assertEqual(counts['teachers'],3)
        self.assertEqual(counts['regular_teachers'],2)
        self.assertEqual(counts['teacher_limit'],2)

    def test_master_is_in_teacher_roster_with_exact_requested_role(self):
        html=self.client.get('/school/?tab=teachers').get_data(as_text=True)
        self.assertEqual(html.count('data-roster-row'),3)
        self.assertEqual(html.count('data-label="교사 구분">총관리자 교사'),1)
        self.assertIn(self.master.username,html)
        self.assertIn('data-label="교사 구분">일반교사',html)

    def test_cards_use_status_button_and_do_not_show_a_false_zero_teacher_count(self):
        self.sign_in(self.admin)
        html=self.client.get('/school/?tab=organizations').get_data(as_text=True)
        self.assertIn('>현황보기</a>',html)
        self.assertNotIn('학생 현황 보기',html)
        self.assertIn('교사 <b>3</b>명',html)

    def test_master_can_be_chosen_as_assigned_teacher(self):
        assign_student(self.master,self.org.id,self.student.id,self.master.id)
        db.session.commit()
        self.assertEqual(Membership.query.filter_by(user_id=self.student.id).one().teacher_id,self.master.id)
        self.assertEqual(role(self.master),'master')
        self.assertEqual(Membership.query.filter_by(user_id=self.master.id).count(),1)

    def test_new_student_registration_accepts_its_church_master_as_teacher(self):
        student=add_account(self.master,self.org.id,'master-new-student','새 학생','1234','student',
                            teacher_id=self.master.id,grade='초등:1',phone='01000001234')
        db.session.commit()
        self.assertEqual(Membership.query.filter_by(user_id=student.id).one().teacher_id,self.master.id)

    def test_other_church_master_cannot_be_assigned(self):
        with self.assertRaises(ValueError):
            assign_student(self.master,self.org.id,self.student.id,self.other_master.id)

    def test_regular_teacher_quota_is_not_changed_by_display_inclusion(self):
        with self.assertRaises(ValueError):
            add_account(self.master,self.org.id,'over-quota-teacher','추가 교사','long-teacher-password','teacher')
        self.assertEqual(self.org.teacher_limit,2)

    def test_pending_church_has_zero_teachers_and_no_placeholder_person(self):
        org=create_organization(self.admin,'미지정 교회','group','class1',None)
        db.session.commit()
        self.assertEqual(organization_counts(org)['teachers'],0)
        self.assertIsNone(org.master_user_id)
