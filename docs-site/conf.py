# Sphinx configuration for FD21C RevC4.6 Documentation (ReadTheDocs Theme)

project = "FD21C RevC4.6"
copyright = "2026, FD21C Hardware & Firmware Team"
author = "FD21C Team"
release = "RevC4.6 / FW 0.6.0"
language = "zh_CN"

extensions = [
    "myst_parser",
]

myst_enable_extensions = [
    "colon_fence",
    "deflist",
    "tasklist",
]

source_suffix = {
    ".rst": "restructuredtext",
    ".md": "markdown",
}

master_doc = "index"
exclude_patterns = ["_build", "preview", "Thumbs.db", ".DS_Store"]

html_theme = "sphinx_rtd_theme"
html_theme_options = {
    "navigation_depth": 3,
    "collapse_navigation": False,
    "sticky_navigation": True,
    "titles_only": False,
}
