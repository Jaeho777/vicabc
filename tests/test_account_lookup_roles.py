"""ID-only lookup, no password disclosure, and explicit scoped staff labels."""
from unittest import TestCase

from app.extensions import db
from app.models.school import Membership
import test_school as fixtures
from test_school_1124 import Elements


class AccountLookupRoleTests(TestCase):
    setUp=fixtures.SchoolTests.setUp
    tearDown=fixtures.SchoolTests.tearDown
    sign_in=fixtures.SchoolTests.sign_in

    def test_lookup_by_id_shows_master_teacher_and_student_roles(self):
        self.sign_in(self.admin)
        for account,label in ((self.master,'총관리자 교사'),(self.teacher,'일반교사'),(self.student,'학생')):
            response=self.client.get('/admin/users',query_string={'q':account.username})
            self.assertEqual(response.status_code,200)
            html=response.get_data(as_text=True)
            self.assertIn('검색 결과 1명',html)
            self.assertIn(label,html)
            self.assertIn(account.username,html)

    def test_lookup_never_contains_password_input_value_or_hash(self):
        self.sign_in(self.admin)
        html=self.client.get('/admin/users',query_string={'q':self.teacher.username}).get_data(as_text=True)
        self.assertIn('비밀번호는 조회하거나 표시하지 않습니다',html)
        for account in (self.teacher,self.master,self.admin):
            self.assertNotIn(account.password_hash,html)
        self.assertNotIn('teacher-one-password',html)
        inputs=[attrs for tag,attrs in Elements(html).tags if tag=='input']
        self.assertFalse(any(a.get('type')=='password' or a.get('name')=='password' for a in inputs))
        self.assertFalse(any(a.get('name')!='q' for a in inputs))

    def test_query_uses_only_id_and_treats_wildcards_as_literal(self):
        self.sign_in(self.admin)
        for query in ('교사 하나','%','_'):
            html=self.client.get('/admin/users',query_string={'q':query}).get_data(as_text=True)
            self.assertIn('검색 결과 0명',html)

    def test_lookup_escapes_query_and_keeps_legacy_church_scope(self):
        self.sign_in(self.admin)
        html=self.client.get('/admin/users',query_string={'q':'<script>alert(1)</script>'}).get_data(as_text=True)
        self.assertNotIn('<script>alert(1)',html)
        self.assertIn('&lt;script&gt;',html)
        account=fixtures.user('legacy-scope-search');account.is_admin=True;account.admin_type='B';account.church=self.org.name
        db.session.commit();self.sign_in(account)
        html=self.client.get('/admin/users',query_string={'q':self.other_master.username}).get_data(as_text=True)
        self.assertIn('검색 결과 0명',html)

    def test_master_and_teacher_positions_are_explicit_on_profile_and_dashboard(self):
        for account,label in ((self.master,'총관리자 교사'),(self.teacher,'일반교사')):
            self.sign_in(account)
            for route in ('/auth/profile','/school/'):
                self.assertIn(label,self.client.get(route).get_data(as_text=True))

    def test_teacher_list_has_a_staff_type_column(self):
        html=self.client.get('/school/?tab=teachers').get_data(as_text=True)
        self.assertIn('<th scope="col">교사 구분</th>',html)
        self.assertIn('data-label="교사 구분">일반교사',html)

    def test_inactive_membership_is_not_presented_as_an_active_teacher(self):
        Membership.query.filter_by(user_id=self.teacher.id).one().active=False
        db.session.commit();self.sign_in(self.admin)
        html=self.client.get('/admin/users',query_string={'q':self.teacher.username}).get_data(as_text=True)
        self.assertIn('사용 중지',html)

    def test_staff_cannot_use_the_global_account_lookup(self):
        for account in (self.teacher,self.master,self.student):
            self.sign_in(account)
            response=self.client.get('/admin/users',query_string={'q':self.other_master.username})
            self.assertNotEqual(response.status_code,200)
            self.assertNotIn('data-account-role',response.get_data(as_text=True))
