import json
import struct
import tempfile
import unittest
from pathlib import Path

import refmod_library as refmods


class RefModTests(unittest.TestCase):
    def test_upload_header_rejects_ordinary_weights(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'mod.safetensors'
            header = {'__metadata__': {'refmod_meta': json.dumps({
                'kind': 'image', 'description': 'A red-haired actress.'})}}
            raw = json.dumps(header).encode()
            path.write_bytes(struct.pack('<Q', len(raw)) + raw + b'latent')
            self.assertEqual(refmods.embedded_metadata(path)['kind'], 'image')
            self.assertEqual(len(refmods.file_sha256(path)), 64)
            path.write_bytes(struct.pack('<Q', 2) + b'{}')
            with self.assertRaisesRegex(ValueError, 'metadata'):
                refmods.embedded_metadata(path)

    def test_girl_assignments_name_subject_and_do_not_repeat_on_preview(self):
        name = 'a' * 64 + '__Teals2.safetensors'
        name_b = 'b' * 64 + '__Blonde1.safetensors'
        assignments = {'girl-a': [{'name': name, 'strength': .8, 'copies': 1,
                                   'enabled': True, 'description': 'Dark hair and blue eyes.'},
                                  {'name': name_b, 'strength': 1, 'copies': 1,
                                   'enabled': True, 'description': 'Warm blonde styling.'}]}
        prompt = 'subject_definitions:\n<Subject 1> is from <Picture 1>.\nsummary:\nReplace <Subject 3> with <Subject 1>.'
        result = refmods.prompt_with_refmods(prompt, assignments, 'girl-a')
        self.assertIn('"Teals2": Dark hair and blue eyes.', result)
        self.assertIn('"Blonde1": Warm blonde styling.', result)
        self.assertIn('Replace <Subject 3> with <Teals2>.', result)
        self.assertEqual(refmods.prompt_with_refmods(result, assignments, 'girl-a'), result)
        self.assertEqual(len(refmods.active_rows(assignments, 'girl-a')), 2)

    def test_duplicate_assignment_and_invalid_path(self):
        name = 'a' * 64 + '__Teals2.safetensors'
        rows = refmods.clean_rows([{'name': name}, {'name': name}], {name})
        self.assertEqual(len(rows), 1)
        with self.assertRaisesRegex(ValueError, 'relative'):
            refmods.clean_rows([{'name': '../bad.safetensors'}])
        with self.assertRaisesRegex(ValueError, 'not on the server'):
            refmods.clean_rows([{'name': 'missing.safetensors'}], {name})

    def test_person_folder_assignment_applies_to_each_look(self):
        rows = [{'name': 'Teals2.safetensors', 'strength': 1, 'enabled': True}]
        assignments = {'teals-folder': rows}
        resolved = refmods.resolve_subject_assignments(assignments,
            {'id': 'teals-first', 'person_id': 'teals-folder'},
            {'id': 'teals-second', 'person_id': 'teals-folder'})
        self.assertEqual(refmods.active_rows(resolved, 'teals-first'), rows)
        self.assertEqual(refmods.active_rows(resolved, 'teals-second'), rows)
        self.assertNotIn('teals-first', assignments)


if __name__ == '__main__':
    unittest.main()
