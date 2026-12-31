.. _hook-lifecycle:

How a pytest run works, for hook authors
========================================

This page is for people who write :ref:`plugins <writing-plugins>` or hooks in a ``conftest.py`` file.
It answers three questions: which hook does what you want, when it runs, and why it might not run at all.

Arguments and return values of each hook are in the :ref:`hook-reference`.
How to write a hook function is explained in :ref:`writinghooks`.


Which hook do I need?
---------------------

Many things need no hook. To prepare something for tests and clean it up again, use a :ref:`fixture <fixture>`:
it can be requested, overridden and scoped, and its errors are reported for the test which needed it.

.. list-table::
    :header-rows: 1
    :widths: 28 32 40

    * - I want to
      - Use
      - Watch out for
    * - Add a command line option or a configuration value
      - :hook:`pytest_addoption`
      - In a ``conftest.py`` file it must be an :ref:`initial conftest <pluginorder>`.
    * - Change the command line before it is parsed
      - :hook:`pytest_load_initial_conftests`
      - Never called in ``conftest.py`` files. It needs an installed plugin, or one loaded with :option:`-p`.
    * - Register markers, or prepare something for the whole run
      - :hook:`pytest_configure`, and :hook:`pytest_unconfigure` to clean up
      - Also runs for ``--help``, when there will be no session and no tests.
    * - Leave out a file or directory
      - :hook:`pytest_ignore_collect`
      - A directory's own ``conftest.py`` is not asked about the directory itself.
    * - Collect tests from files which are not Python
      - :hook:`pytest_collect_file`
      - See :ref:`yaml plugin` for a full example.
    * - Parametrize tests from an option or a data file
      - :hook:`pytest_generate_tests`
      - The only hook which also works inside a test module or class.
    * - Reorder, mark or drop tests
      - :hook:`pytest_collection_modifyitems`
      - Receives *all* items, even in the ``conftest.py`` of a subdirectory.
        Report dropped items with :hook:`pytest_deselected`.
    * - Skip or prepare a test right before it runs
      - :hook:`pytest_runtest_setup`
      - Runs before the fixtures of the test are created.
    * - Know or change the result of a test
      - :hook:`pytest_runtest_makereport`, as a :ref:`hook wrapper <hookwrapper>`
      - Called for setup, call and teardown. Check ``report.when``.
    * - Send results somewhere else
      - :hook:`pytest_runtest_logreport`
      - Also called once per phase. With ``pytest-xdist``, see :ref:`below <hook-lifecycle-xdist>`.
    * - Explain a failing comparison
      - :hook:`pytest_assertrepr_compare`
      - Return ``None`` for comparisons you do not handle.
    * - Print something at the top or at the end
      - :hook:`pytest_report_header`, :hook:`pytest_terminal_summary`
      - The header is not asked from a ``conftest.py`` in a subdirectory.


.. _hook-lifecycle-run:

A run from start to finish
--------------------------

Read this from top to bottom. Each coloured line shows how long something is available:
the final configuration, the session, and the fixtures of a test.

.. The picture is made of nested containers, styled in _static/pytest-custom.css, so that the hooks are links.
   testing/test_hook_lifecycle.py reads the order from here.

.. container:: hook-timeline

    .. container:: hook-before

        :hook:`pytest_addoption`
            Plugins and conftest files add options.

    .. container:: hook-span hook-span-config

        **configuration**

        :hook:`pytest_configure`
            Options are parsed. Plugins get ready.

        .. container:: hook-span hook-span-session

            **session**

            :hook:`pytest_sessionstart`
                No tests are known yet.

            .. container:: hook-box hook-box-collect

                **find the tests**

                :hook:`pytest_collect_file`
                    For each file: does it contain tests?

                :hook:`pytest_generate_tests`
                    For each function: which parameters?

                :hook:`pytest_collection_modifyitems`
                    All tests are known. Sort or drop them.

            .. container:: hook-box hook-box-test

                **for each test**

                .. container:: hook-span hook-span-fixtures

                    **fixtures**

                    :hook:`pytest_runtest_setup`
                        Fixtures are created.

                    .. container:: hook-report

                        :hook:`makereport <pytest_runtest_makereport>` → :hook:`logreport <pytest_runtest_logreport>`
                            The report, with ``when="setup"``.

                    :hook:`pytest_runtest_call`
                        The test runs, if setup passed.

                    .. container:: hook-report

                        :hook:`makereport <pytest_runtest_makereport>` → :hook:`logreport <pytest_runtest_logreport>`
                            The report, with ``when="call"``.

                    :hook:`pytest_runtest_teardown`
                        Fixtures are cleaned up.

                .. container:: hook-report

                    :hook:`makereport <pytest_runtest_makereport>` → :hook:`logreport <pytest_runtest_logreport>`
                        The report, with ``when="teardown"``.

            :hook:`pytest_sessionfinish`
                All tests are done.

            :hook:`pytest_terminal_summary`
                Add your own lines to the summary.

        :hook:`pytest_unconfigure`
            The last chance to clean up.


.. _hook-lifecycle-test:

When a test does not pass
-------------------------

A passing test gets three reports, one each for setup, call and teardown. ``report.when`` tells you which one you have.
Other outcomes change that as follows:

* **The test fails:** :hook:`pytest_exception_interact` is called after the ``logreport`` of the call phase.
* **A fixture fails during setup, or the test has a skip mark:** there is no call phase, so there are only two reports.
  A test can therefore end without a report where ``report.when == "call"``.
* **A fixture fails during teardown:** the call report says passed, and the teardown report says failed.
* **The test calls** :func:`pytest.skip`: there are three reports, and the call report is the skipped one.
* **An expected failure (xfail):** the call report is skipped and has a ``wasxfail`` attribute.

Fixtures with a wider scope are torn down in the teardown phase of the last test which can use them.


Before or after pytest's own work?
----------------------------------

pytest does its own work in the same hooks. For example, its implementation of :hook:`pytest_runtest_setup`
creates the fixtures. Plugins which are registered later are called earlier, so by default:

* your hook runs *before* pytest's own implementation;
* the hook in a ``conftest.py`` of a subdirectory runs before the one in its parent directory.

This means that ``pytest_runtest_setup`` runs before fixtures are created, and ``pytest_runtest_teardown``
runs before they are torn down. To run code on the other side, use a :ref:`hook wrapper <hookwrapper>`:

.. code-block:: python

    import pytest


    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_setup(item):
        # Fixtures of this test do not exist yet.
        result = yield
        # Fixtures of this test have been created.
        return result

See :ref:`plugin-hookorder` for ``tryfirst`` and ``trylast``.


.. _hook-lifecycle-location:

Why is my hook not called?
--------------------------

The most common reason is where it is defined.

.. list-table::
    :header-rows: 1
    :widths: 30 70

    * - Defined in
      - What is called
    * - An installed plugin, or one loaded with :option:`-p`
      - All hooks except :hook:`pytest_cmdline_parse`.
    * - An :ref:`initial conftest file <pluginorder>`
      - All hooks except :hook:`pytest_load_initial_conftests` and :hook:`pytest_cmdline_parse`.
    * - A ``conftest.py`` in a subdirectory which is not initial
      - It is imported during collection, so :hook:`pytest_cmdline_main`, :hook:`pytest_sessionstart`,
        :hook:`pytest_report_header` and :hook:`pytest_collection` are already over and are never called.
        :hook:`pytest_configure` and :hook:`pytest_addoption` are called at import, but the command line was parsed
        long ago.
    * - A test module or class
      - Only :hook:`pytest_generate_tests`.

Which conftest files are initial depends on the command line. The same ``tests/unit/conftest.py`` can be initial for
``pytest tests/unit`` and not for ``pytest``. Put options and session hooks in the ``conftest.py`` of the root directory,
or in a plugin.

Most hooks which receive a single test or file, such as :hook:`pytest_runtest_setup`, are only called in conftest files
of the same directory or its parents.


When a run ends early
---------------------

.. list-table::
    :header-rows: 1
    :widths: 40 60

    * - What happens
      - What you can rely on
    * - ``--help``, or :class:`pytest.UsageError` raised in :hook:`pytest_configure`
      - Only :hook:`pytest_configure` and :hook:`pytest_unconfigure`.
    * - :func:`pytest.exit` called in :hook:`pytest_sessionstart`
      - :hook:`pytest_unconfigure`, but not :hook:`pytest_sessionfinish`.
    * - A file cannot be collected
      - :hook:`pytest_runtestloop` is called but runs no tests, then the run is closed as usual.
    * - ``--collect-only``
      - The same.
    * - Ctrl-C, or :func:`pytest.exit` called in a test
      - The interrupted test gets no further reports, only :hook:`pytest_runtest_logfinish`.
        Then :hook:`pytest_keyboard_interrupt` is called and the run is closed as usual.
        Fixtures which are still active are torn down after your :hook:`pytest_sessionfinish`.

If :hook:`pytest_configure` was called, :hook:`pytest_unconfigure` is called too. Use it for cleanup which must not be missed.


.. _hook-lifecycle-xdist:

With pytest-xdist
-----------------

`pytest-xdist <https://pytest-xdist.readthedocs.io>`__ starts several worker processes, and each one is a pytest run of its own:

* The workers collect and run the tests. :hook:`pytest_collection_modifyitems` and the setup, call, teardown and
  ``makereport`` hooks are called there, and never in the main process.
* :hook:`pytest_runtest_logreport` is called in the worker *and* in the main process. To handle each report once,
  do it in the main process.
* :hook:`pytest_configure`, :hook:`pytest_sessionstart`, :hook:`pytest_sessionfinish` and :hook:`pytest_unconfigure`
  are called in the main process and in every worker.

In a worker, ``config`` has a ``workerinput`` attribute:

.. code-block:: python

    def pytest_sessionfinish(session):
        if hasattr(session.config, "workerinput"):
            return  # A worker: leave this to the main process.
        ...


See it for your own run
-----------------------

``pytest --debug`` writes every hook call with its arguments to ``pytestdebug.log``, indented by which hook was called during which.
The log starts after the command line was parsed, so :hook:`pytest_addoption` and
:hook:`pytest_load_initial_conftests` are missing from it.

``pytest --trace-config`` shows which plugins and conftest files were registered.

The documentation of :hook:`pytest_collection` and :hook:`pytest_runtest_protocol` lists every step of
these two stages.
