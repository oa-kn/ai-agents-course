"""Пошук у дозволених відкритих сторінках НаУОА для одного запиту."""

import asyncio
import re
from html.parser import HTMLParser
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from pydantic import BaseModel


PAGES = {
    "education": ("Освіта НаУОА", "https://www.oa.edu.ua/ua/osvita/"),
    "regulations": ("Нормативно-правові акти НаУОА",
                    "https://www.oa.edu.ua/ua/info/information_nauoa/normatyvno-pravovi-akty"),
    "department": ("Кафедра інформаційних технологій та аналітики даних",
                   "https://www.oa.edu.ua/ua/departments/economics/modeling"),
    "handbook": ("Довідник спудея", "https://handbook.oa.edu.ua/"),
    "theses": ("Архів кваліфікаційних робіт НаУОА", "https://theses.oa.edu.ua/"),
    "library": ("Наукова бібліотека НаУОА", "https://lib.oa.edu.ua/"),
}
MAX_PAGE_BYTES = 1024 * 1024


class WebSearchResult(BaseModel):
    fragments: list[dict[str, str]]
    unavailable: list[str]


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _PageText(HTMLParser):
    blocks = {"p", "li", "td", "h1", "h2", "h3", "h4", "div", "br"}
    ignored = {"script", "style", "noscript", "head", "nav", "footer"}

    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.ignored:
            self.hidden += 1
        if not self.hidden and tag in self.blocks:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.ignored and self.hidden:
            self.hidden -= 1
        if not self.hidden and tag in self.blocks:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _read_page(key):
    title, url = PAGES[key]
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    request = Request(url, headers={"User-Agent": "Campus-NaUOA/1.0", "Accept": "text/html"})
    with opener.open(request, timeout=4) as response:
        if response.headers.get_content_type() != "text/html":
            raise ValueError("Очікувалась сторінка HTML.")
        content = response.read(MAX_PAGE_BYTES + 1)
        if len(content) > MAX_PAGE_BYTES:
            raise ValueError("Сторінка перевищила обмеження розміру.")
        parser = _PageText()
        parser.feed(content.decode(response.headers.get_content_charset() or "utf-8", errors="replace"))
    lines = (" ".join(line.split()) for line in "".join(parser.parts).splitlines())
    return title, url, list(dict.fromkeys(line for line in lines if len(line) >= 18))


def _terms(text):
    return {word[:5] for word in re.findall(r"[^\W\d_]{4,}", text.casefold())
            if word not in {"знайти", "знайди", "покажи", "можна", "треба", "потрібно", "будь", "ласка"}}


async def search_public_pages(query: str) -> WebSearchResult:
    """Завантажує лише фіксовані сторінки. Пошукові слова лишаються в процесі «Кампусу»."""
    keys = tuple(PAGES)
    pages = await asyncio.gather(*(asyncio.to_thread(_read_page, key) for key in keys),
                                 return_exceptions=True)
    terms = _terms(query)
    hits = []
    unavailable = []
    for key, page in zip(keys, pages):
        if isinstance(page, (OSError, URLError, ValueError, LookupError)):
            unavailable.append(key)
            continue
        if isinstance(page, BaseException):
            raise page
        title, url, lines = page
        ranked = sorted(enumerate(lines, 1), key=lambda item: -len(terms & _terms(item[1])))
        for number, line in ranked[:2]:
            score = len(terms & _terms(line))
            if score:
                hits.append((score, {"chunk_id": f"web-{key}#{number}", "title": title,
                                     "url": url, "text": line[:800]}))
    hits.sort(key=lambda hit: -hit[0])
    return WebSearchResult(fragments=[fragment for _, fragment in hits[:4]], unavailable=unavailable)


async def search_via_mcp(query: str) -> WebSearchResult:
    from mcp.server import MCPServer

    from .mcp_client import connect

    server = MCPServer("campus-university-web")
    server.tool()(search_public_pages)
    async with connect(server) as client:
        result = await client.call_tool("search_public_pages", {"query": query})
    if result.is_error or result.structured_content is None:
        raise RuntimeError("Вебпошук через MCP не виконався.")
    return WebSearchResult.model_validate(result.structured_content)
