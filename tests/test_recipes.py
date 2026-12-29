import os
from pathlib import Path
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from test_workflow import cli, fetch, serve

RECIPES = Path(__file__).resolve().parents[1] / 'examples' / 'recipes'

# the recipes that read a request or ask an API use std.web and std.api of today, which only built programs have; the reference runs them as they were before 1.0
OLDER = Path(__file__).resolve().parent / 'fixtures' / 'older_ways'
APPS = RECIPES.parent / 'apps'


class Recipes(unittest.TestCase):
    def test_all_recipes(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            (cwd/'profile.json').write_text('{"name":"YumiScript"}',encoding='utf-8')
            for script, expected in [('read_json','YumiScript'),('csv_total','7'),('sqlite','YumiScript')]:
                self.assertEqual(cli(RECIPES/(script+'.yus'),cwd=cwd).stdout.strip(),expected)
            with serve(cwd, cwd/'unused.db', 'run', OLDER/'route.yus') as (url, _):
                self.assertIn('"YumiScript"',fetch(url+'/hello/YumiScript'))
                env = {**os.environ,'RECIPE_API':url+'/hello/bot'}
                self.assertEqual(cli(OLDER/'bot_api.yus',cwd=cwd,env=env).stdout.strip(),'bot')

    def test_all_recipes_built(self):
        from native_cli import cli as built, serve as serve_built
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            (cwd/'profile.json').write_text('{"name":"YumiScript"}',encoding='utf-8')
            for script, expected in [('read_json','YumiScript'),('csv_total','7'),('sqlite','YumiScript')]:
                self.assertEqual(built('run',RECIPES/(script+'.yus'),cwd=cwd).stdout.strip(),expected)
            with serve_built(cwd, cwd/'unused.db', 'run', RECIPES/'route.yus') as (url, _):
                self.assertIn('"YumiScript"',fetch(url+'/hello/YumiScript'))
                env = {**os.environ,'RECIPE_API':url+'/hello/bot'}
                self.assertEqual(built('run',RECIPES/'bot_api.yus',cwd=cwd,env=env).stdout.strip(),'bot')

    def test_a_photograph_becomes_small(self):
        from native_cli import serve as serve_built
        photo = (RECIPES.parents[1]/'tests'/'fixtures'/'image'/'full_color.jpg').read_bytes()
        def send(url, data):
            body = b'--part\r\nContent-Disposition: form-data; name="photo"; filename="a.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'+data+b'\r\n--part--\r\n'
            with urlopen(Request(url,body,{'Content-Type':'multipart/form-data; boundary=part'}),timeout=30) as answer:
                return answer.headers['Content-Type'], answer.read()
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            with serve_built(cwd, cwd/'unused.db', 'run', RECIPES/'photo.yus') as (url, _):
                page = fetch(url)
                self.assertIn('<input type="file" name="photo" accept="image/*">',page)
                self.assertIn('enctype="multipart/form-data"',page)
                kind, small = send(url+'/',photo)
                self.assertEqual((kind,small[:4],small[8:12]),('image/webp',b'RIFF',b'WEBP'))
                with self.assertRaises(HTTPError) as error:
                    send(url+'/',b'no picture')
                self.assertEqual(error.exception.code,400)

    def test_the_small_sites(self):
        from native_cli import serve as serve_built
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            with serve_built(cwd, cwd/'notes.db', 'run', APPS/'serve_notes.yus') as (url, _):
                self.assertIn('<h1',fetch(url))
                self.assertIn('&lt;b&gt;first&lt;/b&gt; &amp; more',fetch(url+'/notes','<b>first</b> & more'))
                for wrong in ('','x'*201):
                    with self.assertRaises(HTTPError) as error:
                        fetch(url+'/notes',wrong)
                    self.assertEqual(error.exception.code,400)
            with serve_built(cwd, cwd/'unused.db', 'run', APPS/'serve_site.yus') as (url, _):
                self.assertIn('Page views this session: 1',fetch(url))
            with serve_built(cwd, cwd/'unused.db', 'run', APPS/'serve_api.yus') as (url, _):
                self.assertEqual(fetch(url+'/hello/ann').replace(' ',''),'{"hello":"ann"}')
