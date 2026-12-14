"""Unassigned churches stay admin-only; partial name lookup includes them."""
from unittest import TestCase

from app.extensions import db
from app.models.school import Membership, Organization
from app.services.school_accounts import add_account, create_organization
from app.services.school_security import can_view_student
import test_school as fixtures


class PendingChurchTests(TestCase):
    setUp=fixtures.SchoolTests.setUp
    tearDown=fixtures.SchoolTests.tearDown
    sign_in=fixtures.SchoolTests.sign_in
    post=fixtures.SchoolTests.post

    def test_group_can_be_registered_without_inventing_a_master(self):
        before=Membership.query.count()
        org=create_organization(self.admin,'인천온누리교회','group','class1',None)
        db.session.commit()
        self.assertIsNone(org.master_user_id)
        self.assertEqual(Membership.query.count(),before)
        self.assertTrue(self.admin.is_admin)

    def test_empty_owner_form_means_explicitly_unassigned(self):
        self.sign_in(self.admin)
        response=self.post('/school/organizations',name='인천온누리교회',kind='group',plan='class1',master_username='')
        self.assertEqual(response.status_code,303)
        self.assertIsNone(Organization.query.filter_by(name='인천온누리교회').one().master_user_id)

    def test_unknown_nonempty_owner_id_is_not_silently_ignored(self):
        self.sign_in(self.admin)
        response=self.post('/school/organizations',name='오류 교회',kind='group',plan='class1',master_username='nonexistent-owner')
        self.assertEqual(response.status_code,400)
        self.assertIsNone(Organization.query.filter_by(name='오류 교회').first())

    def test_partial_name_search_includes_church_without_master(self):
        create_organization(self.admin,'인천온누리교회','group','class1',None)
        self.org.name='포항장성교회';db.session.commit();self.sign_in(self.admin)
        for query,church in (('장성교회','포항장성교회'),('온누리','인천온누리교회')):
            html=self.client.get('/school/',query_string={'church_q':query}).get_data(as_text=True)
            self.assertIn('<h3>'+church+'</h3>',html)
            self.assertIn('검색 결과 1곳',html)
        self.assertIn('미지정 · 전체관리자 관리',html)

    def test_only_global_admin_can_view_unassigned_church_student(self):
        org=create_organization(self.admin,'인천온누리교회','group','class1',None)
        student=fixtures.user('pending-church-student')
        add_account(self.admin,org.id,student.username,None,None,'student',existing=True)
        db.session.commit()
        self.assertTrue(can_view_student(self.admin,student))
        for actor in (self.master,self.other_master,self.teacher):
            self.assertFalse(can_view_student(actor,student))
            self.sign_in(actor)
            self.assertEqual(self.client.get(f'/school/students/{student.id}').status_code,404)

    def test_non_admin_cannot_create_pending_church(self):
        for actor in (self.master,self.teacher,self.student):
            self.sign_in(actor)
            self.assertEqual(self.post('/school/organizations',name='임의 교회',kind='group',plan='class1',master_username='').status_code,403)

    def test_individual_application_still_requires_its_owner(self):
        with self.assertRaises(ValueError):
            create_organization(self.admin,'개인교사','individual','class1',None)

    def test_multiple_pending_churches_do_not_share_a_placeholder_account(self):
        first=create_organization(self.admin,'미지정 교회1','group','class1',None)
        second=create_organization(self.admin,'미지정 교회2','group','class1',None)
        db.session.commit()
        self.assertNotEqual(first.id,second.id)
        self.assertIsNone(first.master_user_id)
        self.assertIsNone(second.master_user_id)
