"""As cores da interface: a paleta do Vértice (repositório vertice-IA), num lugar só.

A origem é o ``app/static/css/vertice.css`` do Vértice: o vermelho da marca, os cinzas
quentes (warm gray) do fundo e do texto, o roxo da IA e as cores de risco, alerta e
informação. O verde de sucesso é o das telas do Vértice (``#15803D``).

As telas só usam as cores do Quasar (``primary``, ``negative``...) e as cores com nome
deste módulo (``risco``, ``alerta-claro``...), nunca a paleta de fábrica do Quasar
(``red-9``, ``bg-amber-1``...): um teste confere.
"""

from typing import Final

from nicegui import app, ui

__all__ = ["CUSTOM_COLORS", "QUASAR_COLORS", "THEME_CSS", "apply_theme"]

# Paleta do Vértice (vertice.css): os tons das telas do RaPA, as deste módulo, as do ao_vivo.js e
# as do tema de login do Keycloak da VPS (deploy/vps/tema-keycloak); os testes conferem.
_BRAND_50 = "#FEE2E2"
_BRAND_100 = "#FECACA"
_BRAND_400 = "#F87171"
_BRAND_600 = "#DC2626"
_BRAND_800 = "#991B1B"
_BRAND_900 = "#7F1D1D"
_AI_50 = "#EEEDFE"
_AI_600 = "#534AB7"
_AI_800 = "#3C3489"
_RISK_50 = "#FAECE7"
_RISK_600 = "#993C1D"
_RISK_700 = "#7A2F16"
_WARN_50 = "#FEF6E1"
_WARN_400 = "#E0A82B"
_WARN_700 = "#92660A"
_INFO_50 = "#E5F1FA"
_INFO_600 = "#185FA5"
_SUCCESS_50 = "#ECFDF5"
_SUCCESS_700 = "#15803D"
_NEUTRAL_25 = "#FAFAF9"
_NEUTRAL_50 = "#F5F5F4"
_NEUTRAL_100 = "#E7E5E4"
_NEUTRAL_200 = "#D6D3D1"
_NEUTRAL_400 = "#78716C"
_NEUTRAL_500 = "#57534E"
_NEUTRAL_600 = "#44403C"
_NEUTRAL_800 = "#1C1917"
_NEUTRAL_900 = "#0C0A09"

#: As cores do Quasar (botões, campos, avisos e as classes ``text-*``/``bg-*`` delas).
QUASAR_COLORS: Final[dict[str, str]] = {
    "primary": _BRAND_600,
    "secondary": _NEUTRAL_600,
    "accent": _AI_600,
    "dark": _NEUTRAL_800,
    "dark_page": _NEUTRAL_900,
    "positive": _SUCCESS_700,
    "negative": _RISK_600,
    "info": _INFO_600,
    # O âmbar é fundo (os avisos do ui.notify, com texto escuro): texto e selos usam "alerta".
    "warning": _WARN_400,
}

#: Cores com nome, para selos e caixas (``color="risco"``, ``bg-alerta-claro``...).
CUSTOM_COLORS: Final[dict[str, str]] = {
    "marca_claro": _BRAND_50,
    "marca_escuro": _BRAND_800,
    "risco": _RISK_600,
    "risco_claro": _RISK_50,
    "alerta": _WARN_700,
    "alerta_claro": _WARN_50,
    "info_claro": _INFO_50,
    "sucesso_claro": _SUCCESS_50,
    "ia": _AI_600,
    "ia_claro": _AI_50,
    "ia_escuro": _AI_800,
    "neutro": _NEUTRAL_500,
    "neutro_escuro": _NEUTRAL_600,
    "neutro_claro": _NEUTRAL_50,
}

_LINKS_IN_BOXES = ", ".join(
    f".bg-{name.replace('_', '-')} .nicegui-link"
    for name in CUSTOM_COLORS
    if name.endswith("_claro")
)

#: O que as cores do Quasar não cobrem: fundo, cabeçalho, navegação, cartões e seleção.
THEME_CSS: Final[str] = f"""
body, .q-layout, .q-page-container {{ background: {_NEUTRAL_25}; color: {_NEUTRAL_800}; }}
::selection {{ background: {_BRAND_100}; color: {_BRAND_900}; }}
.q-card {{
  border: 1px solid {_NEUTRAL_100};
  border-radius: 6px;
  box-shadow: 0 1px 2px rgba(28, 25, 23, 0.04);
}}
.nicegui-link {{ color: {_BRAND_600}; }}
/* Sobre as caixas tingidas o vermelho da marca fica abaixo de 4,5:1: o tom escuro. */
{_LINKS_IN_BOXES} {{ color: {_BRAND_800}; }}
/* A linha dos campos com contraste de 4,5:1 (a do Quasar é um cinza claro demais). */
.q-field--standard .q-field__control:before {{ border-bottom-color: {_NEUTRAL_400}; }}
.q-header.rapa-topo {{
  background: #FFFFFF;
  color: {_NEUTRAL_800};
  border-bottom: 1px solid {_NEUTRAL_100};
  box-shadow: 0 1px 2px rgba(28, 25, 23, 0.04);
}}
.rapa-marca {{
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 5px;
  background: {_BRAND_600};
  color: #FFFFFF;
  font-weight: 600;
  font-size: 14px;
}}
.rapa-titulo {{ color: {_NEUTRAL_900}; font-weight: 500; letter-spacing: -0.015em; }}
.q-header .nicegui-link.rapa-nav {{
  color: {_NEUTRAL_600};
  padding: 6px 10px;
  border-radius: 5px;
  text-decoration: none;
}}
.q-header .nicegui-link.rapa-nav:hover {{ background: {_NEUTRAL_100}; color: {_NEUTRAL_800}; }}
.q-header .nicegui-link.rapa-nav-ativo {{
  background: {_BRAND_50};
  color: {_BRAND_800};
  font-weight: 500;
}}
.rapa-usuario {{ color: {_NEUTRAL_800}; }}
.rapa-empresa {{ color: {_NEUTRAL_500}; }}
.nicegui-content:has(> .rapa-login) {{ padding: 0; }}
.rapa-login {{
  min-height: 100vh;
  background: linear-gradient(135deg, {_NEUTRAL_25} 0%, {_NEUTRAL_50} 50%, {_BRAND_50} 100%);
}}
.rapa-login-cartao {{ background: #FFFFFF; }}
"""


def apply_theme() -> None:
    """As cores valem para todas as páginas (antes do ``ui.run_with``)."""
    app.colors(**QUASAR_COLORS, **CUSTOM_COLORS)
    ui.add_css(THEME_CSS, shared=True)
