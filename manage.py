#!/usr/bin/env python
# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
import os
import sys

if __name__ == "__main__":
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "bepcis.settings")
    from django.core.management import execute_from_command_line
    execute_from_command_line(sys.argv)
