"""Apoio da navegação no Chrome dedicado: status da resposta principal e constantes de página."""

RATE_LIMIT_STATUSES = (401, 403, 429)
DETAIL_PAGE_PATH = "/viewjob"  # página individual da vaga no Indeed; a aba só cai nela com a janela estreita

# Equivale a `textContent`, sem o conteúdo de <style> e <script> (não é texto da página).
VISIBLE_TEXT_JS = """(element) => {
  const copy = element.cloneNode(true);
  copy.querySelectorAll('style, script').forEach((node) => node.remove());
  return copy.textContent;
}"""


class NavigationResponse:
    """Captura o status da resposta principal sem manter listener depois da navegação."""

    def __init__(self, page, url: str):
        self.status: int | None = None
        self._page = page
        self._url = url
        self._listener = self._record
        self._listening = callable(getattr(page, "on", None))
        if self._listening:
            page.on("response", self._listener)

    def _record(self, response) -> None:
        if response.url == self._url:
            self.status = response.status

    def close(self) -> None:
        if self._listening:
            self._page.remove_listener("response", self._listener)
