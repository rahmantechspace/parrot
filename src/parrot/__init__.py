"""Parrot: voice dictation and assistant for Windows and macOS, with any AI provider."""

__version__ = "2.0.0"
APP_NAME = "Parrot"
# The app's permanent identity (macOS bundle ID): heyparrot.app is ours. macOS ties permissions and start at
# login to it, so it must never change after the first public release. Also in packaging/parrot.spec and, with
# ".dev" added, in scripts/make_dev_app.py; a test keeps the three the same.
APP_ID = "app.heyparrot.desktop"
