from datetime import datetime, timezone
import json
from types import SimpleNamespace as N
import unittest
from zoneinfo import ZoneInfo

from moonawn_feishu.headers import THEMES
from moonawn_feishu.model import Identity, Phase, Route
from moonawn_feishu.plugin import apply_feishu_send_time
from moonawn_feishu.render import render, safe_tool_label
from moonawn_feishu.tool_display import safe_detail


class ClockLayoutTests(unittest.TestCase):
    def test_send_instant_crosses_shanghai_midnight_before_gateway_admission(self):
        mid = 'message'
        for second, date in [(59, '2026-11-23'), (60, '2026-11-24')]:
            instant = datetime(2026, 11, 23, 15, 59, tzinfo=timezone.utc).timestamp() + second
            message = N(message_id=mid, create_time=str(int(instant*1000)))
            event = N(raw_message=N(event=N(message=message)), message_id=mid, timestamp=None)
            apply_feishu_send_time(event)
            self.assertEqual(event.timestamp.timestamp(), instant)
            self.assertEqual(str(event.timestamp.astimezone(ZoneInfo('Asia/Shanghai')).date()), date)

    def test_an_unmatched_or_unusable_platform_timestamp_keeps_the_host_timestamp(self):
        for mid, value in [('other', '1795455000000'), ('mine', None), ('mine', 'tomorrow'), ('mine', '-1')]:
            message = N(message_id=mid, create_time=value)
            event = N(raw_message=N(event=N(message=message)), message_id='mine', timestamp='original')
            apply_feishu_send_time(event)
            self.assertEqual(event.timestamp, 'original')

    def test_long_titles_keep_their_full_width_and_old_receipts_keep_their_layout(self):
        title = '本周独立门店夜间库存与补货联合复核'
        for style in THEMES:
            phase = Phase(Identity(Route('app','app','profile','chat'), 'turn'),
                          header={'style':style, 'png':'img_static', 'title':title}, terminal='final', body='好')
            head = render(phase)['body']['elements'][0]
            self.assertEqual(len(head['columns']), 1)
            self.assertIn(title, head['columns'][0]['elements'][0]['content'])
            self.assertEqual(json.dumps(head,ensure_ascii=False).count(title), 1)
            legacy = json.loads(phase.encode())
            del legacy['header_layout']
            recovered = Phase.decode(json.dumps(legacy))
            self.assertEqual(recovered.header_layout, 1)
            if style != 'horizon':
                self.assertGreater(len(render(recovered)['body']['elements'][0]['columns']), 1)
        phase.header={'style':'orrery','png':'img_static'}
        cols=render(phase)['body']['elements'][0]['columns']
        self.assertEqual([col['weight'] for col in cols], [1, 4])
        phase.header_layout = 2
        self.assertEqual(render(phase)['body']['elements'][0]['columns'][0]['width'], '64px')

    def test_bare_runtime_directories_in_tool_chrome_and_similarly_named_words(self):
        for func in (safe_detail, safe_tool_label):
            for text in ('查看 /workspace。', '打开 /workspace/input.txt', '来自 /acceptance-home', 'list `/tmp`'):
                self.assertIn('内部路径', func(text))
            self.assertIn('/workshop', func('路线 /workshop'))
