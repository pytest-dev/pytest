"""Local diagnostic for pytest issue #13693."""

from __future__ import annotations

from _pytest.pytester import Pytester


def test_background_live_logging_preserves_capture(
    pytester: Pytester,
) -> None:
    pytester.makepyfile(
        r"""
        import logging
        import sys
        import threading

        import pytest


        @pytest.mark.parametrize("capture_name", ["capsys", "capfd"])
        def test_logging_race(request, monkeypatch, capture_name):
            capture = request.getfixturevalue(capture_name)
            plugin = request.config.pluginmanager.get_plugin(
                "logging-plugin"
            )
            handler = plugin.log_cli_handler
            original_format = handler.format

            entered = threading.Event()
            release = threading.Event()
            errors = []

            def coordinated_format(record):
                if threading.current_thread() is worker:
                    entered.set()
                    if not release.wait(5):
                        raise RuntimeError("Logging timed out")
                return original_format(record)

            def background_log():
                try:
                    logging.getLogger(__name__).warning(
                        "background log marker"
                    )
                except BaseException as exc:
                    errors.append(exc)

            worker = threading.Thread(
                target=background_log,
                daemon=True,
            )

            monkeypatch.setattr(
                handler, "format", coordinated_format
            )

            worker.start()

            try:
                assert entered.wait(5)
                sys.stderr.write("main-thread output marker\n")
            finally:
                release.set()
                worker.join(5)

            assert not worker.is_alive()
            assert not errors
            assert capture.readouterr().err == (
                "main-thread output marker\n"
            )
        """
    )

    result = pytester.runpytest_subprocess("--log-cli-level=WARNING")

    result.assert_outcomes(passed=2)
    result.stdout.fnmatch_lines(["*background log marker*"])
