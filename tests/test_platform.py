import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import server
from PIL import Image
from trust_modules.screening import screen


class ScreeningTests(unittest.TestCase):
    def test_image_risk_score_requests_manual_review(self):
        image_bytes = io.BytesIO()
        Image.new('RGB', (100, 100), 'white').save(image_bytes, format='PNG')

        result = screen('sample.png', image_bytes.getvalue())

        self.assertEqual(result['score'], 60)
        self.assertEqual(result['label'], 'High Risk - review manually')
        self.assertTrue(any('not been forensically verified' in reason for reason in result['reasons']))

    def test_invalid_image_is_reported_as_input_error(self):
        with self.assertRaisesRegex(ValueError, 'Could not read the image'):
            screen('sample.png', b'not an image')


class ApprovalFlowTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary_directory.name) / 'test.sqlite3'
        self.database_patch = patch.object(server, 'DB', self.database_path)
        self.database_patch.start()
        server.setup()
        server.app.config.update(TESTING=True)
        self.client = server.app.test_client()
        with self.client.session_transaction() as session:
            session['authenticated'] = True
            session['csrf'] = 'test-token'

    def tearDown(self):
        self.database_patch.stop()
        self.temporary_directory.cleanup()

    def test_proposed_action_requires_approval_and_can_be_reverted(self):
        response = self.client.post('/agent', data={
            'csrf_token': 'test-token',
            'operation': 'create',
            'title': 'Synthetic loan inquiry',
            'content': 'A fictional message for review.',
        })
        self.assertEqual(response.status_code, 302)

        with server.db() as connection:
            action_id = connection.execute('SELECT id FROM actions').fetchone()['id']

        response = self.client.post('/agent', data={
            'csrf_token': 'test-token',
            'operation': 'approve',
            'action_id': action_id,
        })
        self.assertEqual(response.status_code, 302)
        with server.db() as connection:
            status = connection.execute('SELECT status FROM actions WHERE id=?', (action_id,)).fetchone()['status']
        self.assertEqual(status, 'Approved')

        response = self.client.post('/agent', data={
            'csrf_token': 'test-token',
            'operation': 'rollback',
            'action_id': action_id,
        })
        self.assertEqual(response.status_code, 302)
        with server.db() as connection:
            status = connection.execute('SELECT status FROM actions WHERE id=?', (action_id,)).fetchone()['status']
            event_count = connection.execute('SELECT COUNT(*) FROM activity').fetchone()[0]
        self.assertEqual(status, 'Approval reverted')
        self.assertEqual(event_count, 3)

    def test_session_cookie_is_usable_on_local_http(self):
        self.assertFalse(server.app.config['SESSION_COOKIE_SECURE'])
        client = server.app.test_client()
        with client.session_transaction() as session:
            session['csrf'] = 'login-token'

        response = client.post('/login', data={
            'csrf_token': 'login-token',
            'username': 'demo',
            'password': 'trust-demo-2026',
        })

        self.assertEqual(response.status_code, 302)
        cookie = response.headers['Set-Cookie']
        self.assertIn('SameSite=Lax', cookie)
        self.assertNotIn('; Secure', cookie)

    def test_six_module_pages_render(self):
        for module in ('overview', 'screening', 'privacy', 'agent', 'documents', 'language', 'evaluation'):
            with self.subTest(module=module):
                response = self.client.get('/' + module)
                self.assertEqual(response.status_code, 200)


if __name__ == '__main__':
    unittest.main()
