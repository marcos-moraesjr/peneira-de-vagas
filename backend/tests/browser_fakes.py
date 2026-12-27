"""Dublês do site e do navegador usados pelos testes da fonte de navegador."""
from contextlib import contextmanager


from backend.app.sources.browser import BrowserSource
from backend.app.sources.types import Job


class FakeSite:
    name = "fake"
    page_size = 2
    extract_js = "JS"
    card_selector = "li"
    detail_selectors = ["#desc"]

    def __init__(self, lazy_cards=False):
        self.lazy_cards = lazy_cards

    def search_url(self, termo, start):
        return f"https://site/?q={termo}&start={start}"

    def classify(self, url, title, text):
        return "login" if "login" in url else ("cloudflare" if "Just a moment" in title else None)

    def is_empty_page(self, text):
        return "sem resultados" in text

    def to_job(self, raw):
        if not raw.get("id") or not raw.get("title"):
            return None
        return Job(raw["id"], raw["title"], "ACME", f"https://site/job/{raw['id']}", raw["text"], self.name)


class FakeNavigator:
    """Responde por URL: pages[url] = {'raw': [...], 'title': '', 'text': '', 'url': redirect}."""

    def __init__(self, pages, details=None):
        self.pages = pages
        self.details = details or {}
        self.opened = []
        self.plain_reads = 0
        self.progressive_reads = 0
        self._current = None

    def open(self, url):
        self.opened.append(url)
        self._current = self.pages.get(url) or self.details.get(url) or {"raw": []}

    def snapshot(self):
        return (
            self._current.get("url", self.opened[-1]),
            self._current.get("title", ""),
            self._current.get("text", ""),
        )

    def extract(self, js):
        self.plain_reads += 1
        return self._current.get("raw", [])

    def extract_progressive(self, js, card_selector, pause):
        self.progressive_reads += 1
        pause()
        return self._current.get("raw", [])

    def first_text(self, selectors):
        if selectors == ["#when"]:
            return self._current.get("published", "")
        return self._current.get("detail", "")

    def expand_detail(self, js):
        self.expanded = getattr(self, "expanded", [])
        self.expanded.append(js)
        return True

    def open_detail(self, js):
        self.opened_details = getattr(self, "opened_details", [])
        self.opened_details.append(js)
        self._current = next(iter(self.details.values()), {})
        return True


class ExpandableSite(FakeSite):
    open_detail_js = "OPEN __JOB_ID__"
    expand_detail_js = "EXPAND"


class PanelOnlySite(FakeSite):
    open_detail_js = "OPEN __JOB_ID__"
    detail_navigation_fallback = False


class ProgressiveCard:
    def __init__(self, page, card_id):
        self.page = page
        self.card_id = card_id

    def get_attribute(self, name):
        return self.card_id if name == "data-occludable-job-id" else None

    def scroll_into_view_if_needed(self, timeout):
        self.page.scrolled.append(self.card_id)
        self.page.loaded.add(self.card_id)


class ProgressivePage:
    def __init__(self, card_ids, loaded):
        self.card_ids = card_ids
        self.loaded = set(loaded)
        self.scrolled = []

    def locator(self, selector):
        return self

    def count(self):
        return len(self.card_ids)

    def nth(self, index):
        return ProgressiveCard(self, self.card_ids[index])

    def evaluate(self, js):
        return [
            {"id": card_id, "title": f"Vaga {card_id}" if card_id in self.loaded else "", "company": "ACME", "text": ""}
            for card_id in self.card_ids
        ]


def card(n):
    return {"id": str(n), "title": f"Vaga {n}", "text": f"texto {n}"}


def make_source(settings, navigator, lazy_cards=False):
    @contextmanager
    def session():
        yield navigator

    pauses, scroll_pauses = [], []
    source = BrowserSource(
        FakeSite(lazy_cards), settings, session, pause=lambda: pauses.append(1), scroll_pause=lambda: scroll_pauses.append(1)
    )
    return source, pauses, scroll_pauses
