"""Normalização, pontuação e exclusões. Não conhece fontes nem banco."""
import re
import unicodedata
from dataclasses import dataclass


def normalize(text: str) -> str:
    """Minúsculas, sem acento, só letras/dígitos separados por um espaço."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    without_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", without_marks).strip()


MIN_STEM_LENGTH = 4


def _stem(word: str) -> str:
    """Ignora plural e gênero (engenheira/engenheiros → engenheir); palavras curtas ficam como estão."""
    if len(word) >= MIN_STEM_LENGTH and word.endswith("s"):
        word = word[:-1]
    if len(word) >= MIN_STEM_LENGTH and word[-1] in "ao":
        word = word[:-1]
    return word


def _contains_all_words(normalized_text: str, normalized_term: str) -> bool:
    words = {_stem(word) for word in normalized_text.split()}
    term_words = [_stem(word) for word in normalized_term.split()]
    return bool(term_words) and all(word in words for word in term_words)


@dataclass(frozen=True)
class Evaluation:
    score: int
    approved: bool


class Filter:
    """Um termo casa quando todas as suas palavras aparecem, em qualquer ordem, ignorando plural e gênero."""

    def __init__(self, keywords: list[str], exclusions: list[str], peso_titulo: int, peso_descricao: int, min_score: int,
                 min_exclusoes: int = 1, pontos_resgate: int = 0, empresas: list[str] = ()):
        self._keywords = [normalize(k) for k in keywords]
        self._exclusions = [normalize(e) for e in exclusions]
        self._peso_titulo = peso_titulo
        self._peso_descricao = peso_descricao
        self._empresas = [normalize(e) for e in empresas]
        self._min_score = min_score
        self._min_exclusoes = min_exclusoes
        self._pontos_resgate = pontos_resgate  # 0 = sem resgate por pontos

    def matched_exclusions(self, titulo: str, trecho: str) -> list[str]:
        """Termos de exclusão (normalizados) que aparecem no título ou no trecho."""
        text = f"{normalize(titulo)} {normalize(trecho)}"
        return [term for term in self._exclusions if _contains_all_words(text, term)]

    def blocked_companies(self, empresa: str) -> list[str]:
        """Nomes excluídos (normalizados) contidos no nome da empresa, em palavras inteiras e seguidas."""
        nome = f" {normalize(empresa)} "
        return [termo for termo in self._empresas if f" {termo} " in nome]

    def excluded(self, titulo: str, trecho: str) -> bool:
        """Barrada: atinge o mínimo de palavras excluídas e não alcança os pontos de resgate."""
        if len(self.matched_exclusions(titulo, trecho)) < self._min_exclusoes:
            return False
        return not self._pontos_resgate or self.score(titulo, trecho) < self._pontos_resgate

    def rescued(self, titulo: str, trecho: str) -> bool:
        """Tem palavras de exclusão suficientes para cair, mas os pontos a salvaram."""
        atingiu = len(self.matched_exclusions(titulo, trecho)) >= self._min_exclusoes
        return atingiu and not self.excluded(titulo, trecho)

    @property
    def resgata_por_pontos(self) -> bool:
        return self._pontos_resgate > 0

    def evaluate(self, titulo: str, trecho: str) -> Evaluation:
        if self.excluded(titulo, trecho):
            return Evaluation(0, False)
        score = self.score(titulo, trecho)
        return Evaluation(score, bool(self._keywords) and score >= self._min_score)

    def score(self, titulo: str, trecho: str) -> int:
        """Pontuação das palavras-chave, sem olhar as exclusões (cemitério e vagas resgatadas)."""
        title, body = normalize(titulo), normalize(trecho)
        score = 0
        for term in self._keywords:
            if _contains_all_words(title, term):
                score += self._peso_titulo
            if _contains_all_words(body, term):
                score += self._peso_descricao
        return score
