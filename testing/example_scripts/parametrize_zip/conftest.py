# mypy: allow-untyped-defs
from __future__ import annotations

from zipfile import ZipFile

import pytest


def pytest_addoption(parser):
    parser.addoption(
        "--archive", default="products.zip", help="Product archive to test"
    )


def pytest_configure(config):
    config.pluginmanager.register(ProductArchive())


class ProductArchive:
    def __init__(self):
        self.archive: ZipFile | None = None

    def pytest_generate_tests(self, metafunc):
        if "product_file" not in metafunc.fixturenames:
            return

        if self.archive is None:
            config = metafunc.config
            self.archive = ZipFile(config.getoption("--archive"))
            config.add_cleanup(self.archive.close)

        names = [name for name in self.archive.namelist() if name.endswith(".json")]
        metafunc.parametrize("product_file", names, indirect=True)

    @pytest.fixture
    def product_file(self, request):
        assert self.archive is not None
        with self.archive.open(request.param) as stream:
            yield request.param, stream
