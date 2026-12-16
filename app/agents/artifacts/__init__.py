"""Geração e persistência de artifacts HTML (relatórios / propostas)."""

from app.agents.artifacts.service import render_template, save_html_export

__all__ = ["render_template", "save_html_export"]
