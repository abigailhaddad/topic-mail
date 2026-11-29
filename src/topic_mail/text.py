"""topic-mail's own words (text.yaml), loaded once."""
from __future__ import annotations

from pathlib import Path

import yaml

TEXT = yaml.safe_load((Path(__file__).with_name("text.yaml")).read_text(encoding="utf-8"))
