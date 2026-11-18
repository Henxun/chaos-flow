#!/usr/bin/env python3
"""兼容层：转发到 chaos_flow.cli，主实现不放在 scripts/ 里。"""

import sys

from chaos_flow.cli import main

if __name__ == "__main__":
    raise SystemExit(main(["gate", *sys.argv[1:]]))
