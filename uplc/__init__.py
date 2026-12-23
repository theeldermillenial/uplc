#!/usr/bin/env python
# -*- coding: utf-8 -*-
import importlib.metadata

__version__ = importlib.metadata.version(__package__ or __name__)
__author__ = "nielstron"
__author_email__ = "niels@opshin.dev"
__copyright__ = "Copyright (C) 2025 nielstron"
__license__ = "MIT"
__url__ = "https://github.com/opshin/uplc"

# No try/except here: a missing dependency, in particular a crypto library
# (uplc.crypto_libs.CryptoLibraryError), must fail the import, not leave a
# half-initialised package behind.
from .tools import parse, eval, dumps, UPLCDialect, flatten, unflatten, apply
