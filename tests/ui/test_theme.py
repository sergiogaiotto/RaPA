"""As cores das telas: só a paleta do Vértice (``rapa.ui.theme``), nunca a de fábrica do Quasar."""

import inspect
import re
from collections.abc import Mapping
from enum import Enum
from pathlib import Path

import pytest
from nicegui import app as nicegui_app
from nicegui.elements.mixins import color_elements

from rapa.core.contracts import CredentialStatus, RecordingSessionStatus, RunState
from rapa.core.robot import Effect
from rapa.ui import credentials, labels, theme
from tests.deploy.support import REPO
from tests.ui.conftest import World

UI_DIR = Path(theme.__file__).parent
# O theme.py define a paleta e cita a de fábrica como exemplo do que não usar.
SOURCES = sorted(path for path in UI_DIR.glob("*.py") if path.name != "theme.py")
LIVE_VIEW_JS = UI_DIR / "static" / "ao_vivo.js"
#: O CSS do tema da tela de login do Keycloak da VPS (o nome leva o hash do conteúdo).
(KEYCLOAK_CSS,) = (REPO / "deploy" / "vps" / "tema-keycloak" / "login" / "resources" / "css").glob(
    "rapa-*.css"
)

THEME_NAMES = frozenset(
    {"primary", "secondary", "accent", "dark", "positive", "negative", "info", "warning"}
    | {name.replace("_", "-") for name in theme.CUSTOM_COLORS}
)
#: O que texto e selos podem usar: o âmbar do Quasar (``warning``) é só fundo, com texto escuro
#: (2,1:1 com branco ou como texto); para eles há ``alerta``. E ``text-warning`` nem pode ser
#: trocado: o Quasar o põe com ``!important`` numa camada que um CSS de fora não vence.
SCREEN_NAMES = THEME_NAMES - {"warning"}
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
# color=..., text_color=... (argumentos) e color=... dentro de .props("..."), com a aspa: sem
# ela, o valor é uma variável (color=EFFECT_COLORS[effect]) ou um nome dentro de props.
_COLOR_ARG = re.compile(r"""(?<![A-Za-z])(?:text_|text-)?color=(["']?)([^\s"',()]+)""")
# Uma variável sem aspas, conferida no dicionário dela: CORES[x], CONSTANTE, objeto.atributo.
_VARIABLE = re.compile(r"[A-Za-z_][\w.]*\[[^\]]*\]|[A-Z_][A-Z0-9_]*|[A-Za-z_]\w*\.[\w.]+")
_QUOTED = re.compile(r"""["']([a-z][a-z0-9-]*)["']""")
_HEX = re.compile(r"#[0-9A-Fa-f]{3,8}\b")
# Cores nomeadas do CSS que alguém escreveria à mão no lugar da paleta.
_CSS_NAMED = re.compile(
    r":\s*(?:[^;{}]*\s)?(black|white|red|blue|green|gray|grey|orange|yellow|purple|pink|navy"
    r"|teal|silver|maroon|olive|lime|aqua|fuchsia|brown|gold)\b",
    re.IGNORECASE,
)
_FUNCTIONAL = re.compile(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(([^)]*)\)")
#: As variáveis do PatternFly 5 que a tela de login do keycloak.v2 mostra: todas com a paleta.
KEYCLOAK_VARIABLES = (
    "--pf-v5-global--primary-color--100",
    "--pf-v5-global--primary-color--200",
    "--pf-v5-global--active-color--100",
    "--pf-v5-global--active-color--400",
    "--pf-v5-global--link--Color",
    "--pf-v5-global--link--Color--hover",
    "--pf-v5-global--Color--100",
    "--pf-v5-global--Color--200",
    "--pf-v5-global--BorderColor--100",
    "--pf-v5-global--BorderColor--200",
    "--pf-v5-global--disabled-color--100",
    "--pf-v5-global--disabled-color--200",
    "--pf-v5-global--disabled-color--300",
    "--pf-v5-global--danger-color--100",
    "--pf-v5-global--danger-color--200",
    "--pf-v5-global--warning-color--100",
    "--pf-v5-global--warning-color--200",
    "--pf-v5-global--info-color--100",
    "--pf-v5-global--info-color--200",
    "--pf-v5-global--success-color--100",
    "--pf-v5-global--success-color--200",
    "--pf-v5-c-alert--m-inline--m-danger--BackgroundColor",
    "--pf-v5-c-alert--m-inline--m-warning--BackgroundColor",
    "--pf-v5-c-alert--m-inline--m-info--BackgroundColor",
    "--pf-v5-c-alert--m-inline--m-success--BackgroundColor",
)


def _palette_hex() -> set[str]:
    constants = {
        value.upper()
        for name, value in vars(theme).items()
        if re.fullmatch(r"_[A-Z]+_\d+", name) and isinstance(value, str)
    }
    return constants | {"#FFF", "#FFFFFF"}


def _hex(text: str) -> set[str]:
    return {color.upper() for color in _HEX.findall(text)}


def test_theme_uses_only_the_palette() -> None:
    values = [*theme.QUASAR_COLORS.values(), *theme.CUSTOM_COLORS.values()]
    for value in values:
        assert re.fullmatch(r"#[0-9A-F]{6}", value), value
    assert {*values, *_hex(theme.THEME_CSS)} <= _palette_hex()
    custom = {name.replace("_", "-") for name in theme.CUSTOM_COLORS}
    assert not custom & {name.replace("_", "-") for name in theme.QUASAR_COLORS}
    assert not any(FACTORY_NAME.match(name) for name in custom)
    # Todas as cores do Quasar trocadas, nenhuma com o valor de fábrica.
    defaults = {
        name: parameter.default
        for name, parameter in inspect.signature(nicegui_app.colors).parameters.items()
        if isinstance(parameter.default, str)
    }
    assert set(theme.QUASAR_COLORS) == set(defaults)
    for name, default in defaults.items():
        assert theme.QUASAR_COLORS[name].upper() != default.upper(), name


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
    # Selos com texto branco: nada de âmbar.
    assert set(colors.values()) <= SCREEN_NAMES


def _wrong_colors(text: str) -> list[str]:
    """As cores de um arquivo de telas que não são do tema (ou que são só de fundo)."""
    wrong: list[str] = []
    for kind, name in _CLASS.findall(text):
        if kind == "text" and _TYPOGRAPHY.match(name):
            continue
        if name not in SCREEN_NAMES:
            wrong.append(f"{kind}-{name}")
    for quote, value in _COLOR_ARG.findall(text):
        if value in SCREEN_NAMES or (not quote and _VARIABLE.fullmatch(value)):
            continue
        wrong.append(value)
    wrong += [name for name in _QUOTED.findall(text) if FACTORY_NAME.match(name)]
    wrong += sorted(_hex(text) - _palette_hex())
    wrong += re.findall(r"\b(?:bg|text)-\[[^\]]*\]|\bui\.colors\(", text)
    return wrong


@pytest.mark.parametrize("source", SOURCES, ids=lambda path: path.name)
def test_screens_use_only_theme_colors(source: Path) -> None:
    wrong = _wrong_colors(source.read_text(encoding="utf-8"))
    assert not wrong, f"cores fora do tema em {source.name}: {sorted(set(wrong))}"


@pytest.mark.parametrize(
    "code",
    [
        '.props("flat color=red-9")',
        '.props("flat color=red")',
        '.props("color=amber")',
        '.props("color=warning")',
        "ui.label().props('text-color=orange')",
        'ui.badge("Vence em breve", color="warning")',
        'ui.button("x", color="#1976d2")',
        'ui.badge("x", text_color="grey")',
        'ui.badge("x", color=cor)',
        '.classes(f"bg-{tom}-1 text-warning")',
        '.classes("bg-red-1")',
        '.classes("text-[#123456]")',
        'ui.colors(primary="#000000")',
        '.style("color: #1976d2")',
    ],
)
def test_screen_check_catches_what_it_should(code: str) -> None:
    assert _wrong_colors(code)


@pytest.mark.parametrize(
    "code",
    [
        "ui.badge(t, color=EFFECT_COLORS[effect])",
        "ui.badge(t, color=_STATUS_COLORS[info.status])",
        'ui.badge(t, color="alerta" if frozen else "positive")',
        '.props("flat dense color=negative")',
        '.classes("text-caption text-alerta bg-risco-claro")',
        'ui.notify("Atenção.", type="warning")',
    ],
)
def test_screen_check_accepts_the_theme(code: str) -> None:
    assert _wrong_colors(code) == []


def test_live_view_script_uses_the_palette() -> None:
    text = LIVE_VIEW_JS.read_text(encoding="utf-8")
    assert _hex(text), "o ao_vivo.js deveria ter cores"
    assert _hex(text) <= _palette_hex(), sorted(_hex(text) - _palette_hex())
    # Os botões do Quasar que o script monta ("bg-" + cor).
    buttons = re.findall(r"""quasarButton\([^,]+,\s*["']([^"']+)["']""", text)
    assert buttons
    assert set(buttons) <= SCREEN_NAMES
    assert not _CSS_NAMED.search(text)


def test_keycloak_login_theme_uses_the_palette() -> None:
    css = KEYCLOAK_CSS.read_text(encoding="utf-8")
    assert _hex(css) <= _palette_hex(), sorted(_hex(css) - _palette_hex())
    # A marca: o vermelho e o fundo de cinza quente do tema.
    assert {theme.QUASAR_COLORS["primary"], "#FAFAF9"} <= _hex(css)
    declared = dict(re.findall(r"(--pf-v5-[\w-]+):\s*([^;]+);", css))
    for variable in KEYCLOAK_VARIABLES:
        assert variable in declared, f"{variable} fica com a cor do PatternFly"
        assert declared[variable].strip().upper() in _palette_hex(), variable
    # O checkbox "lembrar de mim" e o rádio nativos, na cor da marca.
    assert re.search(r"accent-color:\s*#DC2626", css)
    # Fora do hex, só a sombra em cinza quente translúcido.
    for arguments in _FUNCTIONAL.findall(css):
        assert re.fullmatch(r"28,\s*25,\s*23,\s*0?\.\d+", arguments.strip()), arguments
    assert not _CSS_NAMED.search(css), _CSS_NAMED.search(css)


async def test_pages_are_served_with_the_theme(world: World) -> None:
    async with world.user() as user:
        page = await user.http_client.get("/entrar", follow_redirects=True)
        brand = dict(nicegui_app.config.quasar_config["brand"])
        registered = set(color_elements.QUASAR_COLORS)
    assert page.status_code == 200
    expected = {
        name.replace("_", "-"): value
        for name, value in {**theme.QUASAR_COLORS, **theme.CUSTOM_COLORS}.items()
    }
    assert brand == expected
    # Sem o registro, ui.badge(color="neutro") viraria style="background-color: neutro".
    assert set(expected) - {"dark-page"} <= registered
    for name, value in expected.items():
        assert f'"{name}":"{value}"' in page.text.replace(" ", ""), name
    assert ".rapa-login" in page.text
    assert "#5898d4" not in page.text  # o azul de fábrica do Quasar
