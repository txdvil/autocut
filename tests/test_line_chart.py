"""Exercise the phase 3 template through the motion renderer's headless browser."""
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from autocut_lib.motion import Browser, build_html, find_browser


class LineChartTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        exe = find_browser()
        if not exe:
            raise unittest.SkipTest('Chrome/Edge not installed')
        cls.browser = Browser(exe)
        cls.addClassCleanup(cls.browser.close)

    def open_chart(self, log, w=1920, h=1080, **data):
        br = self.browser
        br.call('Emulation.setDeviceMetricsOverride', {'width': w, 'height': h,
                                                        'deviceScaleFactor': 1, 'mobile': False})
        item = {'type': 'line_chart', 'position': 'center', 'dur': 2, 'data': {'log': log, **data}}
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / 'chart.html'
            page.write_text(build_html(item, w, h, w, h, 30, {}), encoding='utf-8')
            url = page.as_uri()
            br.call('Page.navigate', {'url': url})
            deadline = time.monotonic() + 5
            while not br.eval(f'location.href === {url!r} && document.readyState === "complete" '
                              '&& typeof window.__seek === "function"'):
                if time.monotonic() >= deadline:
                    self.fail('Line chart page did not load')
                time.sleep(.05)
            br.eval('document.fonts.ready.then(() => window.__setup())', await_promise=True)
        return br

    def test_multiple_devices_use_activity_order_not_elapsed_time(self):
        br = self.open_chart([
            {'activity': 'Idle <start>', 'elapsed_sec': 0, 'percent': {'A & B': 100, 'C': 80}},
            {'activity': 'Video', 'elapsed_sec': 60, 'percent': {'C': 50}},
            {'activity': 'Gaming', 'elapsed_sec': 600, 'percent': {'A & B': 25, 'C': 0}},
        ])
        result = br.eval('''({
          labels: [...document.querySelectorAll('.drain-activities span')].map(n => n.textContent),
          devices: [...document.querySelectorAll('.drain-legend span')].map(n => n.textContent),
          paths: [...document.querySelectorAll('.drain-series path')].map(n =>
            n.getAttribute('d').replace(/(\\d+)\\.\\d+/g, '$1')),
          ticks: [...document.querySelectorAll('.drain-ticks span')].map(n => n.textContent)
        })''')
        self.assertEqual(result, {'labels': ['Idle <start>', 'Video', 'Gaming'], 'devices': ['A & B', 'C'],
                                  'paths': ['M166 0 M833 75', 'M166 20 L500 50 L833 100'],
                                  'ticks': ['100%', '75%', '50%', '25%', '0%']})

    def test_single_device_chart_fits_portrait_and_is_readable_at_preview(self):
        br = self.open_chart([{'activity': 'Gaming', 'percent': 42}], 1080, 1920, device='Phone')
        self.assertEqual(br.eval("document.querySelector('.drain-legend span').textContent"), 'Phone')
        self.assertEqual(br.eval("document.querySelector('.drain-series ellipse').getAttribute('cy')"), '58')
        self.assertTrue(br.eval('''(() => {
          const r = document.querySelector('#drain').getBoundingClientRect();
          return r.left >= SAFE.x0 && r.right <= SAFE.x1 && r.top >= SAFE.y0 && r.bottom <= SAFE.y1;
        })()'''))
        br.eval('window.__seek(5 / FPS)', await_promise=True)
        self.assertEqual(br.eval('g.style.opacity'), '1')

    def test_no_valid_measurements(self):
        br = self.open_chart([None, {'activity': 'Idle', 'percent': {'A': None, 'B': 101}}])
        self.assertEqual(br.eval("document.querySelector('.drain-empty').textContent"), 'Tidak ada data baterai')
        self.assertEqual(br.eval("document.querySelectorAll('.drain-series').length"), 0)


if __name__ == '__main__':
    unittest.main()
