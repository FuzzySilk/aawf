import unittest
from unittest.mock import patch

from aawf.ollama import OllamaProvider
from aawf.providers import ProviderError


class LocalProviderTests(unittest.TestCase):
    def setUp(self):
        self.provider = OllamaProvider("installed:7b")

    def generate(self, response):
        with patch.object(self.provider, "post", side_effect=[{"model_info":{"family":"stub"}},response]) as post:
            try:
                return self.provider.generate({},32)
            finally:
                self.assertEqual([c.args[0] for c in post.call_args_list], ["/api/show","/api/chat"])

    def test_valid_and_rejected_usage(self):
        reply = dict(done=True,done_reason="stop",prompt_eval_count=12,eval_count=8,
                     message={"content":'{"action":"wait","arguments":{}}'})
        self.assertEqual(self.generate(reply).usage.tokens,20)
        for change, code in [({"done_reason":"length"},"incomplete"),({"message":{}},"invalid_action"),
                             ({"message":{"content":'{"action":"wait","arguments":[]}'}},"invalid_action"),
                             ({"eval_count":None},"missing_usage")]:
            with self.subTest(code=code), self.assertRaises(ProviderError) as raised:
                self.generate({**reply,**change})
            self.assertEqual(raised.exception.code,code)
            if code=="missing_usage":
                self.assertIsNone(raised.exception.usage)
            else:
                self.assertEqual(raised.exception.usage.tokens,20)

    def test_local_only_and_context_bound(self):
        with patch.object(self.provider,"post",return_value={"model_info":{"family":"stub"},"remote_host":"remote"}) as post:
            with self.assertRaises(ProviderError) as raised:
                self.provider.generate({},32)
            self.assertEqual(raised.exception.usage.tokens,0)
            post.assert_called_once()
        with patch.object(self.provider,"post") as post, self.assertRaises(ProviderError):
            try:
                self.provider.generate({"big":"x"*32000},32)
            finally:
                post.assert_not_called()
