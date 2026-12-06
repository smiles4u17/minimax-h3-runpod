import unittest
from unittest import mock
import app

class BrowserPagingTests(unittest.TestCase):
    def test_continuation_survives_filtered_empty_page_without_folder_scan(self):
        helper = mock.Mock(bucket='bucket')
        helper.call.return_value = {'CommonPrefixes':[{'Prefix':'folder/'}],
            'Contents':[{'Key':'data.json','Size':2}], 'IsTruncated':True,
            'NextContinuationToken':'opaque-next'}
        with mock.patch.object(app,'require_named_s3',return_value=('h3',helper)):
            result = app.s3_browse(media_type='Videos', search='missing',
                                   sort_by='modified', continuation_token='opaque-first')
        self.assertEqual(result['items'], [])
        self.assertEqual(result['next_token'], 'opaque-next')
        helper.call.assert_called_once()
        self.assertEqual(helper.call.call_args.kwargs['ContinuationToken'], 'opaque-first')

if __name__ == '__main__':
    unittest.main()
