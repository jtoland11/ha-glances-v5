"""The Glances v5 integration.

Custom integration exposing sensors from Glances v4 and v5 servers, with
automatic API version detection.  Config-entry setup/teardown is added on
top of the vendored API client (``api``) and the normalization parsers
(``parser_v4``/``parser_v5``).
"""
