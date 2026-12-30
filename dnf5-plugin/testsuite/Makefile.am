#
# Makefile.am for snapper/dnf5-plugin/testsuite
#

EXTRA_DIST = test-action.py

if HAVE_DNF5

AM_TESTS_ENVIRONMENT = SNAPPER_DNF5_ACTION="$(abs_top_builddir)/dnf5-plugin/snapper-dnf5-action"; export SNAPPER_DNF5_ACTION;

TESTS = test-action.py

endif
