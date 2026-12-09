"""Hypothesis profiles: `check` for `just check` and CI, `explore` for local searches."""

from hypothesis import settings

settings.register_profile("check", max_examples=200, derandomize=True, database=None)
settings.register_profile("explore", max_examples=2000)
settings.load_profile("check")
