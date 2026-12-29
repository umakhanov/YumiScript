# The title and the links of page.html: TEXT -> ADDRESS.  Argument: the address of the site, for relative links.
import sys
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup

page = BeautifulSoup(Path("page.html").read_text(encoding="utf-8"), "html.parser")
print(page.title.get_text(strip=True))
for link in page.select("a[href]"):
    print(link.get_text(strip=False).strip(), "->", urljoin(sys.argv[1], link["href"]))
