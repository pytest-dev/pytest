# mypy: allow-untyped-defs
from __future__ import annotations

import json


def test_product_id(product_file):
    filename, stream = product_file
    product = json.load(stream)
    assert filename == f"{product['id']}.json"
