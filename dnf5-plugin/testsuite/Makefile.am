#
# Makefile.am for snapper/dnf5-plugin/testsuite
#

EXTRA_DIST = 1-collector.test 2-hook.test 99-shell.test tap-driver.sh

if HAVE_DNF5

TEST_LOG_DRIVER = $(SHELL) tap-driver.sh

check_SCRIPTS = 1-collector.test 2-hook.test 99-shell.test

TESTS = $(check_SCRIPTS)

endif
