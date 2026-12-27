"""Traduz critérios canônicos da busca para os parâmetros de cada plataforma."""
import logging

from ..config import Settings

logger = logging.getLogger(__name__)

ESTADOS_BRASIL = (
    "Acre", "Alagoas", "Amapá", "Amazonas", "Bahia", "Ceará", "Distrito Federal",
    "Espírito Santo", "Goiás", "Maranhão", "Mato Grosso", "Mato Grosso do Sul",
    "Minas Gerais", "Pará", "Paraíba", "Paraná", "Pernambuco", "Piauí",
    "Rio de Janeiro", "Rio Grande do Norte", "Rio Grande do Sul", "Rondônia",
    "Roraima", "Santa Catarina", "São Paulo", "Sergipe", "Tocantins",
)


def location(settings: Settings) -> str:
    return next((item.strip() for item in settings.busca.localidades if item.strip()), "")


def modality(settings: Settings) -> str:
    return next(iter(settings.busca.modalidade), "")


def _linkedin_geoid(estado: str, settings: Settings) -> dict[str, str]:
    """/jobs/search/ redireciona para /jobs/search-results/, que descarta `location` mas preserva `geoId`."""
    geoid = settings.busca.geoid_linkedin_por_estado.get(estado, "") if estado else ""
    if estado and not geoid:
        logger.warning("geoId do LinkedIn ausente; usando o padrão", extra={"estado": estado})
    geoid = geoid or settings.busca.geoid_padrao_linkedin
    return {"geoId": geoid} if geoid else {}


def platform_params(platform: str, settings: Settings) -> dict[str, str]:
    """Converte localidade para o nome de parâmetro observado na plataforma."""
    value = location(settings)
    params: dict[str, str] = {}
    location_parameter = {"linkedin": "location", "indeed": "l"}.get(platform)
    if platform == "linkedin":
        params.update(_linkedin_geoid(value, settings))
    if not value and platform == "linkedin":
        value = settings.busca.localidade_padrao_linkedin  # sem location, o LinkedIn cai na cidade do perfil/IP
    if value and location_parameter:
        params[location_parameter] = value
    selected = modality(settings)
    if selected == "remoto":
        if platform == "linkedin": params["f_WT"] = "1"
        if platform == "gupy": params["workplaceType"] = "remote"
    elif selected == "presencial":
        if platform == "linkedin": params["f_WT"] = "2"
        if platform == "gupy": params["workplaceType"] = "on-site"
    elif selected == "hibrido":
        if platform == "linkedin": params["f_WT"] = "3"
        if platform == "gupy": params["workplaceType"] = "hybrid"
    return params
