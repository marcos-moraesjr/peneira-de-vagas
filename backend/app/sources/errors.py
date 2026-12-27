"""Falhas explícitas de fonte. Cada uma carrega o motivo padronizado exibido no front."""

MOTIVOS = (
    "captcha",
    "login",
    "cloudflare",
    "seletor_nao_encontrado",
    "zero_resultados",
    "cdp_indisponivel",
    "http_erro",
    "interrompida",
    "erro_interno",
)


class SourceError(Exception):
    motivo = "erro_interno"

    def __init__(self, detalhe: str = "", motivo: str | None = None):
        super().__init__(detalhe or self.motivo)
        if motivo is not None:
            if motivo not in MOTIVOS:
                raise ValueError(f"Motivo inválido: {motivo!r} (esperado um de {MOTIVOS})")
            self.motivo = motivo
        self.detalhe = detalhe


class SourceBlocked(SourceError):
    """CAPTCHA, login inesperado ou Cloudflare. Nunca contornado."""

    motivo = "captcha"


class SourceLayoutChanged(SourceError):
    motivo = "seletor_nao_encontrado"


class SourceEmpty(SourceError):
    motivo = "zero_resultados"


class SourceInterrupted(SourceError):
    """O usuário pediu para parar: a fonte fica retomável da posição salva."""

    motivo = "interrompida"


class SourceUnavailable(SourceError):
    motivo = "http_erro"


class SourceRateLimited(SourceUnavailable):
    """HTTP 401/403/429: limitação de taxa ou bloqueio. Encerra a fonte; nunca é repetido nem contornado."""


class BrowserClosed(SourceUnavailable):
    """A aba ou o Chrome dedicado foi fechado durante a leitura: nada mais a tentar nesta fonte."""

    motivo = "cdp_indisponivel"


class PageReadError(SourceUnavailable):
    """O Playwright não conseguiu ler a página aberta (elemento sumiu, tempo esgotado, navegação no meio)."""

    motivo = "erro_interno"
