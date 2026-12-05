"""As cores das telas: só a paleta do Vértice (``rapa.ui.theme``), nunca a de fábrica do Quasar."""

import re
from collections.abc import Mapping
from enum import Enum
from pathlib import Path

import pytest

from rapa.core.contracts import CredentialStatus, RecordingSessionStatus, RunState
from rapa.core.robot import Effect
from rapa.ui import credentials, labels, theme
from tests.deploy.support import REPO
from tests.ui.conftest import World

UI_DIR = Path(theme.__file__).parent
# O theme.py define a paleta e cita a de fábrica como exemplo do que não usar.
SOURCES = sorted(path for path in UI_DIR.glob("*.py") if path.name != "theme.py")
LIVE_VIEW_JS = UI_DIR / "static" / "ao_vivo.js"
#: O tema da tela de login do Keycloak da VPS (deploy/vps/tema-keycloak).
KEYCLOAK_CSS = (
    REPO / "deploy" / "vps" / "tema-keycloak" / "login" / "resources" / "css" / "rapa.css"
)

_QUASAR_BRAND = frozenset({"primary", "secondary", "accent", "dark", "positive", "negative"})
THEME_NAMES = (
    _QUASAR_BRAND | {"info", "warning"} | {name.replace("_", "-") for name in theme.CUSTOM_COLORS}
)
# A paleta de fábrica do Quasar: ``red``, ``red-9``, ``blue-grey-1``...
_FACTORY = (
    "red|pink|purple|deep-purple|indigo|blue|light-blue|cyan|teal|green|light-green|lime"
    "|yellow|amber|orange|deep-orange|brown|grey|blue-grey"
)
FACTORY_NAME = re.compile(rf"^(?:{_FACTORY})(?:-(?:1[0-4]|[1-9]))?$")
# As classes ``text-*`` de tipografia do Quasar, que não são cor.
_TYPOGRAPHY = re.compile(
    r"^(?:h[1-6]|subtitle[12]|body[12]|caption|overline|weight-\w+|italic|bold|center|left"
    r"|right|justify|uppercase|lowercase|capitalize|strike|no-wrap|truncate)$"
)
_CLASS = re.compile(r"\b(bg|text)-([a-z][a-z0-9-]*)")
_COLOR_ARG = re.compile(r"""\bcolor=["']?([a-z][a-z0-9_-]*)""")
_QUOTED = re.compile(r"""["']([a-z][a-z0-9-]*)["']""")
_HEX = re.compile(r"#[0-9A-Fa-f]{3,8}\b")


def _palette_hex() -> set[str]:
    constants = {
        value.upper()
        for name, value in vars(theme).items()
        if re.fullmatch(r"_[A-Z]+_\d+", name) and isinstance(value, str)
    }
    return constants | {"#FFF", "#FFFFFF"}


def test_theme_colors_are_hex_and_names_do_not_clash() -> None:
    for value in [*theme.QUASAR_COLORS.values(), *theme.CUSTOM_COLORS.values()]:
        assert re.fullmatch(r"#[0-9A-F]{6}", value), value
    custom = {name.replace("_", "-") for name in theme.CUSTOM_COLORS}
    assert not custom & {name.replace("_", "-") for name in theme.QUASAR_COLORS}
    assert not any(FACTORY_NAME.match(name) for name in custom)
    # Nenhuma cor do Quasar fica com o valor de fábrica.
    assert set(theme.QUASAR_COLORS) == {
        "primary",
        "secondary",
        "accent",
        "dark",
        "dark_page",
        "positive",
        "negative",
        "info",
        "warning",
    }


@pytest.mark.parametrize(
    ("colors", "members"),
    [
        (labels.EFFECT_COLORS, Effect),
        (labels.RUN_STATE_COLORS, RunState),
        (labels.RECORDING_STATUS_COLORS, RecordingSessionStatus),
        (credentials._STATUS_COLORS, CredentialStatus),
    ],
    ids=["efeito", "execucao", "gravacao", "credencial"],
)
def test_status_badges_use_theme_colors(colors: Mapping[Enum, str], members: type[Enum]) -> None:
    assert set(colors) == set(members)
    assert set(colors.values()) <= THEME_NAMES


@pytest.mark.parametrize("source", SOURCES, ids=lambda path: path.name)
def test_screens_use_only_theme_colors(source: Path) -> None:
    text = source.read_text(encoding="utf-8")
    wrong: list[str] = []
    for kind, name in _CLASS.findall(text):
        if kind == "text" and _TYPOGRAPHY.match(name):
            continue
        if name not in THEME_NAMES:
            wrong.append(f"{kind}-{name}")
    wrong += [name for name in _COLOR_ARG.findall(text) if name not in THEME_NAMES]
    wrong += [name for name in _QUOTED.findall(text) if FACTORY_NAME.match(name)]
    assert not wrong, f"cores fora do tema em {source.name}: {sorted(set(wrong))}"


@pytest.mark.parametrize("path", [LIVE_VIEW_JS, KEYCLOAK_CSS], ids=["ao_vivo.js", "keycloak"])
def test_other_screens_use_the_palette(path: Path) -> None:
    used = {color.upper() for color in _HEX.findall(path.read_text(encoding="utf-8"))}
    assert used, f"{path.name} deveria ter cores"
    assert used <= _palette_hex(), sorted(used - _palette_hex())
    # A marca: o vermelho e o fundo de cinza quente do tema.
    if path == KEYCLOAK_CSS:
        assert {theme.QUASAR_COLORS["primary"], "#FAFAF9"} <= used


async def test_pages_are_served_with_the_theme(world: World) -> None:
    async with world.user() as user:
        page = await user.http_client.get("/entrar", follow_redirects=True)
    assert page.status_code == 200
    assert theme.QUASAR_COLORS["primary"] in page.text
    assert ".rapa-login" in page.text
    assert "#5898d4" not in page.text  # o azul de fábrica do Quasar
