# -*- coding: utf-8 -*-
"""Rhino _-RunPythonScript entry point retained for existing aliases."""
import os

__file__ = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../drawing/PlanSection/PlanSection.py"))
with open(__file__, "rb") as _source:
    eval(compile(_source.read(), __file__, "exec"), globals(), globals())
